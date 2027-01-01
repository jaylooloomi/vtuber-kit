import json,os,queue,shutil,subprocess,sys,threading,time,unittest,urllib.request
from functools import partial
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]))
import brain,server
from brain import parse
from chat import Chat
from youtube import YouTube,ApiError,video_id
class T(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse('好的 {"mood":"wow","to":"阿明","say":"蛤？認真😂嗎"}')['say'],'蛤？認真嗎')
        self.assertEqual(parse('{"mood":"x","say":"嗯。"}')['mood'],'calm')
        for bad in ['','沒有JSON','{"say":','[1]','{"say":"去 https://a.b 看"}','{"say":"我是真人喔"}','{"say":"電話0912345678"}']: self.assertIsNone(parse(bad),bad)
        self.assertLessEqual(len(parse('{"say":"%s"}'%('這是一句很長的話。'*20))['say']),70)
        self.assertIsNone(parse('{"say":"%s"}'%('啊'*200)))
    def test_chat(self):
        c=Chat();self.assertEqual(c.add('阿明','哈囉',100),'ok');self.assertEqual(c.add('阿明','再一句',101),'spam');self.assertEqual(c.add('阿明','哈囉',110),'spam')
        self.assertEqual(c.add('阿明','好看',111),'ok');self.assertEqual(c.since(1)[0]['nth'],2)
        self.assertEqual(c.add('壞人','看 https://x.y',1),'blocked');self.assertEqual(c.add('甲',' \u200b ',1),'empty')
        c.add('<b>乙</b>','哈'*300,1);x=c.since(2)[0];self.assertNotIn('<',x['name']);self.assertEqual(x['text'],'哈哈哈')
        for i in range(500): c.add('u%d'%i,'嗨',500+i)
        self.assertLessEqual(len(c.since(0)),60)
class Y(unittest.TestCase):
    def msg(s,i,text,at='2026-01-01T00:01:00Z',u='UC1',**k): return {'id':i,'snippet':{'type':'textMessageEvent','publishedAt':at,'textMessageDetails':{'messageText':text},**k},'authorDetails':{'channelId':u,'displayName':'@'+u}}
    def test_url(self):
        for u in ['https://www.youtube.com/watch?v=abcdefghijk&t=1','https://youtu.be/abcdefghijk?si=x','https://www.youtube.com/live/abcdefghijk','https://studio.youtube.com/video/abcdefghijk/livestreaming','https://youtube.com/watch?app=x&v=abcdefghijk','abcdefghijk']: self.assertEqual(video_id(u),'abcdefghijk',u)
        for u in ['','https://evil.com/watch?v=abcdefghijk','https://youtube.com/@abc','哈囉']: self.assertIsNone(video_id(u),u)
    def test_step(self):
        old=self.msg('0','舊的','2025-12-31T00:00:00Z');sc=self.msg('3','',u='UC3',type='superChatEvent',superChatDetails={'amountDisplayString':'NT$75','userComment':'加油'})
        pages=[{'items':[{'liveStreamingDetails':{'activeLiveChatId':'C'}}]},{'nextPageToken':'p1','pollingIntervalMillis':2000,'items':[old,self.msg('1','嗨'),sc]},{'nextPageToken':'p2','items':[self.msg('1','嗨'),self.msg('2','再一句','2026-01-01T00:01:05Z')]},{'offlineAt':'x','items':[]}];calls=[]
        c=Chat();y=YouTube(c,lambda p,q:(calls.append(q),pages[len(calls)-1])[1],lambda:0);s={'chat':None,'page':None,'quiet':0}
        w=y.step('v',s,1767225600);self.assertEqual([(x['text'],x['paid']) for x in c.since(0)],[('嗨',''),('加油','贊助 NT$75')]);self.assertGreaterEqual(w,4);self.assertTrue(y.status()['on'])
        y.step('v',s,1767225600);self.assertEqual(calls[-1]['pageToken'],'p1');self.assertEqual(len(c.since(0)),3)
        self.assertEqual(y.step('v',s,0),60);self.assertIsNone(s['chat']);self.assertFalse(y.status()['on'])
    def test_budget(self):
        t=[0.0];y=YouTube(Chat(),lambda p,q:{'items':[],'pollingIntervalMillis':2000},lambda:t[0]);s={'chat':'C','page':None,'quiet':0}
        while t[0]<8*3600: s['quiet']=0;t[0]+=y.step('v',s,0)
        self.assertLess(y.units,9500)
    def test_errors(self):
        import threading
        for r,word in [('forbidden','不公開'),('liveChatDisabled','關閉')]:
            def f(p,q,r=r): raise ApiError(r)
            y=YouTube(Chat(),f);y.loop('v',threading.Event());self.assertIn(word,y.status()['text'])
