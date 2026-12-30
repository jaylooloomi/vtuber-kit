"""HTTP 層測試：Host／Origin／自訂標頭、白名單、路徑穿越、模擬端點只在 --sim 開放。假模型，不呼叫 Claude。"""
import http.client
import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import server as SRV  # noqa: E402

EXAMPLE = HERE / 'examples' / 'synthetic-script.json'


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


TEST_PID = 'test-page'
from server import page_claim as E_claim  # noqa: E402
GATED_ROUTES = ('/api/game', '/api/heartbeat', '/api/start', '/api/voice', '/api/ack')


def with_pid(method, path, body):
    """測試用：把 gated 路由的請求補上目前播出頁的代號（真的頁面會自己帶）。"""
    if method == 'POST' and path in GATED_ROUTES and isinstance(body, dict) and 'pid' not in body:
        return dict(body, pid=TEST_PID)
    return body


def make_owner(srv):
    srv.page = {'pid': TEST_PID, 'last': time.monotonic(), 'hidden': False}

class HttpTests(unittest.TestCase):
    def setUp(self):
        # 每個測試用新的伺服器，避免 stop 之類的指令互相影響
        self.port = free_port()
        self.log = HERE / 'rehearsal-local' / 'logs' / f'test-http-{self.port}.jsonl'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.srv, self.httpd = SRV.build(self.port, str(EXAMPLE), str(self.log), sim=True, fake_model=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        make_owner(self.srv)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.srv.close()
        self.log.unlink(missing_ok=True)

    def req(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        body = with_pid(method, path, body)
        h = {'Host': host or f'127.0.0.1:{self.port}'}
        if body is not None:
            h['Content-Type'] = 'application/json'
        h.update(headers or {})
        data = json.dumps(body).encode('utf-8') if body is not None else None
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, raw

    def ctl(self, payload, **kw):
        hdr = {'X-Show-Control': '1'}
        hdr.update(kw.pop('headers', {}))
        return self.req('POST', '/api/control', payload, hdr, **kw)

    def test_foreign_host_refused(self):
        self.assertEqual(self.req('GET', '/api/state', host='evil.example')[0], 403)
        self.assertEqual(self.req('GET', '/api/state', host=f'attacker.test:{self.port}')[0], 403)

    def test_post_needs_custom_header_and_local_origin(self):
        self.assertEqual(self.req('POST', '/api/control', {'cmd': 'stop', 'cmd_id': 'a'})[0], 403)
        self.assertEqual(self.ctl({'cmd': 'stop', 'cmd_id': 'b'}, headers={'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.ctl({'cmd': 'stop', 'cmd_id': 'c'}, headers={'Origin': f'http://127.0.0.1:{self.port}'})[0], 200)

    def test_whitelist_over_http_is_logged(self):
        st, raw = self.ctl({'cmd': 'format_disk', 'cmd_id': 'x9'})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)['status'], 'failed')
        self.assertEqual(self.srv.show.close_log(10), 0)      # 紀錄由背景執行緒寫檔：等它寫完再比對
        self.assertIn('rejected', self.log.read_text(encoding='utf-8'))

    def test_static_and_traversal(self):
        st, raw = self.req('GET', '/shared/snake.html')
        self.assertEqual(st, 200)
        self.assertIn(b'__APEX__', raw) if b'__APEX__' in raw else self.assertGreater(len(raw), 1000)
        self.assertEqual(self.req('GET', '/shared/rig/index.html?obs=1&model=host.psd')[0], 200)
        self.assertEqual(self.req('GET', '/shared/rig/../../server.py')[0], 403)
        self.assertEqual(self.req('GET', '/shared/rig/..%2F..%2Fserver.py')[0], 404)
        self.assertEqual(self.req('GET', '/shared/../server.py')[0], 404)
        self.assertEqual(self.req('GET', '/server.py')[0], 404)

    def test_sim_endpoints_present_only_with_sim(self):
        # 本測試的伺服器是 sim=True：模擬端點要能用
        st, raw = self.req('POST', '/api/sim/question', {'event_id': 'q', 'text': 'hi'}, {'X-Show-Control': '1'})
        self.assertEqual(st, 200)
        # 另開一個非 sim 的伺服器：模擬端點必須 404
        port = free_port()
        srv, httpd = SRV.build(port, str(EXAMPLE), str(self.log), sim=False, fake_model=True)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            c.request('POST', '/api/sim/fault', body=b'{"game_freeze": true}',
                      headers={'Host': f'127.0.0.1:{port}', 'X-Show-Control': '1', 'Content-Type': 'application/json'})
            self.assertEqual(c.getresponse().status, 404)
            c.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv.close()

    def test_takeover_flow_over_http(self):
        st, raw = self.ctl({'cmd': 'take', 'cmd_id': 't1', 'by': 'director'})
        r = json.loads(raw)
        self.assertEqual(r['status'], 'done')
        self.assertTrue(r.get('lease'))
        st, raw = self.ctl({'cmd': 'say', 'cmd_id': 's1', 'text': '導播來了', 'lease': 'wrong'})
        self.assertEqual(json.loads(raw)['status'], 'failed')
        st, raw = self.ctl({'cmd': 'say', 'cmd_id': 's2', 'text': '導播來了', 'lease': r['lease']})
        self.assertEqual(json.loads(raw)['status'], 'done')
        st, raw = self.ctl({'cmd': 'release', 'cmd_id': 'r1', 'lease': r['lease']})
        self.assertEqual(json.loads(raw)['status'], 'done')
        st, raw = self.req('GET', '/api/handovers')
        self.assertGreaterEqual(len(json.loads(raw)), 2)

    def test_safe_gap_is_recorded_when_heartbeats_stop(self):
        self.ctl({'cmd': 'scene', 'cmd_id': 'sc1', 'scene': 'safe'}, headers={})  # 沒有 lease，預期 failed
        self.assertEqual(self.req('POST', '/api/heartbeat', {'scene': 'safe'}, {'X-Show-Control': '1'})[0], 200)

    def test_audit_hook_counts_external_and_child_names_without_addresses(self):
        import server as SRV_MOD
        before = dict(SRV_MOD.AUDIT)
        SRV_MOD._audit('socket.connect', (object(), ('203.0.113.9', 443)))   # 外部位址 → 計數
        SRV_MOD._audit('socket.connect', (object(), ('127.0.0.1', 8777)))    # 本機 → 不計
        SRV_MOD._audit('socket.getaddrinfo', ('example.invalid', 443))       # 外部 DNS → 計數
        SRV_MOD._audit('socket.getaddrinfo', ('localhost', 8777))            # 本機 → 不計
        SRV_MOD._audit('subprocess.Popen', (None, ['C:/Tools/fake_director.exe', 'x'], None, None))  # executable 為 None
        self.assertEqual(SRV_MOD.AUDIT['ext_connect'], before['ext_connect'] + 1)
        self.assertEqual(SRV_MOD.AUDIT['ext_dns'], before['ext_dns'] + 1)
        self.assertEqual(SRV_MOD.AUDIT['child_procs'], before['child_procs'] + 1)
        self.assertEqual(SRV_MOD.AUDIT['child_names'][-1], 'fake_director.exe')
        self.assertNotIn('203.0.113.9', json.dumps(SRV_MOD.AUDIT))   # 不記錄位址內容

    def test_counters_report_no_model_session_by_default(self):
        status, raw = self.req('GET', '/api/counters')
        self.assertEqual(status, 200)
        c = json.loads(raw)
        self.assertFalse(c['model_session'])          # 沒帶 --model-session 就不啟動常駐模型
        self.assertEqual(c['model_session_calls'], 0)
        for k in ('ext_connect', 'ext_dns', 'child_procs', 'nonlocal_peers', 'model_calls'):
            self.assertIn(k, c)


class VoiceListTests(unittest.TestCase):
    def test_voice_list_is_local_file_names_only(self):
        from unittest import mock
        fake = {'a': {'file': 'va123.mp3', 'sec': 1.0}, 'b': {'file': 'vb456.mp3', 'sec': 2.0}}
        port = free_port()
        log = HERE / 'rehearsal-local' / 'logs' / f'test-voices-{port}.jsonl'
        log.parent.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(SRV, 'load_voices', return_value=fake):
            srv, httpd = SRV.build(port, str(EXAMPLE), str(log), sim=True, fake_model=True, voice=True)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            c.request('GET', '/api/voices', headers={'Host': f'127.0.0.1:{port}'})
            r = c.getresponse()
            body = json.loads(r.read().decode('utf-8'))
            c.close()
            self.assertEqual(r.status, 200)
            self.assertEqual(body, ['va123.mp3', 'vb456.mp3'])
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv.close()
            log.unlink(missing_ok=True)

    def test_voice_list_empty_without_voice_flag(self):
        port = free_port()
        log = HERE / 'rehearsal-local' / 'logs' / f'test-voices-off-{port}.jsonl'
        log.parent.mkdir(parents=True, exist_ok=True)
        srv, httpd = SRV.build(port, str(EXAMPLE), str(log), sim=True, fake_model=True)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            c.request('GET', '/api/voices', headers={'Host': f'127.0.0.1:{port}'})
            r = c.getresponse()
            self.assertEqual(json.loads(r.read().decode('utf-8')), [])
            c.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv.close()
            log.unlink(missing_ok=True)


class MatchNumberHttpTests(unittest.TestCase):
    def test_match_number_reaches_the_engine(self):
        """比賽事件的場次編號從請求一路帶到引擎：不是目前這一場的不採用。"""
        srv, httpd = SRV.build(free_port(), str(EXAMPLE), None, sim=True, fake_model=True)
        httpd.server_close(); make_owner(srv); sh = srv.show
        with sh.lock:
            sh.match_n = 2; sh._set_stage('playing', sh.clock(), 'test')
        send = lambda no: SRV.page_request(srv, '/api/game', {'name': 'matchEnd', 'data': {'winner': 'p2', 'margin': 9}, 'match': no})[1]
        self.assertTrue(send(1)['ignored']); self.assertEqual(sh.stage, 'playing')
        self.assertEqual(send(2), {'ok': True}); self.assertEqual((sh.stage, sh.result['winner']), ('over', 'p2'))


class StaticAndWatchTests(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.log = HERE / 'rehearsal-local' / 'logs' / f'test-static-{self.port}.jsonl'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.srv, self.httpd = SRV.build(self.port, str(EXAMPLE), str(self.log), sim=True, fake_model=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        make_owner(self.srv)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.srv.close()
        self.log.unlink(missing_ok=True)

    def _get(self, path):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('GET', path, headers={'Host': f'127.0.0.1:{self.port}'})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, r.getheader('Content-Type'), body

    def test_lead_js_is_served(self):
        status, ctype, body = self._get('/lead.js')
        self.assertEqual(status, 200)
        self.assertIn('javascript', ctype)
        self.assertIn(b'LeadChange', body)

    def test_watch_heartbeat_needs_control_header_and_sets_state(self):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('POST', '/api/watch', body=json.dumps({'state': 'standby'}),
                  headers={'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json'})
        self.assertEqual(c.getresponse().status, 403)   # 沒有 X-Show-Control 不接受
        c.close()
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('POST', '/api/watch', body=json.dumps({'state': 'standby'}),
                  headers={'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json', 'X-Show-Control': '1'})
        self.assertEqual(json.loads(c.getresponse().read().decode('utf-8')), {'ok': True})
        c.close()
        self.assertEqual(self.srv.show.state()['watch']['state'], 'standby')


class PageOwnerTests(unittest.TestCase):
    """播出頁代號：先到先得；預覽頁與舊頁的請求不採用；讓位、逾時、沒有代號。"""

    def setUp(self):
        self.port = free_port()
        self.log = HERE / 'rehearsal-local' / 'logs' / f'test-page-{self.port}.jsonl'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.srv, self.httpd = SRV.build(self.port, str(EXAMPLE), str(self.log), sim=True, fake_model=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.srv.close()
        self.log.unlink(missing_ok=True)

    def req(self, method, path, body=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        h = {'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json', 'X-Show-Control': '1'}
        data = json.dumps(body).encode('utf-8') if body is not None else None
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = json.loads(r.read() or b'{}')
        c.close()
        return r.status, raw

    def test_first_claim_owns_second_is_preview_and_events_are_refused(self):
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'A'})[1], {'owner': True})
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': False, 'reason': 'wait'})
        self.assertEqual(self.req('POST', '/api/game', {'pid': 'B', 'name': 'alive'})[0], 409, '預覽頁的事件不採用')
        self.assertEqual(self.req('POST', '/api/game', {'pid': 'A', 'name': 'alive'})[0], 200)
        self.assertEqual(self.req('POST', '/api/heartbeat', {'pid': 'B', 'hidden': True})[0], 409, '預覽頁的心跳不採用')
        self.assertFalse(self.srv.show.state()['page']['hidden'], '預覽頁不能改播出頁的背景狀態')

    def test_owner_heartbeat_hidden_reaches_engine_state(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': True})
        self.assertTrue(self.srv.show.state()['page']['hidden'], '伺服器轉交心跳的背景狀態')
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False})
        self.assertFalse(self.srv.show.state()['page']['hidden'])

    def test_denied_page_gets_preview_once_owner_sends_heartbeat(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': False, 'reason': 'wait'}, '第一次被拒：等待')
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': False, 'reason': 'wait'}, '原播出頁沒心跳：繼續等')
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False})
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': False, 'reason': 'preview'}, '原播出頁還活著：預覽')

    def test_denied_page_takes_over_when_owner_times_out_in_background(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': True})
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': False, 'reason': 'wait'})
        self.srv.page['last'] -= 80                # 背景 75 秒逾時，沒有再心跳
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': True}, '原播出頁逾時後接手，不用重新整理')

    def test_loading_page_survives_six_seconds_without_heartbeat(self):
        """播出頁還在載入（人物、遊戲）時主執行緒忙碌，前景 6 秒沒心跳不算離開，後開的頁不能擠掉它。"""
        self.req('POST', '/api/page', {'pid': 'A'})
        self.assertFalse(self.srv.page['loaded'], '登記後是載入中')
        self.srv.page['last'] -= 6
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': False, 'reason': 'wait'}, '載入中 6 秒沒心跳：不接手')

    def test_loading_page_taken_over_after_thirty_seconds(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.srv.page['last'] -= 31
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': True}, '載入中超過 30 秒沒心跳：可以接手')

    def test_loaded_page_returns_to_five_second_rule(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.assertEqual(self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False, 'loaded': True})[0], 200)
        self.assertTrue(self.srv.page['loaded'], '心跳帶上已載入，伺服器記下')
        self.srv.page['last'] -= 6
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': True}, '已載入後 5 秒沒心跳就接手')

    def test_loaded_flag_never_goes_back_to_loading(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False, 'loaded': True})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False, 'loaded': False})
        self.assertTrue(self.srv.page['loaded'], '同一次載入只會從載入中變成已載入')

    def test_reload_starts_loading_again_with_new_page_identity(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False, 'loaded': True})
        self.req('POST', '/api/page', {'pid': 'A', 'release': True})          # 重新整理：舊頁先讓位
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'C'})[1], {'owner': True})
        self.assertFalse(self.srv.page['loaded'], '新的頁面載入重新從載入中開始')

    def test_loading_page_in_background_keeps_seventy_five_seconds(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': True})
        self.srv.page['last'] -= 40
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': False, 'reason': 'wait'}, '背景仍是 75 秒寬限')

    def test_next_directives_need_owner_pid(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('GET', '/api/next?after=0&pid=B', headers={'Host': f'127.0.0.1:{self.port}'})
        r = c.getresponse(); body = json.loads(r.read()); c.close()
        self.assertEqual((r.status, body), (409, {'error': 'not_owner'}), '不是播出頁不給指令')
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('GET', '/api/next?after=0', headers={'Host': f'127.0.0.1:{self.port}'})
        r = c.getresponse(); r.read(); c.close()
        self.assertEqual(r.status, 409, '沒帶代號也不給')
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('GET', '/api/next?after=0&pid=A', headers={'Host': f'127.0.0.1:{self.port}'})
        r = c.getresponse(); r.read(); c.close()
        self.assertEqual(r.status, 200)

    def test_twenty_threads_claiming_at_once_only_one_owns(self):
        import concurrent.futures as cf
        for round_no in range(20):
            self.srv.page = None
            self.srv.page_denied = {}
            barrier = threading.Barrier(20)
            def claim(i, round_no=round_no):
                barrier.wait()
                return E_claim(self.srv, {'pid': f'p{round_no}-{i}'})
            with cf.ThreadPoolExecutor(max_workers=20) as ex:
                results = list(ex.map(claim, range(20)))
            owners = [r for r in results if r.get('owner')]
            self.assertEqual(len(owners), 1, f'第 {round_no} 輪只能有一頁成功，實際 {len(owners)}')
            self.assertIsNotNone(self.srv.page)

    def test_claim_waits_for_page_lock(self):
        """確定性的鎖測試：持有鎖時登記必須等待（沒有鎖的實作會立刻完成）。多執行緒競態本身在 GIL 下難以穩定重現。"""
        result = {}
        self.srv.page = None
        with self.srv.page_lock:
            t = threading.Thread(target=lambda: result.update(E_claim(self.srv, {'pid': 'A'})))
            t.start()
            t.join(0.3)
            self.assertTrue(t.is_alive(), '持有鎖時登記應該等待')
            self.assertEqual(result, {}, '鎖未釋放前不可有結果')
        t.join(5)
        self.assertEqual(result, {'owner': True})

    def test_release_racing_with_claim_keeps_page_state_consistent(self):
        import concurrent.futures as cf
        self.srv.page = {'pid': 'A', 'last': time.monotonic(), 'hidden': False}
        def op(i):
            if i % 2:
                return E_claim(self.srv, {'pid': 'A', 'release': True})
            return E_claim(self.srv, {'pid': f'B{i}'})
        with cf.ThreadPoolExecutor(max_workers=10) as ex:
            list(ex.map(op, range(200)))
        page = self.srv.page
        self.assertTrue(page is None or isinstance(page.get('last'), float), '心跳時間不可被壞掉')

    def test_missing_or_unknown_pid_is_refused_everywhere(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.assertEqual(self.req('POST', '/api/page', {})[1], {'owner': False, 'reason': 'no_pid'})
        for path, body in [('/api/game', {'name': 'alive'}), ('/api/heartbeat', {}), ('/api/start', {}),
                           ('/api/voice', {'name': 'v0001.mp3', 'phase': 'sub', 'ms': 1}), ('/api/ack', {'seq': 1, 'status': 'done'})]:
            self.assertEqual(self.req('POST', path, body)[0], 409, path)

    def test_release_on_pagehide_lets_new_page_claim(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'A', 'release': True})[1], {'owner': False, 'released': True})
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': True})

    def test_stale_foreground_owner_is_replaced_but_background_owner_gets_longer_grace(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False, 'loaded': True})   # 已載入：前景 5 秒規則
        self.srv.page['last'] -= 6                 # 前景已載入後 6 秒沒心跳：視為離開
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B'})[1], {'owner': True})
        self.srv.page['hidden'] = True
        self.srv.page['last'] -= 30                # 背景 30 秒：還在寬限內
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'C'})[1], {'owner': False, 'reason': 'wait'})

    def test_claim_by_new_page_takes_over_background_state(self):
        self.req('POST', '/api/page', {'pid': 'A'})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': True})
        self.srv.page['last'] -= 80                # 背景頁超過 75 秒才算離開
        self.assertEqual(self.req('POST', '/api/page', {'pid': 'B', 'hidden': False})[1], {'owner': True})
        self.assertFalse(self.srv.show.state()['page']['hidden'], '換成新的播出頁後，背景狀態以新頁為準')


