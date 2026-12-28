"""tools/rehearse.py 的結果狀態與退出碼：失敗一律非 0；刻意測失敗（--expect-failure）才用另一個碼。
另外檢查 wall_stop 的位置：錄影時一定寫入，與效能追蹤（trace）無關。只用合成資料，不啟動瀏覽器。"""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import rehearse as RH  # noqa: E402

OK_FLOW = []
FLOW_MISSING = ['節目收尾（ending）']


class RunStatusTests(unittest.TestCase):
    def test_clean_capture_is_ok(self):
        self.assertEqual(RH.run_status({'mp4': 'x.mp4'}, OK_FLOW, no_capture=False), 'ok')

    def test_no_capture_without_mp4_is_ok_when_flow_passes(self):
        self.assertEqual(RH.run_status({}, OK_FLOW, no_capture=True), 'ok')

    def test_missing_flow_item_is_failed(self):
        self.assertEqual(RH.run_status({'mp4': 'x.mp4'}, FLOW_MISSING, no_capture=False), 'failed')

    def test_run_error_is_failed_even_with_flow_ok(self):
        self.assertEqual(RH.run_status({'run_error': 'stop: boom', 'mp4': 'x'}, OK_FLOW, no_capture=False), 'failed')
        self.assertEqual(RH.run_status({'run_error': 'page crashed'}, OK_FLOW, no_capture=True), 'failed')

    def test_capture_without_mp4_is_failed(self):
        self.assertEqual(RH.run_status({'mp4': None}, OK_FLOW, no_capture=False), 'failed')
        self.assertEqual(RH.run_status({}, OK_FLOW, no_capture=False), 'failed')


class ExitCodeTests(unittest.TestCase):
    def test_default_ok_is_zero(self):
        self.assertEqual(RH.exit_code('ok'), 0)

    def test_default_failed_is_one_never_zero(self):
        self.assertEqual(RH.exit_code('failed'), 1)

    def test_expected_failure_is_two(self):
        self.assertEqual(RH.exit_code('failed', expect_failure=True), 2)

    def test_expected_failure_that_passes_is_one(self):
        self.assertEqual(RH.exit_code('ok', expect_failure=True), 1)


class WallStopPlacementTests(unittest.TestCase):
    """wall_stop 必須在 `if not a.no_capture:` 裡、且不在 `if trace_out:` 裡。"""

    def _run_fn(self):
        tree = ast.parse((ROOT / 'tools' / 'rehearse.py').read_text(encoding='utf-8'))
        return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'run')

    def _is_test(self, node, name):
        return isinstance(node, ast.If) and ast.unparse(node.test) == name

    def test_wall_stop_recorded_under_capture_branch_not_trace(self):
        fn = self._run_fn()
        hits = []
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and t.slice.value == 'wall_stop'
                    for t in node.targets):
                hits.append(node)
        self.assertEqual(len(hits), 1)
        # 找出包住這行的 if 鏈
        parents = {}
        for p in ast.walk(fn):
            for c in ast.iter_child_nodes(p):
                parents[c] = p
        chain, cur = [], hits[0]
        while cur in parents:
            cur = parents[cur]
            if isinstance(cur, ast.If):
                chain.append(ast.unparse(cur.test))
        self.assertIn('not a.no_capture', chain)
        self.assertNotIn('trace_out', chain)


if __name__ == '__main__':
    unittest.main()
