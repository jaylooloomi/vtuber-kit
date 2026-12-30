"""主持人角色檔（ai-host/web/rig/host.psd）的眼睛與眉毛圖層名稱，要能被 rigger.js 認得。
rigger.js 的 baseName 只認 eyewhite、irides、eyelash、eyebrow；名稱帶 -l/-r 時認不得，閉眼就不會動。
這裡直接讀檔內的圖層名（每個名稱在檔內出現兩次：圖層名與 Unicode 名），再用 rigger.js 的 normName/baseName 判斷。"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
RIG = HERE.parent / 'ai-host' / 'web' / 'rig'
BASES = ['eyewhite', 'irides', 'eyelash', 'eyebrow']
NAMES = [f'{b}-{s}' for b in BASES for s in ('1', '2')]


def layer_names(data):
    """檔內出現過的 pascal 名稱（1 位元組長度 + 名稱）與 UTF-16 名稱，回傳去重後的集合。"""
    found = set()
    for n in NAMES:
        for form in (n.encode('ascii'), n.encode('utf-16-be')):
            if form in data:
                found.add(n)
    return found


class HostLayerNameTests(unittest.TestCase):
    def setUp(self):
        self.data = (RIG / 'host.psd').read_bytes()

    def test_all_eye_and_brow_layers_are_present_with_new_names(self):
        self.assertEqual(layer_names(self.data), set(NAMES))

    def test_no_old_left_right_names_for_these_parts(self):
        for b in BASES:
            for old in (f'{b}-l', f'{b}-r'):
                self.assertNotIn(old.encode('utf-16-be'), self.data, old)
                self.assertNotIn(old.encode('ascii'), self.data, old)

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_rigger_recognises_every_name(self):
        script = (
            "const r=require(process.argv[1]);"
            "const names=JSON.parse(process.argv[2]);"
            "const out={};"
            "for(const n of names){out[n]=r.baseName(r.normName(n));}"
            "process.stdout.write(JSON.stringify(out));"
        )
        p = subprocess.run(['node', '-e', script, str(RIG / 'lib' / 'rigger.js'), json.dumps(NAMES)],
                           capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        got = json.loads(p.stdout)
        for n in NAMES:
            self.assertEqual(got[n], re.sub(r'-\d$', '', n), n)

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_old_names_are_not_recognised(self):
        script = ("const r=require(process.argv[1]);"
                  "process.stdout.write(JSON.stringify(['eyewhite-l','irides-r','eyelash-l','eyebrow-r'].map(n=>r.baseName(r.normName(n)))));")
        p = subprocess.run(['node', '-e', script, str(RIG / 'lib' / 'rigger.js')],
                           capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(json.loads(p.stdout), ['eyewhite-l', 'irides-r', 'eyelash-l', 'eyebrow-r'])


if __name__ == '__main__':
    unittest.main()