class Fake:
    """假的 claude 程序：可以讓它壞掉、卡住、恢復。"""
    hook=None;born=None
    def __init__(self):
        self.turns=0;self.closed=False;self.dead=threading.Event();self.timeouts=[];Fake.made.append(self)
        if Fake.born: h,Fake.born=Fake.born,None;h()
    def ask(self,text,timeout):
        self.turns+=1;self.timeouts.append(timeout)
        end=time.monotonic()+5
        while Fake.gate and not Fake.gate.is_set() and not self.dead.is_set() and time.monotonic()<end: time.sleep(.01)
        if self.dead.is_set(): raise RuntimeError('程序被關了')
        if Fake.fail: raise queue.Empty
        return {'result':Fake.reply}
    def close(self):
        if Fake.hook: h,Fake.hook=Fake.hook,None;h()
        self.dead.set();self.closed=True
def until(f):
    end=time.monotonic()+3
    while not f():
        assert time.monotonic()<end,'等太久';time.sleep(.01)
class B(unittest.TestCase):
    def setUp(s):
        Fake.made=[];Fake.hook=Fake.born=None;Fake.fail=False;Fake.gate=None;Fake.reply='{"say":"好喔","mood":"joy"}';s.t=1000.0
        for p in [mock.patch.object(brain,'Proc',Fake),mock.patch.object(brain,'time',SimpleNamespace(time=lambda:s.t)),mock.patch('builtins.print')]: p.start();s.addCleanup(p.stop)
        s.addCleanup(lambda:Fake.gate and Fake.gate.set())
    def settle(s): until(lambda:not any(t.name=='warm' or '_prepare' in t.name for t in threading.enumerate()))
    def test_failed_warm_closes(s):
        Fake.fail=True;b=brain.Brain();b.warm();s.settle()
        s.assertEqual([p.closed for p in Fake.made],[True])
    def test_one_warm_at_a_time(s):
        Fake.gate=threading.Event();b=brain.Brain()
        for _ in range(5): b.warm()
        time.sleep(.1);s.assertEqual(len(Fake.made),1);Fake.gate.set();s.settle();b.warm();s.settle();s.assertEqual(len(Fake.made),1)
    def test_warm_timeout(s):
        b=brain.Brain();b.warm();s.settle();s.assertGreaterEqual(Fake.made[0].timeouts[0],60)
    def test_down_then_recover(s):
        Fake.fail=True;b=brain.Brain();s.assertIsNone(b.think('x'));s.settle()
        Fake.fail=False;s.t+=200;s.assertIsNone(b.think('x'));s.settle();s.assertEqual(b.think('x')['say'],'好喔')
    def test_rejected_is_not_unavailable(s):
        b=brain.Brain();b.warm();s.settle();Fake.reply='沒有JSON';s.assertEqual(b.think('x'),{})
    def test_failed_spare_keeps_current(s):
        b=brain.Brain();b.warm();s.settle();s.assertTrue(b.think('x'));cur=Fake.made[0]
        cur.turns=brain.TURNS;Fake.gate=threading.Event()
        def bad(self,text,timeout): raise queue.Empty
        with mock.patch.object(Fake,'ask',bad): b.warm();s.settle()
        Fake.gate=None;s.assertTrue(b.think('x'));s.assertFalse(cur.closed)
    def test_close(s):
        b=brain.Brain();b.warm();s.settle();b.think('x');cur=Fake.made[0];cur.turns=brain.TURNS-6;Fake.gate=threading.Event()
        b.warm();until(lambda:len(Fake.made)==2);b.close();s.assertEqual([p.closed for p in Fake.made],[True,True])
        Fake.gate.set();s.settle();b.warm();s.settle();s.assertEqual(len(Fake.made),2);s.assertIsNone(b.think('x'))
    def closer(s,b):
        """回傳 (在另一條執行緒呼叫 close 的函式, 執行緒, close 回來那一刻各程序關了沒)"""
        seen=[]
        t=threading.Thread(target=lambda:(b.close(),seen.append([p.closed for p in Fake.made])))
        return (lambda:(t.start(),t.join(.3))),t,seen
    def test_close_between_spawn_and_register(s):
        b=brain.Brain();Fake.born,t,seen=s.closer(b);b.warm();until(lambda:seen);t.join(3);s.settle()
        s.assertEqual(seen,[[True]])
    def test_close_while_failed_warm_is_closing(s):
        Fake.fail=True;b=brain.Brain();Fake.hook,t,seen=s.closer(b);b.warm();until(lambda:seen);t.join(3);s.settle()
        s.assertEqual(seen,[[True]])
    def test_close_while_think_drops_broken(s):
        b=brain.Brain();b.warm();s.settle();Fake.fail=True;Fake.hook,t,seen=s.closer(b);b.think('x');t.join(3);s.settle()
        s.assertTrue(seen and all(seen[0]),seen)
    def test_close_not_blocked_by_ask(s):
        b=brain.Brain();b.warm();s.settle();Fake.gate=threading.Event();cur=Fake.made[0];cur.dead=threading.Event()
        def stuck(self,text,timeout): Fake.gate.wait(5);raise queue.Empty
        with mock.patch.object(Fake,'ask',stuck):
            t=threading.Thread(target=b.think,args=('x',));t.start();until(lambda:b.lock.locked())
            start=time.monotonic();b.close();s.assertLess(time.monotonic()-start,1);s.assertTrue(cur.closed);Fake.gate.set();t.join(3)
        s.assertEqual(len(Fake.made),1)
