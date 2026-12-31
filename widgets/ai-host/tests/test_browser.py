"""真瀏覽器測試（約一到兩分鐘）：python tests/test_browser.py。要 Node.js、Chrome，和 playwright-core 或 Python 的 playwright；缺了就略過。"""
import importlib.util,os,shutil,subprocess,unittest
from pathlib import Path
def playwright():
    if os.environ.get('PLAYWRIGHT'): return os.environ['PLAYWRIGHT']
    s=importlib.util.find_spec('playwright');p=s and s.origin and Path(s.origin).parent/'driver'/'package'
    return str(p) if p and p.exists() else 'playwright-core'
NODE=shutil.which('node');PW=playwright()
OK=bool(NODE) and subprocess.run([NODE,'-e','require(process.argv[1])',PW],capture_output=True,cwd=Path(__file__).parent).returncode==0
@unittest.skipUnless(OK,'沒有 node 或 playwright，略過真瀏覽器測試')
class T(unittest.TestCase):
    def test_browser(s):
        r=subprocess.run([NODE,str(Path(__file__).with_name('browser.test.cjs'))],capture_output=True,text=True,encoding='utf-8',timeout=420,env={**os.environ,'PLAYWRIGHT':PW})
        print(r.stdout);s.assertEqual(r.returncode,0,r.stdout+r.stderr)
if __name__=='__main__': unittest.main()
