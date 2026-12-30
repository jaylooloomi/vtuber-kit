"""留言進場：清理、擋洗版、記得誰來過。任何平台的留言都從 add() 進來。"""
import re,threading,time
from collections import deque
BLOCK=re.compile(r'https?:|www\.|\.(com|net|tw|cc)\b|line\s*id|加賴|約砲|裸照|幹你|操你|支那|nigg',re.I)
CTRL=re.compile(r'[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069<>{}`]')
class Chat:
    def __init__(self,first=0):   # first：編號從哪裡開始。伺服器用開機當下的毫秒數，重開後的編號一定比之前的大
        self.lock=threading.Lock();self.items=deque(maxlen=60);self.seen={};self.last={};self.id=first
    def add(self,name,text,now=None,key=None,paid='',mid=''):   # mid：平台的留言編號，重開後重讀時頁面靠它認出已經看過的
        now=now or time.time()
        name=CTRL.sub('',str(name)).strip()[:16] or '路人';key=key or name;paid=CTRL.sub('',str(paid))[:30];text=re.sub(r'(.)\1{5,}',r'\1\1\1',CTRL.sub(' ',str(text)).strip())[:100]
        if not text: return 'empty'
        if BLOCK.search(name): name='這位觀眾'
        if BLOCK.search(text):
            if not paid: return 'blocked'
            text='（內容不適合唸）'
        with self.lock:
            t,old=self.last.get(key,(-99,''))
            if not paid and (now-t<2 or (old==text and now-t<60)): return 'spam'
            if len(self.last)>5000: self.last.clear()
            if len(self.seen)>20000: self.seen.clear()
            self.last[key]=(now,text);n=self.seen[key]=self.seen.get(key,0)+1;self.id+=1
            self.items.append({'id':self.id,'name':name,'text':text,'nth':n,'paid':paid,'at':now,'mid':mid})
        return 'ok'
    def since(self,i):
        with self.lock: return [c for c in self.items if c['id']>i]
