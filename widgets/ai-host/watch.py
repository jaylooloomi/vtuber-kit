"""看守程式：開伺服器和主持人頁面，之後一直看著。哪一個沒了就只重開那一個，有次數上限，超過就停下並寫進紀錄。

視窗用訪客模式開：不登入任何帳號、不同步、不載入擴充功能。

用法：python watch.py [YouTube 直播網址] [--query "obs=1&autostart=1&host=02"] [--no-page] [--restarts 5] [--browser edge] [--obs]
預設用 Chrome。找不到就停下來，不會自己改開 Edge；要用 Edge 得加 --browser edge。
--obs 會一起看 OBS 有沒有停住，只通報、不重開，見 obs_watch.py。
收工：在這個視窗按 Ctrl+C，頁面和伺服器會一起關。只關掉主持人頁面會被當成意外，會再打開。
"""
import argparse,json,os,shutil,signal,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
import obs_watch
from brain import kill_tree
from record import LOG
HERE=Path(__file__).parent;PORT=int(os.environ.get('PORT','8766'));BUSY=3   # BUSY 和 server.py 的一樣
STEP=2          # 秒。每隔多久看一次
START=90        # 伺服器剛開，最多等多久
HUNG=45         # 伺服器一直不回應，多久算卡住。電腦忙的時候實測會慢 20 秒，留兩倍以上
LOAD=120        # 頁面剛開，最多等多久
SILENT=90       # 頁面多久沒聲音算不見。瀏覽器對背景分頁最少一分鐘才讓它動一次，要比那個長
CLOSED=10       # 瀏覽器程式已經結束，再確認這麼久就算
TRY=600         # 頁面活著，但過了這麼久還沒開演（頁面自己會再試幾次，大約六分鐘）
PREFIX='ai-host-page-'   # 暫存設定檔的名字
# 不登入、不同步要明講：Edge 的新設定檔會自己登入 Windows 的帳號，把密碼、書籤、擴充功能都同步進來
FLAGS=['--guest','--allow-browser-signin=false','--disable-features=msImplicitSignin','--disable-sync','--disable-extensions','--disable-component-extensions-with-background-pages',
    '--no-first-run','--no-default-browser-check','--disable-background-mode','--autoplay-policy=no-user-gesture-required','--window-size=1280,720',
    '--disable-domain-blocking-for-3d-apis',   # 顯示卡驅動重設兩次，瀏覽器就不再讓這個網站畫 3D，怎麼重載都沒用
    '--disable-background-timer-throttling','--disable-renderer-backgrounding','--disable-backgrounding-occluded-windows']   # 沒人按過也能出聲；被別的視窗蓋住也照常演
BROWSERS={'chrome':('Chrome',('google-chrome','chrome','chromium'),'Google/Chrome/Application/chrome.exe'),'edge':('Edge',('msedge','microsoft-edge'),'Microsoft/Edge/Application/msedge.exe')}
def find_browser(which):
    _,names,f=BROWSERS[which]
    for n in names:
        if shutil.which(n): return shutil.which(n)
    for d in filter(os.environ.get,('ProgramFiles(x86)','ProgramFiles','LocalAppData')):
        p=Path(os.environ[d])/f
        if p.is_file(): return str(p)
class Page:
    """自己的瀏覽器視窗，每次都用新的暫存設定檔：不碰平常用的瀏覽器，當掉重開也不會跳出「還原分頁」。"""
    def __init__(self,exe,url):
        self.dir=tempfile.mkdtemp(prefix=PREFIX);self.p=subprocess.Popen([exe,'--app='+url,'--user-data-dir='+self.dir,*FLAGS],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def poll(self): return self.p.poll()
    def close(self):
        if self.p.poll() is None: kill_tree(self.p)
        for _ in range(10):                      # 瀏覽器剛關，檔案可能還沒放開
            shutil.rmtree(self.dir,ignore_errors=True)
            if not os.path.exists(self.dir): return
            time.sleep(.3)
        LOG.write('暫存設定檔沒刪乾淨','下次啟動時再清')
def in_use(d):
    """有沒有瀏覽器正在用這份設定檔。瀏覽器開著的時候會一直佔住鎖檔，結束就放開。"""
    try:
        if os.name=='nt': (d/'lockfile').unlink()          # 有人開著就刪不掉
        else: os.kill(int(os.readlink(d/'SingletonLock').rsplit('-',1)[1]),0)
        return os.name!='nt'
    except (FileNotFoundError,ProcessLookupError): return not (d/'Local State').exists() and time.time()-d.stat().st_mtime<120   # 剛建好、瀏覽器還沒開起來
    except (OSError,ValueError,IndexError): return True
def sweep():
    """看守程式被強制關掉時會留下設定檔：清掉沒有程式在用的，只清自己這個名字開頭的。"""
    n=0
    for d in Path(tempfile.gettempdir()).glob(PREFIX+'*'):
        try:
            if d.is_symlink() or not d.is_dir() or in_use(d): continue
        except OSError: continue
        shutil.rmtree(d,ignore_errors=True);n+=not d.exists()
    if n: LOG.write('清掉舊的暫存設定檔',f'{n} 份')
def open_server(args):
    # 自己一組：Ctrl+C 只有看守程式收到，由它決定怎麼關
    return subprocess.Popen([sys.executable,str(HERE/'server.py'),*args],creationflags=getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0))