class K(unittest.TestCase):
    def test_kill_even_if_taskkill_fails(s):
        for error in [OSError(),subprocess.TimeoutExpired('taskkill',10)]:
            p=brain.Proc.__new__(brain.Proc);p.p=mock.Mock();p.p.poll.return_value=None
            with mock.patch.object(brain,'os',SimpleNamespace(name='nt')),mock.patch.object(brain.subprocess,'run',side_effect=error),mock.patch.object(brain.subprocess,'CREATE_NO_WINDOW',0,create=True): p.close()
            p.p.kill.assert_called_once();p.p.wait.assert_called_once()
    def test_second_ctrl_c_still_cleans_up(s):
        code='''import runpy,signal,sys
from http.server import ThreadingHTTPServer
sys.path.insert(0,sys.argv[1]);import brain
def close(self):
    signal.raise_signal(signal.SIGINT);print('收乾淨了',flush=True)
brain.Brain.warm=lambda self:None;brain.Brain.close=close
ThreadingHTTPServer.serve_forever=lambda self:signal.raise_signal(signal.SIGINT)
runpy.run_path(sys.argv[1]+'/server.py',run_name='__main__')
'''
        r=subprocess.run([sys.executable,'-c',code,str(Path(__file__).parents[1])],capture_output=True,text=True,encoding='utf-8',timeout=30,env={**os.environ,'PORT':'0','PYTHONIOENCODING':'utf-8'})
        s.assertIn('收乾淨了',r.stdout,r.stderr);s.assertEqual(r.returncode,0,r.stderr)
class S(unittest.TestCase):
    def test_think_answers(s):
        calls=[];answers=[None,{},{'say':'嗨'},None]
        fake=SimpleNamespace(think=lambda p,timeout=7:(calls.append(timeout),answers.pop(0))[1])
        h=ThreadingHTTPServer(('127.0.0.1',0),partial(server.H,directory='.'));threading.Thread(target=h.serve_forever,daemon=True).start();s.addCleanup(h.server_close);s.addCleanup(h.shutdown)
        def post(d):
            r=urllib.request.Request(f'http://127.0.0.1:{h.server_port}/think',json.dumps(d).encode(),{'X-Live':'1'})
            return json.load(urllib.request.urlopen(r,timeout=5))
        with mock.patch.object(server,'brain',fake):
            c={'comments':[{'name':'阿明','text':'嗨'}]}
            s.assertEqual([post(c),post(c),post(c),post({'kind':'chat'})],[{'busy':True},{'rejected':True},{'say':'嗨'},{'busy':True}])
        s.assertGreater(calls[0],calls[3])
class L(unittest.TestCase):
    def test_look_follows_host(s):
        for d in [{'kind':'chat'},{'comments':[{'name':'阿明','text':'你頭髮什麼顏色'}]}]:
            s.assertIn('粉紅色頭髮',server.prompt({**d,'look':'粉紅色頭髮'}));s.assertNotIn('橘',server.prompt({**d,'look':'粉紅色頭髮'}))
            for none in [{},{'look':''},{'look':None}]:
                p=server.prompt({**d,**none});s.assertIn('不要描述髮色',p);s.assertNotIn('橘',p)
    def test_persona_has_no_fixed_look(s):
        t=(Path(server.__file__).parent/'persona.md').read_text(encoding='utf-8')
        s.assertIn('【你的外表】',t)
        for w in ['橘','短髮','耳機']: s.assertNotIn(w,t)
    def test_asked_again_says_it_was_never_heard(s):
        c={'name':'甲','text':'嗨','nth':1};s.assertNotIn('沒講出來',server.prompt({'kind':'reply','comments':[c]}));s.assertIn('沒講出來',server.prompt({'kind':'reply','comments':[{**c,'again':True}]}))
    def test_list_looks_fit_prompt(s):
        for c in json.loads((Path(server.__file__).parent/'web/characters/list.json').read_text(encoding='utf-8')): s.assertIn(c['look'],server.prompt({'kind':'chat','look':c['look']}))
class P(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'),'沒有 node，略過網頁留言測試')
    def test_page(s): s.js('live-page.test.js')
    @unittest.skipUnless(shutil.which('node'),'沒有 node，略過角色切換測試')
    def test_characters(s): s.js('characters.test.js')
    @unittest.skipUnless(shutil.which('node'),'沒有 node，略過主持人就緒測試')
    def test_ready(s): s.js('host-ready.test.js')
    @unittest.skipUnless(shutil.which('node'),'沒有 node，略過回覆時機測試')
    def test_reply_timing(s): s.js('reply-timing.test.js')
    @unittest.skipUnless(shutil.which('node'),'沒有 node，略過每秒畫幾張測試')
    def test_frame_rate(s): s.js('frame-rate.test.js')
    def js(s,name):
        r=subprocess.run([shutil.which('node'),str(Path(__file__).with_name(name))],capture_output=True,text=True,encoding='utf-8',timeout=60)
        s.assertEqual(r.returncode,0,r.stdout+r.stderr)
if __name__=='__main__': unittest.main()
