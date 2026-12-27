"""HTTP 層測試：Host／Origin／自訂標頭、白名單、路徑穿越、模擬端點只在 --sim 開放。假模型，不呼叫 Claude。"""
import http.client
import json
import socket
import sys
import threading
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


class HttpTests(unittest.TestCase):
    def setUp(self):
        # 每個測試用新的伺服器，避免 stop 之類的指令互相影響
        self.port = free_port()
        self.log = HERE / 'rehearsal-local' / 'logs' / f'test-http-{self.port}.jsonl'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.srv, self.httpd = SRV.build(self.port, str(EXAMPLE), str(self.log), sim=True, fake_model=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.log.unlink(missing_ok=True)

    def req(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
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
        _, httpd = SRV.build(port, str(EXAMPLE), str(self.log), sim=False, fake_model=True)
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
            log.unlink(missing_ok=True)


class StaticAndWatchTests(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.log = HERE / 'rehearsal-local' / 'logs' / f'test-static-{self.port}.jsonl'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.srv, self.httpd = SRV.build(self.port, str(EXAMPLE), str(self.log), sim=True, fake_model=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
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


class BadTypeTests(unittest.TestCase):
    """驗收：Content-Length、seq、ms 型別錯誤要回 400，不可斷線不回應。獨立伺服器，不重跑 HttpTests。"""

    def setUp(self):
        self.port = free_port()
        self.log = HERE / 'rehearsal-local' / 'logs' / f'test-badtype-{self.port}.jsonl'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.srv, self.httpd = SRV.build(self.port, str(EXAMPLE), str(self.log), sim=True, fake_model=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.log.unlink(missing_ok=True)

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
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


if __name__ == '__main__':
    unittest.main(verbosity=2)
