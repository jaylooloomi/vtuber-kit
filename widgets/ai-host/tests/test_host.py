import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]))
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
if __name__=='__main__': unittest.main()
