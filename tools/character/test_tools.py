"""角色製作工具的錯誤訊息和打包核對。要先有 Node.js，並裝好 tools/character/requirements.txt。
用法：python tools/character/test_tools.py"""
import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from need import need

HERE = Path(__file__).parent
PSD = HERE / "../../widgets/ai-host/web/characters/10/character.psd"
MAKE = """const {pixels,write}=require('./psd.cjs');
const layer=name=>({name,left:0,top:0,right:8,bottom:8,imageData:pixels(8,8,new Uint8ClampedArray(256).fill(200))});
write(process.argv[2],{width:1024,height:1024,children:['face','mouth','eyelash-l','eyelash-r'].map(layer)});"""


def node(*a, code=None):
    """code 從標準輸入送：Windows 上 node -e 遇到換行會被截斷。"""
    r = subprocess.run([shutil.which("node"), *(["-"] if code else []), *map(str, a)], input=code, capture_output=True, text=True, encoding="utf-8", cwd=HERE, timeout=60)
    return r.returncode, r.stdout + r.stderr


@unittest.skipUnless(shutil.which("node"), "沒有 node")
class Pack(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.w = Path(d.name)
        self.assertEqual(node(self.w / "host.psd", code=MAKE)[0], 0)
        self.rgba("face", 1024, 1024)
        self.rgba("mouth_open", 20, 10)
        self.cfg = {"mouth_open": [100, 100, 120, 110], "layers": "order.json"}
        self.order = ["face", "mouth_open"]

    def rgba(self, name, w, h):
        (self.w / f"{name}.rgba").write_bytes(b"\x50\x60\x70\xff" * (w * h))

    def pack(self, *want, ok=False):
        (self.w / "c.json").write_text(self.cfg if isinstance(self.cfg, str) else json.dumps(self.cfg), encoding="utf-8")
        if self.order is not None:
            (self.w / "order.json").write_text(self.order if isinstance(self.order, str) else json.dumps(self.order), encoding="utf-8")
        code, out = node("pack.cjs", self.w / "c.json", self.w, self.w / "out.psd")
        self.assertEqual(code, 0 if ok else 1, out)
        for x in want:
            self.assertIn(x, out)
        self.assertNotIn("    at ", out)   # 不要印程式堆疊
        self.assertEqual((self.w / "out.psd").exists(), ok)

    def test_ok(self):
        self.pack("2 層：face、mouth_open", ok=True)

    def test_ok_without_order(self):
        self.cfg["layers"] = self.order = None
        self.rgba("mouth_close", 1024, 1024)
        self.pack("5 層：face、mouth_close、mouth_open、eyelash-2、eyelash-1", ok=True)

    def test_wrong_size(self):
        self.rgba("mouth_open", 20, 11)
        self.pack("圖層 mouth_open 的大小不符", "20×10")
        self.rgba("mouth_open", 20, 10)
        self.rgba("face", 1024, 1023)
        self.pack("圖層 face 的大小不符")

    def test_bad_box(self):
        self.cfg["mouth_open"] = [100, 100, 90, 110]
        self.pack("圖層 mouth_open 的範圍不對")

    def test_layers_missing(self):
        del self.cfg["layers"]
        self.pack("漏了 layers")
        self.cfg["layers"] = None
        self.pack("工作資料夾有 order.json")

    def test_bad_order(self):
        for bad, msg in [("[壞", "不是正確的 JSON"), ({"a": 1}, "要是圖層名稱的清單"), ([], "要是圖層名稱的清單"),
                         (["face", "face"], "重複的圖層：face"), (["face", "nose"], "圖層 nose 的檔案不存在")]:
            with self.subTest(msg):
                self.order = bad
                self.pack(msg)

    def test_files_missing(self):
        self.order = None
        self.pack("找不到順序檔")
        self.cfg = "{"
        self.pack("設定檔", "不是正確的 JSON")
        (self.w / "host.psd").unlink()
        self.cfg, self.order = {"layers": "order.json"}, ["face"]
        self.pack("工作資料夾少了 host.psd")
        self.assertIn("用法", node("pack.cjs")[1])


class Other(unittest.TestCase):
    def test_need_work_folder(self):
        for script, args in [("pinkhood.py", []), ("fix.py", []), ("pinkhood.py", ["no-such-folder"]), ("fix.py", ["neko.json", "no-such-folder"])]:
            with self.subTest(script=script, args=args):
                r = subprocess.run([sys.executable, "-X", "utf8", script, *args], capture_output=True, text=True, encoding="utf-8", cwd=HERE, timeout=60)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("工作資料夾", r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    @unittest.skipUnless(shutil.which("node"), "沒有 node")
    def test_shrink_finds_a_changed_pixel(self):
        code, out = node(PSD, code="""const {rigOf,diff}=require('./psd.cjs'),f=process.argv[2],a=rigOf(f),b=rigOf(f);
console.log('同一份',diff(a,b));const d=b.rig.layers[5].img.data;let i=0;while(d[i+3]<200)i+=4;d[i]^=1;console.log('改一個像素',diff(a,b));""")
        self.assertEqual((code, out.split()), (0, ["同一份", "null", "改一個像素", "/rig/layers/5/img/data"]))


if __name__ == "__main__":
    need("numpy", "PIL", "psd_tools", "cv2")
    unittest.main()
