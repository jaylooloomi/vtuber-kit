"""讀 YouTube 直播留言（官方 API，只讀不寫）。金鑰只從環境變數 YOUTUBE_API_KEY 拿。"""
import hashlib,json,os,re,threading,time,urllib.error,urllib.parse,urllib.request
from datetime import datetime
from record import LOG
API='https://youtube.googleapis.com/youtube/v3/'
HOURS=float(os.environ.get('YOUTUBE_HOURS','8'));BUDGET=int(os.environ.get('YOUTUBE_UNITS','8000'))   # 官方每天 10000 點，留一些給別的用途
COST=5;BURST=1000
RESUME=600;OVERLAP=60   # 重開後 10 分鐘內接同一場，從上次讀到的時間再往前 1 分鐘讀起；重複的由頁面去掉
class ApiError(Exception):
    def __init__(self,reason): super().__init__(reason);self.reason=reason
def fetch(path,q):
    r=urllib.request.Request(API+path+'?'+urllib.parse.urlencode(q),headers={'X-Goog-Api-Key':os.environ.get('YOUTUBE_API_KEY','')})
    try:
        with urllib.request.urlopen(r,timeout=15) as f: return json.load(f)
    except urllib.error.HTTPError as e:
        try: reason=json.loads(e.read())['error']['errors'][0]['reason']
        except Exception: reason='http%d'%e.code
        raise ApiError(reason) from None
def video_id(s):
    s=str(s).strip()
    if re.fullmatch(r'[\w-]{11}',s): return s
    m=re.match(r'(?:https?://)?(?:www\.|m\.|studio\.)?(?:youtube\.com|youtu\.be)/(?:watch\?(?:.*&)?v=|live/|video/|live_chat\?(?:.*&)?v=)?([\w-]{11})(?![\w-])',s)
    return m.group(1) if m else None
def ts(s): return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()
def convert(m):
    """官方訊息 → (頻道, 名字, 留言, 贊助說明, 時間)；不需要回的回 None"""
    s=m.get('snippet',{});a=m.get('authorDetails',{});t=s.get('type');text='';paid=''
    if t=='textMessageEvent': text=s.get('textMessageDetails',{}).get('messageText') or s.get('displayMessage','')
    elif t=='superChatEvent': d=s.get('superChatDetails',{});text=d.get('userComment') or '（沒有留言）';paid='贊助 '+d.get('amountDisplayString','')
    elif t=='superStickerEvent': text='（貼圖）';paid='贊助 '+s.get('superStickerDetails',{}).get('amountDisplayString','')
    elif t=='newSponsorEvent': text='（加入會員）';paid='加入會員'
    elif t=='memberMilestoneChatEvent': d=s.get('memberMilestoneChatDetails',{});text=d.get('userComment') or '（會員紀念）';paid='會員 %s 個月'%d.get('memberMonth','')
    else: return None
    return a.get('channelId') or a.get('displayName',''),a.get('displayName','').lstrip('@'),re.sub(r':[\w-]+:','',text).strip(),paid,ts(s['publishedAt'])
