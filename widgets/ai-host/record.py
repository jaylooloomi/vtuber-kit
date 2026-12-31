"""長時間紀錄：什麼時候、發生什麼事、為什麼。放在 logs/（不進版控）。只寫事件和原因，留言內容、觀眾名字、網址都不寫。"""
import re,threading,time
from pathlib import Path
DIR=Path(__file__).parent/'logs'
MAX=1_000_000   # 一個檔最大 1 MB，滿了換一次檔，所以每種紀錄最多約 2 MB
AGAIN=60        # 一直失敗時，每隔這麼多秒才再記一次
class Log:
    def __init__(self,clock=time.time): self.path=None;self.clock=clock;self.lock=threading.Lock();self.bad={}
    def open(self,name,folder=None): f=Path(folder or DIR);f.mkdir(parents=True,exist_ok=True);self.path=f/name   # 沒呼叫就只印在畫面上
    def write(self,event,why=''):
        line=re.sub(r'[\x00-\x1f\x7f]',' ',time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(self.clock()))+f' [{event}] {why}').rstrip()
        with self.lock:
            try: print(line,flush=True)
            except (OSError,ValueError): pass    # 視窗關了，或畫面的編碼印不出來
            if self.path:
                try: self._save(line+'\n')
                except OSError: pass             # 寫不進去不能影響節目
    def _save(self,line):
        size=self.path.stat().st_size if self.path.exists() else 0
        if size>=MAX:
            try: self.path.replace(self.path.with_name(self.path.name+'.1'));size=0
            except OSError: pass                 # 有人正開著看，先接著寫
        if size<MAX*1.5:
            with self.path.open('a',encoding='utf-8') as f: f.write(line)
    def fail(self,what,why):
        """會連續發生的失敗：第一次馬上記，之後每分鐘記一次次數，不洗版。"""
        with self.lock:
            t=self.clock();b=self.bad.setdefault(what,{'from':t,'told':None,'n':0});b['n']+=1
            if b['told'] is not None and t-b['told']<AGAIN: return
            b['told']=t;n=b['n']
        self.write(what+'失敗',why+(f'（連續第 {n} 次）' if n>1 else ''))
    def ok(self,what):
        with self.lock: b=self.bad.pop(what,None)
        if b: self.write(what+'恢復',f'失敗 {b["n"]} 次，前後 {self.clock()-b["from"]:.0f} 秒')
LOG=Log()
