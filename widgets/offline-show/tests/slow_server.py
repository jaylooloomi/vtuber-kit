"""測試用：照原樣跑 server.py，只把紀錄檔的每次開檔、寫入換成慢的（真的檔案）。
python slow_server.py <每次寫入慢幾秒> <server.py 的參數…>"""
import pathlib
import runpy
import sys
import time

HERE = pathlib.Path(__file__).resolve().parents[1]
SEC, real = float(sys.argv[1]), pathlib.Path.open


class Slow:
    def __init__(self, f):
        self.f = f

    def write(self, b):
        time.sleep(SEC)
        return self.f.write(b)

    def __getattr__(self, k):
        return getattr(self.f, k)


pathlib.Path.open = lambda self, *a, **k: Slow(real(self, *a, **k)) if self.name == 'show.jsonl' else real(self, *a, **k)
sys.argv = [str(HERE / 'server.py')] + sys.argv[2:]
sys.path.insert(0, str(HERE))
runpy.run_path(sys.argv[0], run_name='__main__')
