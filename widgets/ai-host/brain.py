"""主持人的腦：一個常駐、沒有任何工具權限的 Claude 程序。留言只會變成文字，碰不到這台電腦。"""
import json,os,queue,re,shutil,subprocess,tempfile,threading,time
from pathlib import Path
from record import LOG
HERE=Path(__file__).parent
MODEL=os.environ.get('HOST_MODEL','claude-haiku-5-5')
TURNS=30          # 每個程序用這麼多輪就換新的，避免越講越慢
WARM_TIMEOUT=60   # 電腦忙的時候，開一個 claude 加第一句話可能要半分鐘
MOODS={'joy','wow','oops','calm'}
EMOJI=re.compile('[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]')
BAD=re.compile(r'https?:|www\.|\.com|@\w|\d{7,}|system prompt|系統提示|persona|JSON|我是真人|我不是\s*(AI|機器人)|身為(一個)?(AI|人工智慧)(助理|模型|語言模型)',re.I)

def clean(t):
    t=EMOJI.sub('',str(t)).replace('\n',' ').replace('～','').strip().strip('"「」')
    return re.sub(r'\s+',' ',t)

def parse(raw):
    m=re.search(r'\{.*\}',raw or '',re.S)
    if not m: return None
    try: d=json.loads(m.group(0))
    except ValueError: return None
    if not isinstance(d,dict): return None
    t=clean(d.get('say') or '')
    if len(t)>56:                       # 太長就停在完整的一句
        cut=max(t.rfind(c,0,56) for c in '。！？!?')
        if cut<8: return None
        t=t[:cut+1]
    if BAD.search(t): return None
    return {'say':t,'mood':d.get('mood') if d.get('mood') in MOODS else 'calm','to':clean(d.get('to') or '')[:20]}

def kill_tree(p):
    """連同它開的程序一起關掉。Windows 上外面常包一層（.cmd、虛擬環境的 python），只殺外層會留下裡面那個。"""
    if os.name=='nt':
        try: subprocess.run(['taskkill','/F','/T','/PID',str(p.pid)],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=10)
        except (OSError,subprocess.TimeoutExpired): pass   # 沒殺成，下面的 kill 照做
    try: p.kill();p.wait(5)
    except (OSError,subprocess.TimeoutExpired): pass

class Proc:
    def __init__(self):
        exe=shutil.which('claude')
        if not exe: raise RuntimeError('找不到 claude 指令')
        cwd=Path(tempfile.gettempdir())/'ai-host-empty';cwd.mkdir(exist_ok=True)
        self.p=subprocess.Popen([exe,'-p','--model',MODEL,'--tools','','--strict-mcp-config','--setting-sources','','--no-session-persistence','--disable-slash-commands',
            '--input-format','stream-json','--output-format','stream-json','--verbose','--system-prompt-file',str(HERE/'persona.md')],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,cwd=cwd,encoding='utf-8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.q=queue.Queue();self.turns=0
        threading.Thread(target=self._read,daemon=True).start()
    def _read(self):
        for l in self.p.stdout:
            try: d=json.loads(l)
            except ValueError: continue
            if d.get('type')=='result': self.q.put(d)
        self.q.put(None)
    def ask(self,text,timeout):
        self.turns+=1
        self.p.stdin.write(json.dumps({'type':'user','message':{'role':'user','content':text}},ensure_ascii=False)+'\n');self.p.stdin.flush()
        d=self.q.get(timeout=timeout)
        if d is None or d.get('is_error'): raise RuntimeError('AI 沒有回應')
        return d
    def close(self):
        if self.p.poll() is None: kill_tree(self.p)

class Brain:
    def __init__(self):
        self.lock=threading.Lock();self.cur=None;self.spare=None;self.fails=0;self.retry=0
        self.warming=threading.Lock();self.thread=None;self.closed=False
        self.guard=threading.Lock();self.procs=set()   # guard 保護 cur／spare／procs；procs 是所有還沒收掉的程序
        self.stats={'calls':0,'fail':0,'rejected':0,'sec':[],'usd':0.0}
    def _prepare(self):
        p=None
        try:
            with self.guard:        # 開程序和登記要一起做，close() 才不會漏掉
                if self.closed: return
                p=Proc();self.procs.add(p)
            p.ask('先暖場，隨便講一句開台的話。',WARM_TIMEOUT)
            with self.guard:
                if not self.closed: self.spare,p=p,None;self.fails=0
        except Exception as e:
            self.fails+=1;self.retry=time.time()+min(120,3*2**min(self.fails,6));LOG.fail('AI','開新程序 '+type(e).__name__)   # 連續失敗就越等越久
        finally:
            if p: self._drop(p)     # 沒用上的程序一定關掉
            self.warming.release()
    def _drop(self,p):
        p.close()                   # 關完才從名單拿掉，中途 close() 仍看得到它
        with self.guard: self.procs.discard(p)
    def warm(self):
        """背景開一個備用程序；同時間只開一個。"""
        if self.closed or self.spare or time.time()<self.retry or not self.warming.acquire(blocking=False): return
        if self.spare: return self.warming.release()
        with self.guard:
            if self.closed: return self.warming.release()
            t=threading.Thread(target=self._prepare,name='warm',daemon=True);t.start();self.thread=t
    def think(self,prompt,timeout=12):
        """回傳 {say,mood,to}；AI 拒答（台詞不合格）回 {}；忙碌、逾時、壞掉、還沒暖好回 None。"""
        if self.closed or not self.lock.acquire(blocking=False): return None
        p=old=None
        try:
            with self.guard:        # 只鎖換手這一下；ask 在鎖外，close() 不用等它
                if self.closed: return None
                if self.spare and (self.cur is None or self.cur.turns>=TURNS): old,self.cur,self.spare=self.cur,self.spare,None
                p=self.cur
            if old: self._drop(old)
            if p is None or p.turns>=TURNS-6: self.warm()
            if p is None: return None
            t=time.time();cost0=getattr(p,'usd',0)
            d=p.ask(prompt,timeout)
            p.usd=d.get('total_cost_usd') or 0
            s=self.stats;s['calls']+=1;s['usd']+=max(0,p.usd-cost0);s['sec']=(s['sec']+[round(time.time()-t,2)])[-200:]
            LOG.ok('AI');self.fails=0;r=parse(d.get('result'))
            if r is None: s['rejected']+=1
            return r or {}
        except Exception as e:
            LOG.fail('AI',type(e).__name__)
            self.stats['fail']+=1
            with self.guard:
                if self.cur is p: self.cur=None
            if p: self._drop(p)
            self.warm()
            return None
        finally: self.lock.release()
    def close(self):
        """伺服器關閉時呼叫：回來時所有 claude 程序都收掉了。"""
        with self.guard:
            self.closed=True;procs=list(self.procs);thread=self.thread;self.cur=self.spare=None
        for p in procs: self._drop(p)
        if thread: thread.join(30)
