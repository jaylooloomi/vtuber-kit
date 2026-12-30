"""假的紀錄檔：開檔、寫入、flush 可以指定變慢或失敗。介面和 pathlib.Path 的 open 相同，內容留在記憶體。
新舊兩種寫法都能用：每筆重新開檔（文字模式），或保持開著（不緩衝的位元組模式）。"""
import threading
import time


class SlowLog:
    """slow：{'open'|'write'|'flush': 秒}，每種只慢一次，要先 arm()。fail：這些動作一直失敗，直到 fail 清空。
    chunk：每次 write 最多收幾個位元組（模擬只寫進一部分）。"""

    def __init__(self, slow=None, sleep=time.sleep):
        self.slow, self.sleep, self.armed = dict(slow or {}), sleep, False
        self.fail, self.chunk = set(), None
        self.break_every = self.writes = 0   # 每寫幾次就失敗一次（和 chunk 併用：一行寫到一半才失敗）
        self.data = b''
        self.opens = self.closed = 0
        self.hits = []                    # (動作, 哪一條執行緒)

    def arm(self):
        self.armed = True

    def _do(self, what):
        if self.armed and what in self.slow:
            sec = self.slow.pop(what)
            self.hits.append((what, threading.current_thread().name))
            self.sleep(sec)
        if what in self.fail:
            raise OSError(f'模擬 {what} 失敗')

    def open(self, mode='r', *a, **k):
        self._do('open')
        self.opens += 1
        return _File(self, 'b' in mode)

    def lines(self):
        return self.data.replace(b'\r\n', b'\n').decode('utf-8').splitlines()


class _File:
    def __init__(self, log, binary):
        self.log, self.binary = log, binary

    def write(self, b):
        self.log._do('write')
        self.log.writes += 1
        if self.log.break_every and self.log.writes % self.log.break_every == 0:
            raise OSError('模擬寫到一半失敗')
        raw = bytes(b) if self.binary else b.encode('utf-8')
        if self.binary and self.log.chunk:
            raw = raw[:self.log.chunk]
        self.log.data += raw
        return len(raw) if self.binary else len(b)

    def seek(self, k, whence=0):          # 只給「檔案末尾是不是寫到一半的行」用：讀的位置，寫一律接在最後
        self.at = k + (len(self.log.data) if whence == 2 else 0)
        return self.at

    def read(self, n):
        return self.log.data[self.at:self.at + n]

    def flush(self):
        self.log._do('flush')

    def close(self):
        self.log.closed += 1

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.flush(); self.close()
