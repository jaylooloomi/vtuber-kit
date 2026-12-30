"""無人值守：紀錄、重開後接著讀留言、沒人用就關、一個埠只能開一個、看守程式。假時鐘、假回應，不連外面：python tests/test_unattended.py"""
import io,json,os,signal,subprocess,sys,tempfile,threading,time,unittest,urllib.request
from contextlib import redirect_stdout
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0,str(Path(__file__).parents[1]))
import record,server,watch,youtube
from chat import Chat
from youtube import YouTube
HERE=Path(__file__).parent;AI=HERE.parent
class Clock:
    def __init__(s,t=1_800_000_000.0): s.t=t
    def __call__(s): return s.t
class Tmp(unittest.TestCase):
    def setUp(s):
        d=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);s.addCleanup(d.cleanup);s.dir=Path(d.name);s.clock=Clock()
        s.log=record.Log(s.clock);s.log.open('t.log',s.dir)
        for m in(server,watch,youtube): p=mock.patch.object(m,'LOG',s.log);p.start();s.addCleanup(p.stop)
        out=redirect_stdout(io.StringIO());out.__enter__();s.addCleanup(out.__exit__,None,None,None)
    def lines(s): return (s.dir/'t.log').read_text(encoding='utf-8').splitlines() if (s.dir/'t.log').exists() else []
