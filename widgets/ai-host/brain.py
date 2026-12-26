"""主持人的腦：一個常駐、沒有任何工具權限的 Claude 程序。留言只會變成文字，碰不到這台電腦。"""
import json,os,queue,re,shutil,subprocess,tempfile,threading,time
from pathlib import Path
HERE=Path(__file__).parent
MODEL=os.environ.get('HOST_MODEL','claude-haiku-5-5')
TURNS=30          # 每個程序用這麼多輪就換新的，避免越講越慢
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
    if len(t)>70:                       # 太長就停在完整的一句
        cut=max(t.rfind(c,0,70) for c in '。！？!?')
        if cut<8: return None
        t=t[:cut+1]
    if BAD.search(t): return None
    return {'say':t,'mood':d.get('mood') if d.get('mood') in MOODS else 'calm','to':clean(d.get('to') or '')[:20]}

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
        try: self.p.kill()
        except OSError: pass

class Brain:
    def __init__(self):
        self.lock=threading.Lock();self.cur=None;self.spare=None;self.down=0;self.fails=0
        self.stats={'calls':0,'fail':0,'rejected':0,'sec':[],'usd':0.0}
    def _prepare(self):
        try:
            p=Proc();p.ask('先暖場，隨便講一句開台的話。',25);self.spare=p;self.fails=0
        except Exception as e:
            self.fails+=1;self.down=time.time()+min(120,3*2**min(self.fails,6));print('brain spare',type(e).__name__,flush=True)
    def warm(self): threading.Thread(target=self._prepare,daemon=True).start()
    def think(self,prompt,timeout=7):
        """回傳 {say,mood,to}；忙碌、逾時、壞掉都回 None，畫面會改用內建台詞。"""
        if time.time()<self.down or not self.lock.acquire(blocking=False): return None
        try:
            if self.cur is None or self.cur.turns>=TURNS:
                if self.spare is None:
                    if self.cur is None: self.warm();self.down=time.time()+6;return None
                else:
                    if self.cur: self.cur.close()
                    self.cur,self.spare=self.spare,None
            elif self.cur.turns==TURNS-6 and self.spare is None: self.warm()
            t=time.time();cost0=getattr(self.cur,'usd',0)
            d=self.cur.ask(prompt,timeout)
            self.cur.usd=d.get('total_cost_usd') or 0
            s=self.stats;s['calls']+=1;s['usd']+=max(0,self.cur.usd-cost0);s['sec']=(s['sec']+[round(time.time()-t,2)])[-200:]
            self.fails=0;r=parse(d.get('result'))
            if r is None: s['rejected']+=1
            return r
        except Exception as e:
            print('brain',type(e).__name__,flush=True)
            self.stats['fail']+=1;self.fails+=1
            if self.cur: self.cur.close()
            self.cur=None;self.down=time.time()+min(120,3*2**min(self.fails,6))   # 連續失敗就越等越久
            if self.spare is None: self.warm()
            return None
        finally: self.lock.release()