def close_server(p):
    if p.poll() is not None: return
    try: p.send_signal(getattr(signal,'CTRL_BREAK_EVENT',signal.SIGTERM));p.wait(30)   # 請它自己收尾
    except (OSError,subprocess.TimeoutExpired): kill_tree(p)
def health():
    """伺服器說的 {show,page,start,draw}；沒有回應是 None。"""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/health',timeout=5) as f: return json.load(f)
    except (OSError,ValueError): return None
class Watch:
    """look() 看一次，回傳 None 繼續，或結束碼：0 正常收工，1 重開次數用完，BUSY 埠被佔用。open_page 是 None 代表頁面由別人開（例如 OBS），只記錄、不重開。"""
    def __init__(self,open_server,open_page,limit,health=health,close_server=close_server,clock=time.monotonic,sleep=time.sleep):
        self.open_server,self.open_page,self.limit,self.health,self.close_server,self.clock,self.sleep=open_server,open_page,limit,health,close_server,clock,sleep
        self.count={'伺服器':0,'頁面':0};self.page=None;self.slow=False;self.last=clock();self.run_server()
    def run_server(self): self.server=self.open_server();self.up=False;self.deaf=0;self.silent=0
    def run_page(self): self.page=self.open_page() if self.open_page else None;self.born=self.clock();self.seen=False;self.silent=self.idle=0;self.gone=self.told=False
    def look(self):
        # 照真正看著的時間算：電腦睡著或這支程式自己被卡住的時間不算
        t=self.clock();gap=min(t-self.last,10);self.last=t
        code=self.server.poll()
        if code==0: LOG.write('看守結束','伺服器正常關閉'+('；頁面一直沒開演' if getattr(self,'idle',0) else ''));return 0
        if code==BUSY and not self.count['伺服器']: LOG.write('看守結束','埠已經有程式在用');return BUSY
        if code is not None: return self.lost('伺服器',f'程式不見了（結束碼 {code}）')
        h=self.health()
        if h is None:
            self.deaf+=gap;most=HUNG if self.up else START
            return self.lost('伺服器',f'{most} 秒沒有回應') if self.deaf>=most else None
        self.deaf=0;d=h.get('draw') or {}
        if d.get('slow') is not None and d['slow']!=self.slow: self.slow=d['slow'];LOG.write('畫面變慢' if self.slow else '畫面恢復',d.get('why') or '')   # 只通報，不重開
        if not self.up:
            self.up=True
            if not hasattr(self,'seen'): self.run_page()   # 頁面只在第一次跟著開；伺服器重開時頁面還在演，不動它
        code=self.page.poll() if self.page else None;closed=code is not None
        # 比這個頁面還早的是上一個頁面留下的；自己的視窗已經關了，那就是別的分頁在回報：都不算
        if not closed and h.get('page') is not None and h['page']<min(10,t-self.born):
            if self.gone: LOG.write('頁面回來了')
            self.seen=True;self.silent=0;self.gone=False
            if not h.get('start'): self.idle=0;self.told=False;return None   # 已經開演，或是要等人按的手動模式
            self.idle+=gap
            if h['start']=='stuck' or self.idle>=TRY: return self.unstarted('頁面自己再試的次數用完了' if h['start']=='stuck' else f'{TRY//60} 分鐘都沒開始')
            return None
        self.silent+=gap
        most=CLOSED if closed else SILENT if self.seen else LOAD
        if self.silent<most or self.gone: return None
        return self.lost('頁面','視窗被關掉' if code==0 else f'瀏覽器當掉或被強制關掉（結束碼 {code}）' if closed else f'{most} 秒沒有動靜')
    def unstarted(self,why):
        if self.open_page: return self.lost('頁面',why,'頁面活著但沒開演')
        if not self.told: self.told=True;LOG.write('頁面活著但沒開演',why+'。頁面不是這裡開的，要請人去看')
    def lost(self,which,why,event=''):
        LOG.write(event or which+'沒了',why)
        if which=='頁面' and not self.open_page: self.gone=True;return None
        if which=='伺服器' and self.server.poll() is None: kill_tree(self.server)   # 卡住的不會自己收尾
        self.count[which]+=1;n=self.count[which]
        if n>self.limit: LOG.write('看守結束',f'{which}已經重開 {self.limit} 次還是不行，不再重開。最後一次：{event or which+"沒了"}，{why}');return 1
        if which=='頁面': self.page.close()
        self.sleep(min(30,2**n));LOG.write('重開'+which,f'第 {n} 次，最多 {self.limit} 次')
        self.run_server() if which=='伺服器' else self.run_page()
        self.last=self.clock();return None
    def close(self,code,quiet=lambda:None):
        """收尾。伺服器自己關了、或救不回來：頁面留著，觀眾看到的還是主持人或安全畫面，不是桌面；等有人關掉它再刪設定檔。"""
        try:
            if self.page and code is not None and self.server.poll() is not None and self.page.poll() is None:
                LOG.write('主持人視窗留著','關掉它，或在這裡按 Ctrl+C，就會結束')
                while self.page.poll() is None: self.sleep(STEP)
        except KeyboardInterrupt: pass
        finally:
            quiet()
            if self.page: self.page.close()
            self.close_server(self.server)
