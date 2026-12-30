"""show.jsonl 的背景寫檔。節目只把整行放進佇列就回去做事，開檔、寫入、關檔都在這裡的執行緒，磁碟再慢也不會讓節目停住。

- 檔案保持開著，用不緩衝的方式寫：每批寫完，別的程式馬上讀得到。
- 開檔或寫入失敗：關掉檔案，隔 RETRY_S 秒重試。已經寫進去的位元組不會再寫一次，所以重試不會產生壞行或重複的行。
- 上次結束時留下寫到一半的行：第一次開檔先補一個換行，壞的只有那一行，不會連新的第一筆一起壞掉。
- 佇列有上限：滿了就丟掉新的並計數；有空位後，由呼叫端補一筆寫明丟了幾筆（take_dropped）。
- close 會寫完再關，等待有上限；之後又有新紀錄時會自己重新開檔接著寫。
"""
import os
import threading
import time
from collections import deque
from itertools import islice

QUEUE_MAX = 10000     # 最多積幾筆還沒寫完的紀錄
BATCH_MAX = 500       # 一次最多寫幾筆
RETRY_S = 1.0         # 失敗後隔多久再試
BEHIND_S = 2.0        # 最舊的一筆超過這麼久還沒寫完，狀態就算不正常


class LogWriter:
    def __init__(self, path, on_room=None, limit=QUEUE_MAX, retry_s=RETRY_S):
        self.path = path                  # 只用到 path.open(...)
        self.on_room = on_room            # 丟過紀錄、現在寫完了：請呼叫端補那一筆（在寫檔執行緒呼叫，不持有任何鎖）
        self.limit, self.retry_s = limit, retry_s
        self._cv = threading.Condition(threading.Lock())   # 只保護下面這些欄位；檔案動作一律在鎖外
        self._q = deque()                 # (放入的時刻, 整行)；寫完才移除
        self._dropped = 0                 # 丟了、還沒寫明的筆數
        self._dropped_total = 0
        self._error = None                # 目前正在失敗的原因；恢復就清掉
        self._closing = self._abandon = False
        self._thread = None
        self._tail_ok = False             # 第一次開檔時看過檔案末尾了（只有寫檔執行緒會動）
        self._rest, self._n = b'', 0      # 正在寫的這一批：還沒寫進去的位元組、共幾筆（只有寫檔執行緒會動）

    # ---- 節目這一邊：都不碰檔案 ----
    def put(self, line):
        data = (line + os.linesep).encode('utf-8')
        with self._cv:
            if len(self._q) >= self.limit:
                self._dropped += 1
                self._dropped_total += 1
                return False
            self._q.append((time.monotonic(), data))
            if self._thread is None:
                self._abandon = False
                self._thread = threading.Thread(target=self._run, name='show-log', daemon=True)
                self._thread.start()
            self._cv.notify_all()
            return True

    def take_dropped(self):
        """佇列有空位時，取走還沒寫明的丟棄筆數；沒有丟過、或還是滿的，回傳 0。"""
        with self._cv:
            if not self._dropped or len(self._q) >= self.limit:
                return 0
            n, self._dropped = self._dropped, 0
            return n

    def status(self):
        with self._cv:
            behind = time.monotonic() - self._q[0][0] if self._q else 0.0
            return {'ok': self._error is None and behind < BEHIND_S and not self._dropped, 'error': self._error,
                    'queued': len(self._q), 'behind_s': round(behind, 1), 'dropped': self._dropped_total}

    def missing(self):
        """檔案裡現在少了幾筆：還沒寫的，加上佇列滿時丟掉的。"""
        with self._cv:
            return len(self._q) + self._dropped_total

    def close(self, timeout=5.0):
        """寫完再關，最多等 timeout 秒。回傳檔案裡少了幾筆：還沒寫的，加上佇列滿時丟掉的（0＝一筆不少）。"""
        with self._cv:
            t = self._thread
            if t is None:
                return len(self._q) + self._dropped_total
            self._closing = True
            self._cv.notify_all()
        t.join(timeout)
        with self._cv:
            self._closing = False
            if self._thread is t and t.is_alive():
                self._abandon = True      # 磁碟一直不回應：不再等；那條執行緒之後自己結束
                self._cv.notify_all()
            return len(self._q) + self._dropped_total

    # ---- 寫檔執行緒 ----
    def _run(self):
        f = None
        while True:
            with self._cv:
                while not self._q and not self._closing and not self._abandon:
                    self._cv.wait()
                if self._abandon or not self._q:
                    self._thread = None
                    break
                if not self._n:
                    batch = [d for _, d in islice(self._q, BATCH_MAX)]
                    self._rest, self._n = b''.join(batch), len(batch)
            try:
                if f is None:
                    f = self.path.open('ab+', buffering=0)
                    if not self._tail_ok:
                        if f.seek(0, 2) and (f.seek(-1, 2), f.read(1))[1] != b'\n':
                            self._rest = os.linesep.encode() + self._rest
                        self._tail_ok = True
                while self._rest:
                    k = f.write(self._rest)
                    if not k:
                        raise OSError('沒有寫入任何內容')
                    self._rest = self._rest[k:]
                f.flush()
            except Exception as e:  # noqa: BLE001  寫檔的任何問題都不可以影響節目：記下來，之後重試
                self._close_file(f)
                f = None
                with self._cv:
                    self._error = type(e).__name__
                    self._cv.wait_for(lambda: self._abandon, self.retry_s)
                continue
            with self._cv:
                for _ in range(self._n):
                    self._q.popleft()
                self._n, self._error = 0, None
                tell = self._dropped > 0
            if tell and self.on_room:
                self.on_room()
        self._close_file(f)

    @staticmethod
    def _close_file(f):
        try:
            if f is not None:
                f.close()
        except Exception:  # noqa: BLE001  已經要關了
            pass
