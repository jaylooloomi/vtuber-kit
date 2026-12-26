import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]))
from brain import parse
from chat import Chat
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
if __name__=='__main__': unittest.main()