def main():
    a=argparse.ArgumentParser(description='開主持人並一直看著，沒了就重開');a.add_argument('url',nargs='?',help='YouTube 直播網址，可以不給')
    a.add_argument('--query',default='obs=1&autostart=1',help='直播頁網址 ? 後面那段');a.add_argument('--no-page',action='store_true',help='頁面由 OBS 開，這裡只看著、不開也不重開');a.add_argument('--restarts',type=int,default=5,help='伺服器和頁面各自最多重開幾次');a.add_argument('--browser',choices=list(BROWSERS),default='chrome',help='用哪個瀏覽器開主持人視窗，預設 chrome');a.add_argument('--obs',action='store_true',help='一起看 OBS 有沒有停住，只通報、不重開。OBS 裡要先裝 obs-watch.lua')
    a=a.parse_args();exe=None if a.no_page else find_browser(a.browser)
    if not a.no_page and not exe: sys.exit(f'找不到 {BROWSERS[a.browser][0]}，沒有開始。請先安裝再執行一次。'+('一定要用 Edge 的話，加 --browser edge。' if a.browser=='chrome' else '')+'頁面由 OBS 開的話，加 --no-page。')
    LOG.open('watch.log');LOG.write('看守開始','只看著，不開頁面' if a.no_page else '');sweep()
    def stop(*_): raise KeyboardInterrupt
    for n in('SIGTERM','SIGBREAK','SIGHUP'):
        if hasattr(signal,n): signal.signal(getattr(signal,n),stop)
    w=code=None;end=obs_watch.start() if a.obs else None
    try:
        w=Watch(lambda:open_server([a.url] if a.url else []),None if a.no_page else lambda:Page(exe,f'http://127.0.0.1:{PORT}/live.html?{a.query}'),a.restarts)
        while code is None: time.sleep(STEP);code=w.look()
    except KeyboardInterrupt: LOG.write('看守結束','按了 Ctrl+C 或關掉視窗')
    finally:
        def quiet():
            for n in('SIGINT','SIGTERM','SIGBREAK'):
                if hasattr(signal,n): signal.signal(getattr(signal,n),signal.SIG_IGN)   # 再按一次不打斷收尾
        if code is None: quiet()
        if w: w.close(code,quiet)
        if end: end()
    sys.exit(code or 0)
if __name__=='__main__': main()