class R(Tmp):
    def test_time_event_reason(s):
        s.log.write('換人','角色檔壞了\n第二行');s.assertRegex(s.lines()[0],r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[換人\] 角色檔壞了 第二行$');s.assertEqual(len(s.lines()),1)
    def test_size_limit(s):
        with mock.patch.object(record,'MAX',5000):
            for i in range(1000): s.log.write('事件',f'第 {i} 筆')
            s.assertLess(sum(f.stat().st_size for f in s.dir.iterdir()),12000);s.assertIn('第 999 筆',s.lines()[-1])
            with mock.patch.object(Path,'replace',side_effect=PermissionError):   # 有人正開著，換不了檔
                for i in range(1000): s.log.write('事件',f'第 {i} 筆')
            s.assertLess(sum(f.stat().st_size for f in s.dir.iterdir()),16000)
    def test_failures_do_not_flood(s):
        for _ in range(300): s.log.fail('語音','TimeoutError');s.clock.t+=1
        s.assertLessEqual(len(s.lines()),6);s.assertIn('[語音失敗] TimeoutError',s.lines()[0]);s.assertIn('連續第',s.lines()[-1])
        s.log.ok('語音');s.assertIn('[語音恢復] 失敗 300 次，前後 300 秒',s.lines()[-1]);n=len(s.lines());s.log.ok('語音');s.assertEqual(len(s.lines()),n)
    def test_broken_disk_or_screen_is_ignored(s):
        with mock.patch.object(Path,'open',side_effect=OSError),mock.patch('builtins.print',side_effect=UnicodeEncodeError('cp950','x',0,1,'x')): s.log.write('事件','原因')
class Y(Tmp):
    """假的 YouTube：all 是聊天室裡全部的留言，每次照官方那樣把最近的都給"""
    def item(s,i,text,ago): return {'id':i,'snippet':{'type':'textMessageEvent','publishedAt':datetime.fromtimestamp(s.clock.t-ago,timezone.utc).isoformat().replace('+00:00','Z'),'textMessageDetails':{'messageText':text}},'authorDetails':{'channelId':'U'+i,'displayName':'觀眾'+i}}
    def boot(s,video='abcdefghijk'):
        """開一次伺服器、接上、讀一次；回傳 (留言, youtube)"""
        chat=Chat(int(s.clock.t*1000));y=YouTube(chat,lambda p,q:{'items':[{'liveStreamingDetails':{'activeLiveChatId':'C'}}]} if p=='videos' else {'items':s.all},s.clock,s.dir/'youtube.json')
        def once(self,v,st,since,step=YouTube.step): e=self.run;e.wait=lambda sec:e.set();return step(self,v,st,since)   # 讀一次、存好，等下一次的時候就停
        with mock.patch.object(YouTube,'step',once): y.connect(video);[t.join(5) for t in threading.enumerate() if t is not threading.current_thread() and t.daemon and 'loop' in t.name]
        return chat,y
    def test_restart_keeps_reading_where_it_stopped(s):
        s.all=[s.item('a','很舊的',500)];chat,_=s.boot();s.assertEqual(chat.since(0),[],'接上之前的舊留言不回')
        s.clock.t+=5;s.all.append(s.item('b','重開前看過的',1));first,_=s.boot();b=first.since(0);s.assertEqual([c['mid'] for c in b],['b'])
        s.clock.t+=1;s.all.append(s.item('c','關著的時候來的',0));s.clock.t+=90;again,_=s.boot()
        new=again.since(b[-1]['id']);s.assertIn('c',[c['mid'] for c in new],'重開後漏掉留言');s.assertNotIn('a',[c['mid'] for c in new])
        s.assertTrue(all(c['id']>b[-1]['id'] for c in new),'重開後的編號要比之前的大')
    def test_no_resume_when_other_video_or_long_ago_or_disconnected(s):
        for how in('別場','太久','按了中斷'):
            s.all=[];_,y=s.boot();s.all=[s.item('x'+how,'嗨',-1)]
            if how=='按了中斷': y.disconnect()
            s.clock.t+=3600 if how=='太久' else 60
            s.assertEqual(s.boot('zzzzzzzzzzz' if how=='別場' else 'abcdefghijk')[0].since(0),[],how)
    def test_restart_does_not_refill_quota(s):
        s.all=[];_,y=s.boot();y.bucket=3;y.save('abcdefghijk');s.clock.t+=10;_,again=s.boot();s.assertLess(again.bucket,10)
    def test_state_file_and_log_have_no_private_data(s):
        s.all=[s.item('p','秘密留言',-1)];s.clock.t+=5;chat,y=s.boot();s.assertEqual(len(chat.since(0)),1);text=(s.dir/'youtube.json').read_text(encoding='utf-8')+'\n'.join(s.lines())
        for w in('秘密留言','觀眾p','abcdefghijk'): s.assertNotIn(w,text)
        s.assertIn('[YouTube] 已接上',text)
class I(Tmp):
    def idle(s,keep='show'): u=server.Use(s.clock);return u,server.Idle(u,keep,s.clock)
    def run_for(s,i,sec,each=lambda:None):
        q=0
        for _ in range(int(sec//5)): s.clock.t+=5;each();q=max(q,i.look())
        return q
    def test_show_keeps_it_on(s): u,i=s.idle();s.assertLess(s.run_for(i,8*3600,lambda:u.touch('show','page')),1)
    def test_nobody(s):
        u,i=s.idle();s.assertGreaterEqual(s.run_for(i,1800),1800);u.touch('show');s.assertEqual(i.look(),0)
    def test_condition(s):
        for keep,most in(('show',1800),('page',0)): u,i=s.idle(keep);s.assertEqual(s.run_for(i,1800,lambda:u.touch('page')),most,keep)
    def test_background_tab_once_a_minute(s):
        u,i=s.idle();n=[0]
        def tick():
            n[0]+=1
            if n[0]%12==0: u.touch('show')
        s.assertLess(s.run_for(i,4*3600,tick),120)
    def test_sleep_does_not_count(s):
        u,i=s.idle();u.touch('show');i.look();s.clock.t+=8*3600;s.assertLess(i.look(),60)
    def test_who_counts(s):
        """開始後問留言才算在演；看守程式和別的程式送留言不算"""
        use=server.Use();h=server.Httpd(('127.0.0.1',0),server.H);threading.Thread(target=h.serve_forever,daemon=True).start();s.addCleanup(h.server_close);s.addCleanup(h.shutdown)
        def get(p,d=None): return json.load(urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{h.server_port}{p}',d and json.dumps(d).encode(),{'X-Live':'1'}),timeout=5))
        with mock.patch.object(server,'use',use):
            get('/health');get('/comment',{'name':'甲','text':'秘密留言'});s.assertEqual(get('/health'),{'show':None,'page':None})
            get('/youtube');s.assertIsNone(use.ago('show'));s.assertIsNotNone(use.ago('page'));get('/comments?after=0');s.assertIsNotNone(use.ago('show'))
            get('/event',{'list':[{'what':'swap','why':'角色檔壞了','ago':40},{'what':'亂寫的','why':'x'},'壞的']});s.assertEqual(len(s.lines()),1);s.assertRegex(s.lines()[0],r'\[換人\] 角色檔壞了（40 秒前）$')
        s.assertNotIn('秘密留言',''.join(s.lines()))
class Proc:
    def __init__(s): s.code=None;s.closed=False
    def poll(s): return s.code
    def close(s): s.closed=True;s.code=1 if s.code is None else s.code
class W(Tmp):
    def setUp(s):
        super().setUp();s.servers=[];s.pages=[];s.h={'show':1,'page':1};s.killed=[]
        def make(l): p=Proc();l.append(p);return p
        s.make=make;p=mock.patch.object(watch,'kill_tree',lambda p:(s.killed.append(p),setattr(p,'code',1)));p.start();s.addCleanup(p.stop)
    def start(s,limit=2,page=True):
        s.w=watch.Watch(lambda:s.make(s.servers),(lambda:s.make(s.pages)) if page else None,limit,lambda:s.h,lambda p:None,s.clock,lambda t:setattr(s.clock,'t',s.clock.t+t));return s.run_for(4)
    def run_for(s,sec):
        for _ in range(int(sec//2)):
            s.clock.t+=2;c=s.w.look()
            if c is not None: return c
    def n(s): return len(s.servers),len(s.pages)
    def test_page_opens_after_server_is_up(s): s.h=None;s.start();s.assertEqual(s.n(),(1,0));s.h={'page':None};s.run_for(4);s.assertEqual(s.n(),(1,1))
    def test_page_closed(s):
        s.start();s.pages[0].code=0;s.h={'page':60};s.run_for(8);s.assertEqual(s.n(),(1,1),'要再確認一下');s.run_for(8);s.assertEqual(s.n(),(1,2));s.assertTrue(s.pages[0].closed);s.assertIn('[頁面沒了] 視窗被關掉',''.join(s.lines()));s.assertNotIn('伺服器沒了',''.join(s.lines()))
    def test_page_crashed_is_told_apart(s): s.start();s.pages[0].code=3221225477;s.h={'page':60};s.run_for(16);s.assertEqual(s.n(),(1,2));s.assertIn('[頁面沒了] 瀏覽器當掉或被強制關掉（結束碼 3221225477）',''.join(s.lines()))
    def test_page_frozen(s): s.start();s.h={'page':60};s.run_for(80);s.assertEqual(s.n(),(1,1));s.run_for(20);s.assertEqual(s.n(),(1,2))
    def test_server_killed(s):
        s.start();s.servers[0].code=1;s.run_for(4);s.assertEqual(s.n(),(2,1),'只重開伺服器，頁面不動');s.assertFalse(s.pages[0].closed);t=''.join(s.lines());s.assertIn('伺服器沒了',t);s.assertNotIn('頁面沒了',t)
        s.h={'page':None};s.run_for(60);s.assertEqual(s.n(),(2,1),'伺服器剛重開，要給頁面時間連回來')
    def test_server_hung(s):
        s.start();s.h=None;s.run_for(40);s.assertEqual(s.n(),(1,1));s.run_for(8);s.assertEqual(s.n(),(2,1));s.assertEqual(s.killed,[s.servers[0]],'卡住的要先關掉')
    def test_short_hiccups_are_fine(s):
        s.start()
        for _ in range(50): s.h=None;s.run_for(30);s.h={'page':1};s.run_for(2)
        for _ in range(50): s.h={'page':59};s.run_for(60);s.h={'page':1};s.run_for(2)   # 背景分頁一分鐘才動一次
        s.assertEqual(s.n(),(1,1))
    def test_sleep_is_not_a_crash(s):
        s.start()
        for bad in(None,{'page':8*3600}): s.h=bad;s.clock.t+=8*3600;s.assertIsNone(s.w.look());s.h={'page':1};s.run_for(2)
        s.assertEqual(s.n(),(1,1))
    def test_normal_close_is_not_restarted(s):
        s.start();s.servers[0].code=0;s.assertEqual(s.run_for(60),0);s.assertEqual(s.n(),(1,1));s.assertIn('正常關閉',s.lines()[-1]);s.w.close(0);s.assertFalse(s.pages[0].closed,'頁面留著，不露出桌面')
    def test_limits(s):
        for which in('伺服器','頁面'):
            s.servers.clear();s.pages.clear();s.killed.clear();s.h={'page':1};s.assertIsNone(s.start());code=None
            for _ in range(9):
                if which=='頁面': s.pages[-1].code=0;s.h={'page':60}
                else: s.servers[-1].code=1
                code=s.run_for(40)
                if code is not None: break
            s.assertEqual(code,1);s.assertEqual(s.n(),(3,1) if which=='伺服器' else (1,3));s.assertRegex(s.lines()[-1],r'\[看守結束\] '+which+'已經重開 2 次')
    def test_port_taken(s): s.h=None;s.start();s.servers[0].code=watch.BUSY;s.assertEqual(s.run_for(60),watch.BUSY);s.assertEqual(s.n(),(1,0));s.assertEqual(watch.BUSY,server.BUSY)
    def test_page_opened_by_obs(s):
        s.start(page=False);s.h={'page':300};s.assertIsNone(s.run_for(600));s.assertEqual(s.n(),(1,0));s.assertEqual(sum('頁面沒了' in l for l in s.lines()),1);s.h={'page':1};s.run_for(2);s.assertIn('頁面回來了',s.lines()[-1])
    def test_ctrl_c_closes_page(s): s.start();s.w.close(None);s.assertTrue(s.pages[0].closed)
class O2(unittest.TestCase):
    def test_ids_grow_across_restarts(s):
        code="import sys;sys.path.insert(0,sys.argv[1]);import server;server.chat.add('甲','嗨');print(server.chat.since(0)[0]['id'])"
        a,b=[int(subprocess.run([sys.executable,'-c',code,str(AI)],capture_output=True,text=True,timeout=60).stdout) for _ in range(2)];s.assertGreater(b,a)
FAKE='''import sys;sys.path.insert(0,sys.argv.pop(1))
import brain,record,server
from pathlib import Path
record.DIR=Path(sys.argv.pop(1));brain.Brain.warm=lambda self:None;server.YouTube.connect=lambda self,u:print('接了 YouTube',flush=True);server.main()'''
class O(Tmp):
    """真的把伺服器開起來"""
    def boot(s,port,*a,**env):
        p=s._boot(port,*a,**env);s.addCleanup(lambda:p.poll() is None and (p.kill(),p.wait(10)));return p   # 測試失敗也不留下伺服器
    def _boot(s,port,*a,**env): return subprocess.Popen([sys.executable,'-c',FAKE,str(AI),str(s.dir),*a],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',env={**os.environ,'PORT':str(port),'PYTHONIOENCODING':'utf-8',**env},creationflags=getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0))
    def port(s):
        with server.Httpd(('127.0.0.1',0),server.H) as h: return h.server_port
    def ready(s,p,port):
        end=time.monotonic()+30
        while time.monotonic()<end and p.poll() is None:
            try: return urllib.request.urlopen(f'http://127.0.0.1:{port}/health',timeout=5).read()
            except OSError: time.sleep(.1)
        s.fail('伺服器沒開起來')
    def test_second_on_same_port(s):
        port=s.port();a=s.boot(port);s.addCleanup(a.communicate,timeout=10);s.addCleanup(a.kill);s.ready(a,port);log=(s.dir/'server.log').read_bytes()
        b=s.boot(port,'abcdefghijk');out=b.communicate(timeout=30)[0];s.assertEqual(b.returncode,server.BUSY,out);s.assertIn(f'{port} 埠已經有程式在用',out);s.assertNotIn('Traceback',out);s.assertNotIn('接了 YouTube',out,'沒開起來就不能去用額度')
        s.assertIsNone(a.poll());s.ready(a,port);s.assertEqual((s.dir/'server.log').read_bytes(),log)
        a.kill();a.wait(10);c=s.boot(port);s.addCleanup(c.communicate,timeout=10);s.addCleanup(c.kill);s.ready(c,port)   # 被砍掉以後，同一個埠馬上能再開
    def test_idle_closes_normally(s):
        port=s.port();p=s.boot(port,IDLE_MINUTES='0.05');out=p.communicate(timeout=40)[0];s.assertEqual(p.returncode,0,out);t=(s.dir/'server.log').read_text(encoding='utf-8');s.assertIn('[伺服器啟動]',t);s.assertRegex(t,r'\[伺服器關閉\] 0.05 分鐘沒有節目在演')
    def test_idle_zero_never_closes(s):
        port=s.port();p=s.boot(port,IDLE_MINUTES='0');s.addCleanup(p.communicate,timeout=10);s.addCleanup(p.kill);s.ready(p,port);time.sleep(2);s.assertIsNone(p.poll())
    @unittest.skipUnless(os.name=='nt','只有 Windows 用這種方式關')
    def test_asked_to_close_is_normal(s):
        port=s.port();p=s.boot(port);s.ready(p,port);watch.close_server(p);s.assertEqual(p.returncode,0);p.communicate();s.assertIn('[伺服器關閉] 收到關閉通知',(s.dir/'server.log').read_text(encoding='utf-8'))
if __name__=='__main__': unittest.main()