STOP={'keyInvalid':'金鑰無效','API_KEY_INVALID':'金鑰無效','badRequest':'金鑰無效','accessNotConfigured':'這把金鑰沒開 YouTube 功能','liveChatDisabled':'這場直播關閉了聊天室','forbidden':'沒有權限讀，直播可能設成私人，請改成「不公開」'}
class YouTube:
    def __init__(self,chat,fetch=fetch,clock=time.time,store=None):   # store：記住讀到幾點、額度剩多少的檔，沒有留言內容
        self.chat,self.fetch,self.clock,self.store=chat,fetch,clock,store;self.lock=threading.Lock();self.run=None
        self.units=0;self.bucket=float(BURST);self.filled=clock();self.state={'on':False,'text':'還沒接','got':0}
    def status(self): return {**self.state,'units':self.units}
    def set(self,on,text):
        if (on,text)!=(self.state['on'],self.state['text']): LOG.write('YouTube',text)
        self.state={**self.state,'on':on,'text':text}
    def save(self,v):
        if not self.store: return
        try: t=self.store.with_suffix('.tmp');t.write_text(json.dumps({'video':v and hashlib.sha1(v.encode()).hexdigest(),'at':self.clock(),'bucket':self.bucket}));t.replace(self.store)
        except OSError: pass
    def resume(self,v):
        """從哪個時間的留言開始回。平常只看接上之後的；伺服器剛重開、接同一場，就從斷掉的地方接下去。"""
        now=self.clock()
        try: old=json.loads(self.store.read_text());at=float(old['at']);bucket=float(old['bucket'])
        except (AttributeError,OSError,ValueError,KeyError,TypeError): return now-20
        if not self.units: self.bucket=min(BURST,bucket+max(0,now-at)*BUDGET/HOURS/3600);self.filled=now   # 重開不會多拿一份額度
        return at-OVERLAP if old.get('video')==hashlib.sha1(v.encode()).hexdigest() and 0<=now-at<RESUME else now-20
    def spend(self,n):
        t=self.clock();self.bucket=min(BURST,self.bucket+(t-self.filled)*BUDGET/HOURS/3600)-n;self.filled=t;self.units+=n
    def connect(self,url):
        v=video_id(url)
        with self.lock:
            if self.run: self.run.set()
            if not v: self.run=None;self.set(False,'看不懂這個網址');self.state={'on':False,'text':'看不懂這個網址','got':0};return
            if not os.environ.get('YOUTUBE_API_KEY') and self.fetch is fetch: self.run=None;self.set(False,'找不到 YOUTUBE_API_KEY');return
            stop=self.run=threading.Event();self.state={'on':False,'text':'連線中','got':0,'video':v}
        threading.Thread(target=self.loop,args=(v,stop),daemon=True).start()
    def disconnect(self):
        with self.lock:
            if self.run: self.run.set()
            self.run=None;self.set(False,'已中斷');self.state={'on':False,'text':'已中斷','got':0};self.save('')
    def loop(self,v,stop):
        since=self.resume(v);bad=0;s={'chat':None,'page':None,'quiet':0}
        while not stop.is_set():
            try:
                wait=self.step(v,s,since);bad=0
                if not stop.is_set(): self.save(v)
            except ApiError as e:
                if stop.is_set(): return
                if e.reason in STOP: return self.set(False,STOP[e.reason])
                if e.reason in('quotaExceeded','dailyLimitExceeded'): self.set(False,'今天的額度用完了，每半小時再試');wait=1800
                elif e.reason in('liveChatEnded','liveChatNotFound'): s.update(chat=None,page=None);self.set(False,'聊天室已結束，等它重開');wait=60
                elif e.reason=='pageTokenInvalid': s['page']=None;wait=5
                else: bad+=1;self.set(False,'YouTube 暫時不通，會自動重試');wait=min(120,5*2**min(bad,5))
            except Exception as e:
                if stop.is_set(): return
                bad+=1;self.set(False,'連不上 YouTube，會自動重試');wait=min(120,5*2**min(bad,5))
            stop.wait(wait)
    def step(self,v,s,since):
        """做一次，回傳要等幾秒"""
        if not s['chat']:
            self.spend(1);r=self.fetch('videos',{'part':'liveStreamingDetails','id':v})
            if not r.get('items'): self.set(False,'找不到直播，確認不是設成「私人」');return 30
            s['chat']=r['items'][0].get('liveStreamingDetails',{}).get('activeLiveChatId')
            if not s['chat']: self.set(False,'聊天室還沒開或已結束，會繼續等');return 30
        q={'liveChatId':s['chat'],'part':'id,snippet,authorDetails','maxResults':200}
        if s['page']: q['pageToken']=s['page']
        self.spend(COST);r=self.fetch('liveChat/messages',q);s['page']=r.get('nextPageToken');n=0
        for m in r.get('items',[]):
            c=convert(m)
            if not c or c[4]<since: continue     # 接上之前的舊留言不回
            key,name,text,paid,at=c
            if s.setdefault('ids',{}).get(m['id']): continue
            s['ids'][m['id']]=1
            if len(s['ids'])>4000: s['ids']=dict(list(s['ids'].items())[-2000:])
            n+=1;self.chat.add(name,text,at,key=key,paid=paid,mid=m['id'])
        self.set(True,'已接上');self.state={**self.state,'got':self.state.get('got',0)+n}
        if r.get('offlineAt'): s.update(chat=None,page=None);self.set(False,'直播已結束，等它重開');return 60
        s['quiet']=0 if n else s['quiet']+1
        w=max(r.get('pollingIntervalMillis',2000)/1000,4 if s['quiet']<8 else 10)
        if self.bucket<COST: w=max(w,COST*3600*HOURS/BUDGET)     # 額度快用完就照平均速度讀
        return w
