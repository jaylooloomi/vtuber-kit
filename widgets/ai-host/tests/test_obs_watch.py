"""看 OBS 有沒有停住：假時鐘、假數字，不開 OBS：python tests/test_obs_watch.py"""
import json,re,subprocess,sys,unittest
from unittest import mock
from test_unattended import AI,Tmp
import obs_watch,record,watch
class Fake:
    """假的 OBS：每秒寫一次數字。frozen 是整個停住，stuck 是輸出停住"""
    def __init__(s): s.on=s.script=s.frozen=s.stuck=s.rec=s.paused=s.live=False;s.n=s.frames=s.size=0;s.file=None
    def start(s): s.on=s.script=True;s.n=0
    def quit(s): s.on=s.script=False;s.file={'closed':True}
    def crash(s): s.on=s.script=s.frozen=False
    def tick(s):
        if not s.script or s.frozen: return
        s.n+=1;s.frames+=30
        if (s.rec and not s.paused or s.live) and not s.stuck: s.size+=40000
        s.file={'n':s.n,'frames':s.frames,'rec':s.rec,'paused':s.paused,'rec_bytes':s.size if s.rec else 0,'live':s.live,'live_bytes':s.size if s.live else 0}
class T(Tmp):
    def setUp(s):
        super().setUp()
        for p in(mock.patch.object(record,'DIR',s.dir),mock.patch.object(obs_watch,'LOG',s.log)): p.start();s.addCleanup(p.stop)
        s.f=Fake();s.make()
    def make(s): s.o=obs_watch.Obs(lambda:s.f.file,lambda:s.f.on,s.clock,s.clock);s.o.save=lambda:None   # 每一步都真的寫檔太慢，要看的時候才寫
    def run_for(s,sec,until=None):
        """一秒一秒走；給 until 就走到那個狀態，回傳花了幾秒"""
        for i in range(sec):
            s.clock.t+=1;s.f.tick();s.o.look()
            if until and s.o.state==until: return i+1
        if until: s.fail(f'{sec} 秒內沒有變成 {until}，停在 {s.o.state}')
    def log_has(s,w): return sum(w in l for l in s.lines())
    def up(s,**k): s.f.start();s.run_for(3);[setattr(s.f,a,b) for a,b in k.items()];s.run_for(5);s.assertEqual(s.o.state,'正常')
    def saved(s,o=None): o and obs_watch.Obs.save(o);return json.loads((s.dir/'obs-watch.json').read_text(encoding='utf-8'))
    def test_normal_recording_for_an_hour(s): s.up(rec=True);s.run_for(3600);s.assertEqual(s.o.state,'正常');s.assertEqual(len(s.lines()),1,'沒事不要一直寫');s.assertEqual(s.saved(s.o)['state'],'正常')
    def test_not_open(s): s.run_for(600);s.assertEqual(s.o.state,'沒開');s.assertEqual(len(s.lines()),1)
    def test_starting_is_not_a_stall(s):
        s.run_for(5);s.f.on=True;s.run_for(40);s.assertEqual(s.o.state,'準備中');s.f.start();s.run_for(3);s.assertEqual(s.o.state,'正常');s.assertEqual(s.log_has('停住')+s.log_has('讀不到'),0)
    def test_leftover_file_from_a_crash_is_not_a_stall(s):
        s.f.file={'n':900,'frames':27000,'rec':True,'rec_bytes':5};s.make();s.run_for(30);s.assertEqual(s.o.state,'沒開');s.f.on=True;s.run_for(30);s.assertEqual(s.o.state,'準備中');s.f.start();s.run_for(3);s.assertEqual(s.o.state,'正常')
    def test_picture_stall_found_in_time(s):
        for rec in(False,True):
            with s.subTest(rec=rec):
                s.f=Fake();s.make();s.up(rec=rec);t=s.clock.t;s.f.frozen=True;s.assertLessEqual(s.run_for(15,'畫面停住'),12);l=s.lines()[-1];s.assertRegex(l,r'\[OBS 畫面停住\] 從 \d\d:\d\d:\d\d 起，畫格停在第 240 格，OBS 的程式還在。已經 1\d 秒。不會自己重開')
                s.assertEqual(s.saved(s.o)['since'],record.time.strftime('%Y-%m-%d %H:%M:%S',record.time.localtime(t)));s.run_for(300);s.assertEqual(s.lines()[-1],l,'同一次只寫一行');s.f.frozen=False;s.run_for(2,'正常');s.assertRegex(s.lines()[-1],r'\[OBS 恢復\] 畫面停住了約 3\d\d 秒');s.run_for(30);s.assertEqual(s.o.state,'正常')
    def test_frames_stuck_but_script_alive(s):
        s.up();old=s.f.tick
        def tick(): f=s.f.frames;old();s.f.frames=f;s.f.file['frames']=f
        s.f.tick=tick;s.assertLessEqual(s.run_for(15,'畫面停住'),12)
    def test_output_stall(s):
        for k,name in(('rec','錄影'),('live','直播')):
            with s.subTest(k): s.f=Fake();s.make();s.up(**{k:True});s.f.stuck=True;s.assertLessEqual(s.run_for(15,'輸出停住'),12);s.assertRegex(s.lines()[-1],r'\[OBS 輸出停住\].*'+name+'.*畫面還在動');s.f.stuck=False;s.run_for(3,'正常');s.assertIn('輸出停住了約',s.lines()[-1])
    def outputs(s,rec,live=None,every=1):
        """同時錄影和直播的假 OBS：rec(i)、live(i) 說第 i 次更新時有沒有前進，live 不給就是沒在直播；every 秒才更新一次數字"""
        s.f=Fake();s.make();s.f.on=True;v={'i':0,'t':0,'n':0,'rec':0,'live':0}
        def tick():
            v['t']+=1
            if s.f.frozen or v['t']%every: return
            v['i']+=1;v['n']+=1;v['rec']+=s.rec(v['i']);v['live']+=bool(s.live and s.live(v['i']));s.f.file={'n':v['n'],'frames':v['n']*30,'rec':True,'paused':False,'rec_bytes':v['rec'],'live':bool(s.live),'live_bytes':v['live']}
        s.rec,s.live,s.f.tick=rec,live,tick;s.run_for(20);s.assertEqual(s.o.state,'正常')
    def test_output_stall_with_slow_numbers(s):
        """數字 2、3 秒才更新一次，中間的時間也要算；起算時間要對"""
        for every in(2,3):
            with s.subTest(every=every):
                s.outputs(lambda i:True,every=every);t=s.clock.t;s.rec=lambda i:False;s.assertLessEqual(s.run_for(30,'輸出停住'),10+every+1);s.assertLessEqual(abs(s.o.since-t),every)
    def test_output_stall_when_reads_are_missed(s):
        s.outputs(lambda i:True);t=s.clock.t;s.rec=lambda i:False;old=s.o.read;s.o.read=lambda:old() if int(s.clock.t)%3==0 else None;s.assertLessEqual(s.run_for(30,'輸出停住'),14);s.assertLessEqual(abs(s.o.since-t),3)
    def test_slow_numbers_and_sleep(s):
        s.outputs(lambda i:True,every=2);n=len(s.lines())
        for _ in range(3): s.rec=lambda i:False;s.run_for(4);s.clock.t+=8*3600;s.o.look();s.run_for(1);s.rec=lambda i:True;s.run_for(6)
        s.assertEqual(s.o.state,'正常');s.assertEqual(len(s.lines()),n,'睡著的時間不能算')
    def test_picture_back_before_output(s):
        """整個停住再回來，輸出晚兩秒才跟上：說恢復就好，不要馬上又說輸出停住"""
        s.outputs(lambda i:True);s.f.frozen=True;s.run_for(60);s.rec=lambda i:False;s.f.frozen=False;s.run_for(2);s.rec=lambda i:True;s.run_for(30);s.assertEqual(s.log_has('輸出停住'),0);s.assertEqual(s.log_has('恢復'),1)
    def test_recording_and_live_take_turns(s):
        """錄影停住又恢復，之後兩邊輪流前進：算恢復，而且不來回跳"""
        s.outputs(lambda i:True,lambda i:True);s.rec=lambda i:False;s.run_for(300);s.assertEqual((s.o.state,s.log_has('輸出停住'),s.log_has('恢復')),('輸出停住',1,0),'真的停住就一直是停住')
        s.rec,s.live=lambda i:i%2==0,lambda i:i%2==1;s.run_for(4,'正常');s.run_for(300);s.assertEqual((s.o.state,s.log_has('輸出停住 從')+s.log_has('[OBS 輸出停住]'),s.log_has('恢復')),('正常',1,1))
    def test_one_recovers_while_the_other_is_stuck(s):
        s.outputs(lambda i:True,lambda i:True);s.rec=lambda i:False;s.run_for(15,'輸出停住');s.assertNotIn('直播',s.o.why.split('的')[0]);s.live=lambda i:False;s.run_for(15);s.assertIn('錄影和直播',s.o.why);s.rec=lambda i:True;s.run_for(60);s.assertEqual(s.o.state,'輸出停住');s.assertTrue(s.o.why.startswith('直播'),s.o.why);s.assertEqual(s.log_has('恢復'),0)
        s.live=lambda i:True;s.run_for(3,'正常');s.run_for(60);s.assertEqual(s.log_has('恢復'),1)
    def test_recording_never_writes_anything(s): s.up();s.f.stuck=True;s.f.rec=True;s.assertLessEqual(s.run_for(15,'輸出停住'),12)
    def test_short_hiccups_scene_change(s):
        s.up(rec=True)
        for _ in range(50): s.f.frozen=True;s.run_for(8);s.f.frozen=False;s.run_for(2);s.f.stuck=True;s.run_for(8);s.f.stuck=False;s.run_for(2)
        s.assertEqual(s.o.state,'正常');s.assertEqual(len(s.lines()),1)
    def test_stop_pause_and_restart_recording(s):
        s.up(rec=True)
        for _ in range(3): s.f.paused=True;s.run_for(60);s.f.paused=False;s.run_for(5);s.f.rec=False;s.run_for(60);s.f.size=0;s.f.rec=True;s.run_for(20)
        s.assertEqual(s.o.state,'正常');s.assertEqual(len(s.lines()),1)
    def test_closed_normally_and_opened_again(s):
        s.up(rec=True);s.f.rec=False;s.f.quit();s.f.on=True;s.run_for(6);s.assertEqual(s.log_has('停住'),0,'收尾中');s.f.on=False;s.run_for(3,'關掉了');s.assertIn('正常關閉',s.lines()[-1]);s.assertNotIn('沒有正常',s.lines()[-1]);s.run_for(100);s.assertEqual(s.o.state,'關掉了');s.f.start();s.run_for(3,'正常');s.assertEqual(s.log_has('停住'),0)
    def test_crashed(s): s.up(rec=True);s.f.crash();s.assertLessEqual(s.run_for(5,'關掉了'),3);s.assertIn('沒有正常關閉',s.lines()[-1]);s.f.on=True;s.run_for(20);s.f.start();s.run_for(3);s.assertEqual(s.log_has('停住'),0,'當掉後重開，不能拿舊檔案當停住')
    def test_stalled_then_killed(s): s.up();s.f.frozen=True;s.run_for(15,'畫面停住');s.f.crash();s.run_for(3,'關掉了')
    def test_cannot_read(s):
        s.f.on=True;s.assertLessEqual(s.run_for(70,'讀不到數字'),65);s.assertIn('obs-watch.lua',s.lines()[-1]);s.run_for(600);s.assertEqual(s.log_has('讀不到'),1);s.f.start();s.run_for(3,'正常')
    def test_quit_but_hangs(s): s.up();s.f.quit();s.f.on=True;s.run_for(70,'讀不到數字')
    def test_sleep_is_not_a_stall(s):
        s.up(rec=True)
        for _ in range(3): s.clock.t+=8*3600;s.o.look();s.run_for(3)
        s.assertEqual(s.o.state,'正常');s.assertEqual(len(s.lines()),1)
    def test_read_half_written_or_missing(s):
        f=s.dir/'obs-status.json';s.assertIsNone(obs_watch.read())
        for bad in('','{"n":1,"fra','[]','3','{}'): f.write_text(bad);s.assertIsNone(obs_watch.read(),bad)
        f.write_text('{"n":1}');s.assertEqual(obs_watch.read(),{'n':1});f.write_text('{"closed":true}');s.assertTrue(obs_watch.read()['closed'])
        s.up();old=s.o.read;s.o.read=lambda:None;s.run_for(5);s.o.read=old;s.run_for(3);s.assertEqual(s.o.state,'正常')
    def test_cannot_ask_windows(s):
        with mock.patch.object(obs_watch.subprocess,'run',side_effect=subprocess.TimeoutExpired('x',5)): s.assertTrue(obs_watch.alive(),'問不到不能說關掉了')
    def test_only_with_flag_and_cleans_up(s):
        class W:
            def __init__(self,*a): pass
            def look(self): return 0
            def close(self,*a): pass
        for args,n in(([],0),(['--obs'],1)):
            with mock.patch.object(sys,'argv',['watch.py','--no-page',*args]),mock.patch.object(watch,'Watch',W),mock.patch.object(watch,'signal'),mock.patch.object(watch,'sweep'),mock.patch.object(watch.obs_watch,'start') as go,mock.patch.object(watch,'STEP',0):
                with s.assertRaises(SystemExit): watch.main()
            s.assertEqual((go.call_count,go.return_value.call_count),(n,n))
        (s.dir/'obs-status.json').write_text('{"n":1}')
        with mock.patch.object(obs_watch,'alive',lambda:False): end=obs_watch.start();record.time.sleep(3.5);s.assertEqual(s.saved()['state'],'沒開');end()
        s.assertFalse((s.dir/'obs-watch.json').exists(),'沒人在看了，不能留著舊的狀態')
    def test_never_starts_anything(s):
        """這一版只看：OBS 裡的腳本只能用這些功能，看守程式不能開 OBS"""
        used=set(re.findall(r'obs\.(\w+)',(AI/'obs-watch.lua').read_text(encoding='utf-8')))
        s.assertEqual(used,{'os_quick_write_utf8_file','os_mkdirs','obs_output_get_total_bytes','obs_output_release','obs_frontend_recording_active','obs_frontend_streaming_active','obs_frontend_recording_paused','obs_get_total_frames','obs_frontend_get_recording_output','obs_frontend_get_streaming_output','timer_add','timer_remove'})
        s.assertNotIn('Popen',(AI/'obs_watch.py').read_text(encoding='utf-8'))
if __name__=='__main__': unittest.main()
