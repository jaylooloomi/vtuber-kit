"""留言進場：清理、擋洗版、記得誰來過。任何平台的留言都從 add() 進來。"""
import re,threading,time
from collections import deque
BLOCK=re.compile(r'https?:|www\.|\.(com|net|tw|cc)\b|line\s*id|加賴|約砲|裸照|幹你|操你|支那|nigg',re.I)
CTRL=re.compile(r'[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069<>{}`]')
class Chat:
    def __init__(self):
        self.lock=threading.Lock();self.items=deque(maxlen=60);self.seen={};self.last={};self.id=0
    def add(self,name,text,now=None):
        now=now or time.time()
        name=CTRL.sub('',str(name)).strip()[:16] or '路人';text=re.sub(r'(.)\1{5,}',r'\1\1\1',CTRL.sub(' ',str(text)).strip())[:100]
        if not text: return 'empty'
        if BLOCK.search(text) or BLOCK.search(name): return 'blocked'
        with self.lock:
            t,old=self.last.get(name,(-99,''))
            if now-t<2 or (old==text and now-t<60): return 'spam'
            if len(self.last)>5000: self.last.clear()
            if len(self.seen)>20000: self.seen.clear()
            self.last[name]=(now,text);n=self.seen[name]=self.seen.get(name,0)+1;self.id+=1
            self.items.append({'id':self.id,'name':name,'text':text,'nth':n,'at':now})
        return 'ok'
    def since(self,i):
        with self.lock: return [c for c in self.items if c['id']>i]
