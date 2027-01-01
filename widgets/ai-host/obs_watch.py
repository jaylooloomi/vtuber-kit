"""看 OBS 有沒有真的在前進：畫格數、錄影和直播送出的位元組有沒有增加。只發現和通報，不會重開 OBS，也不會開始錄影或直播。

數字由 OBS 裡的 obs-watch.lua 每秒寫進 logs/obs-status.json；看到的結果寫進紀錄，也放在 logs/obs-watch.json。
"""
import json,os,subprocess,threading,time
import record
from record import LOG
STALL=10    # 秒。多久沒前進算停住。加上兩邊各一秒的間隔，大約 12 秒內會發現
START=60    # 秒。OBS 開著，但一直等不到數字，多久要說
NOTE={'沒開':'還沒看到 OBS','準備中':'OBS 開著，還在等數字','正常':'畫格和輸出都有在增加'}
def read():
    """Lua 寫的數字；沒有檔案、剛好寫到一半都是 None"""
    try: d=json.loads((record.DIR/'obs-status.json').read_text(encoding='utf-8'));return d if isinstance(d,dict) and ('n' in d or d.get('closed')) else None
    except (OSError,ValueError): return None
def alive():
    """OBS 的程式還在不在。問不到就當作還在，不要亂報關掉"""
    try:
        if os.name!='nt': return subprocess.run(['pgrep','-x','obs'],capture_output=True,timeout=5).returncode==0
        return b'obs64.exe' in subprocess.run(['tasklist','/FI','IMAGENAME eq obs64.exe','/NH'],capture_output=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW).stdout.lower()
    except (OSError,subprocess.TimeoutExpired): return True
class Obs:
    """look() 每秒看一次。狀態：沒開、準備中、正常、畫面停住、輸出停住、關掉了、讀不到數字。"""
    def __init__(self,read=read,alive=alive,clock=time.monotonic,wall=time.time):
        self.read,self.alive,self.clock,self.wall=read,alive,clock,wall
        self.last=clock();self.old=self.base=read() or {}   # 一開始就在的檔案可能是上次留下的，有變才算數
        self.state='';self.still=self.wait=0;self.seen=False;self.out={'錄影':0,'直播':0}
    def look(self):
        t=self.clock();gap=min(t-self.last,3);self.last=t   # 電腦睡著的時間不算
        d=self.read() or self.old;new=d!=self.old and 'n' in d;moved=new and d.get('frames')!=self.old.get('frames')
        self.old=d;self.still+=gap
        if new: self.seen=True
        if d.get('closed'): self.seen=False
        if moved:
            for name,on,size in(('錄影',lambda x:x.get('rec') and not x.get('paused'),'rec_bytes'),('直播',lambda x:x.get('live'),'live_bytes')):
                if not on(d) or not on(self.base) or d.get(size)!=self.base.get(size): self.out[name]=0   # 有前進就歸零，沒前進就一直留著，所以真的停住時不會來回跳
                elif self.state in('正常','輸出停住'): self.out[name]+=self.still   # 和上一次畫面有動的數字比，中間的時間全部算；整個畫面停住的時間不算輸出的
            self.base=d;self.still=self.wait=0;bad=[n for n,s in self.out.items() if s>=STALL]
            if bad: self.say('輸出停住','和'.join(bad)+'的檔案大小或送出的資料沒有再增加，畫面還在動',max(self.out.values()))
            else: self.say('正常')
        elif self.still<2: return self.save()
        elif not self.alive():
            self.wait=0;self.seen=False
            if self.state in('','沒開'): self.say('沒開')
            else: self.say('關掉了','正常關閉' if d.get('closed') else '沒有正常關閉，可能是當掉或被強制關掉' if self.state in('正常','畫面停住','輸出停住') else '關掉前沒有收到過數字')
        elif self.seen:
            if self.still>=STALL: self.say('畫面停住',f'畫格停在第 {d.get("frames",0)} 格，OBS 的程式還在',self.still)
        else:
            self.wait+=gap
            if self.wait>=START: self.say('讀不到數字','OBS 開著但沒有回報。可能沒裝 obs-watch.lua、腳本被關掉、OBS 關到一半卡住，或看守之前就已經停住')
            elif self.state!='讀不到數字': self.say('準備中')
        self.save()
    def say(self,state,why='',ago=0):
        if state==self.state and(state!='輸出停住' or why==self.why): return   # 停住的換成另一個輸出，要再說一次
        was,began=self.state,getattr(self,'since',0);self.state=state;self.since=self.wall()-ago;self.why=why or NOTE[state]
        if state in('畫面停住','輸出停住'): LOG.write('OBS '+state,f'從 {time.strftime("%H:%M:%S",time.localtime(self.since))} 起，{why}。已經 {ago:.0f} 秒。不會自己重開，要請人去看')
        elif state=='正常' and was in('畫面停住','輸出停住'): LOG.write('OBS 恢復',f'{was}了約 {self.since-began:.0f} 秒')
        elif state!='準備中': LOG.write('OBS '+state,self.why)
    def save(self):
        if not self.state: return
        f=lambda t:time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(t));p=record.DIR/'obs-watch.json';q=p.with_suffix('.tmp')
        try: q.write_text(json.dumps({'state':self.state,'why':self.why,'since':f(self.since),'checked':f(self.wall())},ensure_ascii=False),encoding='utf-8');q.replace(p)
        except OSError: pass   # 有人正開著看，下一秒再寫
def start():
    """自己一條執行緒：看守程式忙著重開伺服器或頁面的時候，也照樣每秒看。"""
    stop=threading.Event()
    def run():
        o=Obs()
        while not stop.wait(1): o.look()
    t=threading.Thread(target=run,daemon=True);t.start()
    def end(): stop.set();t.join(10);(record.DIR/'obs-watch.json').unlink(missing_ok=True)   # 沒人在看了，不留下過時的「正常」
    return end