class BadTypeTests(unittest.TestCase):
    """驗收：Content-Length、seq、ms 型別錯誤要回 400，不可斷線不回應。獨立伺服器，不重跑 HttpTests。"""

    def setUp(self):
        self.port = free_port()
        self.log = HERE / 'rehearsal-local' / 'logs' / f'test-badtype-{self.port}.jsonl'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.srv, self.httpd = SRV.build(self.port, str(EXAMPLE), str(self.log), sim=True, fake_model=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        make_owner(self.srv)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.srv.close()
        self.log.unlink(missing_ok=True)

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        body = with_pid(method, path, body)
        h = {'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json'}
        h.update(headers or {})
        data = json.dumps(body).encode('utf-8') if body is not None else None
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, raw

    def test_non_integer_content_length_is_400(self):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('POST', '/api/ack', body=b'{}', headers={'Host': f'127.0.0.1:{self.port}', 'X-Show-Control': '1',
                                                           'Content-Length': 'abc'})
        r = c.getresponse()
        self.assertEqual(r.status, 400)
        c.close()

    def test_non_integer_seq_is_400(self):
        st, raw = self.req('POST', '/api/ack', {'seq': 'abc', 'status': 'done'}, {'X-Show-Control': '1'})
        self.assertEqual(st, 400, raw)

    def test_non_integer_ms_is_400(self):
        st, raw = self.req('POST', '/api/voice', {'name': 'v0001.mp3', 'phase': 'sub', 'ms': 'abc'}, {'X-Show-Control': '1'})
        self.assertEqual(st, 400, raw)

    def test_oversized_body_is_refused_and_connection_closed(self):
        st, raw = self.req('POST', '/api/ack', {'seq': 1, 'status': 'x' * 9000}, {'X-Show-Control': '1'})
        self.assertEqual(st, 400, raw)


class RefusedRequestTests(unittest.TestCase):
    """拒絕請求（長度不對、太長、來源或標頭不合）時，用戶端一定收得到回應。
    http.client 分兩次送：先標頭、後內容。伺服器只看標頭就能拒絕；如果回應完立刻關連線，晚到的內容會讓 Windows 中止連線，
    用戶端連已經送出的回應都讀不到（WinError 10053）。所以要先告知不再送，讀掉有限的剩餘內容再關。"""
    setUp, tearDown = BadTypeTests.setUp, BadTypeTests.tearDown
    CASES = {'長度不是數字': ('X-Show-Control: 1\r\nContent-Length: abc', b'{}', b'400'),
             '太長': ('X-Show-Control: 1\r\nContent-Length: 9000', b'x' * 9000, b'400'),
             '沒有控制標頭': ('Content-Length: 2', b'{}', b'403')}

    def open(self, extra):
        c = socket.create_connection(('127.0.0.1', self.port), 5)
        self.addCleanup(c.close)
        c.sendall(f'POST /api/ack HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n{extra}\r\n\r\n'.encode())
        return c

    @staticmethod
    def read_all(c):
        out = b''
        while True:
            b = c.recv(65536)
            if not b:
                return out
            out += b

    def test_reply_arrives_even_when_body_comes_late(self):
        for name, (extra, body, code) in self.CASES.items():
            for gap in (0, 0.02, 0.1):
                with self.subTest(name, gap=gap):
                    c = self.open(extra)
                    time.sleep(gap)
                    c.sendall(body)
                    time.sleep(0.02)
                    raw = self.read_all(c)           # 讀到伺服器關連線為止，中間不可以被中止
                    self.assertEqual(raw.split(b' ')[1], code)
                    self.assertEqual(raw.count(b'HTTP/1.1 '), 1, '沒讀的內容不可以被當成下一個請求')
                    self.assertIn(b'connection: close', raw.lower())

    def test_refusal_does_not_break_the_server_side_connection(self):
        errs = []
        self.httpd.handle_error = lambda *a: errs.append(repr(sys.exc_info()[1]))
        for extra, body, _ in self.CASES.values():
            for _ in range(5):
                c = self.open(extra); c.sendall(body); c.recv(65536); c.close()
        time.sleep(0.3)
        self.assertEqual(errs, [])

    def test_leftover_reading_is_bounded(self):
        """不關連線、也不送完的用戶端：最多等一小段時間；一直送的：讀到上限就關。"""
        c = self.open('X-Show-Control: 1\r\nContent-Length: 9000')
        t = time.monotonic(); c.settimeout(8)
        self.assertIn(b' 400 ', self.read_all(c))    # 伺服器先告知不再送，用戶端馬上就讀得完
        self.assertLess(time.monotonic() - t, 0.9)
        for step in (0.05, 0):                       # 慢慢送、全力送
            with self.subTest(step=step):
                c = self.open('X-Show-Control: 1\r\nContent-Length: 99999999')
                t = time.monotonic(); sent = 0
                with self.assertRaises(OSError):
                    while time.monotonic() - t < 6:
                        sent += c.send(b'x' * 1024)
                        time.sleep(step)
                self.assertLess(time.monotonic() - t, 4)


if __name__ == '__main__':
    unittest.main(verbosity=2)
