"""tools/rehearse.py 的防線：開錄前環境不合格要走真的 __main__ 路徑（結束碼 3、寫出 result.json）；
成品影格不是 1280×720 就失敗；語音全部失敗不算成功；同名重跑先改名保留舊資料夾；錄影的 playwright 鎖在 1.58.0。
開錄前那一段用假的 playwright（不開瀏覽器），伺服器是真的。"""
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import rehearse as RH  # noqa: E402

OK_FLOW = []


class FakePage:
    """開錄前會用到的最少介面：環境檢查時 window.__raf 只有 5 Hz（低於 55）。"""

    def __init__(self, raf):
        self.raf = raf
        self.context = None

    def goto(self, *a, **k):
        return None

    def evaluate(self, expr, arg=None):
        if 'window.__raf' in expr:
            return list(self.raf)
        if "getElementById('game')" in expr or "getElementById('start')" in expr:
            return True
        return None

    def wait_for_timeout(self, ms):
        return None

    def expose_binding(self, *a, **k):
        return None

    def on(self, *a, **k):
        return None

    def click(self, *a, **k):
        raise AssertionError('環境不合格時不應該按開始')

    def screenshot(self, *a, **k):
        return None


class FakeContext:
    def __init__(self, page):
        self._page = page

    def add_init_script(self, *a, **k):
        return None

    def route(self, *a, **k):
        return None

    def new_page(self):
        return self._page


class FakeBrowser:
    def __init__(self, page):
        self._page = page

    def new_context(self, **k):
        return FakeContext(self._page)

    def on(self, *a, **k):
        return None

    def close(self):
        return None


class FakeChromium:
    def __init__(self, page):
        self._page = page

    def launch(self, **k):
        return FakeBrowser(self._page)


class FakePlaywright:
    def __init__(self, page):
        self.chromium = FakeChromium(page)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_playwright_module(raf):
    page = FakePage(raf)
    mod = types.ModuleType('playwright.sync_api')
    mod.sync_playwright = lambda: FakePlaywright(page)
    pkg = types.ModuleType('playwright')
    pkg.sync_api = mod
    return {'playwright': pkg, 'playwright.sync_api': mod}


class EnvPrecheckExitTests(unittest.TestCase):
    """真的走 __main__：開錄前環境不合格 → 結束碼 3、寫出 result.json（即使還沒有 show.jsonl）。"""

    def test_env_precheck_failure_exits_3_and_writes_result(self):
        run_name = f'_unittest_env_{os.getpid()}'
        out = RH.RUNS / run_name
        voice = Path(tempfile.mkdtemp())
        (voice / 'manifest.json').write_text('{}', encoding='utf-8')
        raf = [float(t) for t in range(0, 10001, 200)]          # 每 200 毫秒一格：5 Hz
        mods = fake_playwright_module(raf)
        old_env = os.environ.get('OFFLINE_SHOW_VOICE_DIR')
        old_argv = sys.argv
        os.environ['OFFLINE_SHOW_VOICE_DIR'] = str(voice)
        sys.argv = ['rehearse.py', '--run', run_name, '--script', str(ROOT / 'examples' / 'synthetic-script.json')]
        saved = {k: sys.modules.get(k) for k in mods}
        sys.modules.update(mods)
        try:
            with self.assertRaises(SystemExit) as cm:
                runpy.run_path(str(ROOT / 'tools' / 'rehearse.py'), run_name='__main__')
            self.assertEqual(cm.exception.code, 3)
            res = json.loads((out / 'result.json').read_text(encoding='utf-8'))
            self.assertEqual(res['run_status'], 'env_failed')
            self.assertIs(res['env_precheck_ok'], False)
            self.assertNotIn('mp4', res)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
            sys.argv = old_argv
            if old_env is None:
                os.environ.pop('OFFLINE_SHOW_VOICE_DIR', None)
            else:
                os.environ['OFFLINE_SHOW_VOICE_DIR'] = old_env
            shutil.rmtree(out, ignore_errors=True)
            shutil.rmtree(voice, ignore_errors=True)


class FrameSizeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), '需要 ffmpeg／ffprobe')
    def test_webm_must_be_1280x720(self):
        d = Path(tempfile.mkdtemp())
        try:
            bad = d / 'bad.webm'
            good = d / 'good.webm'
            for path, h in ((bad, 712), (good, 720)):
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c=red:s=1280x{h}:d=0.5',
                                '-c:v', 'libvpx', '-b:v', '200k', str(path)], check=True, timeout=120)
            RH.check_frame_size(good)                      # 通過
            with self.assertRaises(RH.CaptureError):
                RH.check_frame_size(bad)                  # 1280×712：底部被切，不可信
        finally:
            shutil.rmtree(d, ignore_errors=True)


class RunStatusVoiceTests(unittest.TestCase):
    def test_all_voice_lines_failed_is_not_ok(self):
        res = {'mp4': 'x.mp4', 'voice_lines_failed': [{'name': 'a.mp3', 'phase': 'error'}], 'voice_lines_played': 0}
        self.assertEqual(RH.run_status(res, OK_FLOW, no_capture=False), 'failed')

    def test_some_voice_lines_played_is_still_ok(self):
        res = {'mp4': 'x.mp4', 'voice_lines_failed': [{'name': 'a.mp3', 'phase': 'error'}], 'voice_lines_played': 3}
        self.assertEqual(RH.run_status(res, OK_FLOW, no_capture=False), 'ok')


class RerunArchiveTests(unittest.TestCase):
    def test_existing_folder_is_renamed_not_deleted(self):
        d = Path(tempfile.mkdtemp())
        try:
            out = d / 'a'
            out.mkdir()
            (out / 'result.json').write_text('{"run_status":"ok"}', encoding='utf-8')
            old = RH.archive_previous_run(out)
            self.assertIsNotNone(old)
            self.assertFalse(out.exists(), '同名資料夾要先移走，新的一輪才不會混到舊檔')
            self.assertTrue((old / 'result.json').exists(), '舊結果保留在改名後的資料夾')
            self.assertIsNone(RH.archive_previous_run(out), '不存在就什麼都不做')
        finally:
            shutil.rmtree(d, ignore_errors=True)


class PlaywrightPinTests(unittest.TestCase):
    def test_rehearsal_requirements_pin_playwright_1_58(self):
        req = (ROOT / 'requirements-rehearsal.txt').read_text(encoding='utf-8')
        self.assertIn('playwright==1.58.0', req)

    def test_readme_points_to_the_pin(self):
        txt = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn('requirements-rehearsal.txt', txt)


if __name__ == '__main__':
    unittest.main()
