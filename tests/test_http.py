import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from approveit.server import Broker, Handler


class HTTPTest(unittest.TestCase):
    def test_browser_api_flow(self):
        with tempfile.TemporaryDirectory() as temp:
            Handler.broker = Broker(str(Path(temp) / 'history.db'))
            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = 'http://127.0.0.1:%s' % server.server_port
            def request(path, data=None):
                req = urllib.request.Request(base + path, data=None if data is None else json.dumps(data).encode(),
                                             headers={} if data is None else {'Content-Type': 'application/json'})
                with urllib.request.urlopen(req) as response:
                    return json.load(response)
            try:
                with urllib.request.urlopen(base + '/') as response:
                    self.assertIn(b'Needs your decision', response.read())
                sid = request('/api/sessions', {})['session_id']
                self.assertEqual(request('/api/sessions')['sessions'][0]['id'], sid)
                rid = request('/api/sessions/%s/input' % sid, {'input': 'printf RESULT_%s 981\n'})['request_id']
                self.assertEqual(request('/api/requests')['requests'][0]['status'], 'pending')
                self.assertEqual(request('/api/requests/%s/decision' % rid, {'decision': 'approve'})['status'], 'sent')
                deadline = time.time() + 3
                while time.time() < deadline:
                    output = request('/api/sessions/%s/output?cursor=0' % sid)['output']
                    if 'RESULT_981' in output:
                        break
                    time.sleep(.05)
                self.assertIn('RESULT_981', output)
                self.assertEqual(request('/api/sessions/%s/close' % sid, {})['status'], 'closed')
                self.assertEqual(request('/api/sessions')['sessions'][0]['status'], 'closed')
                self.assertIn('RESULT_981', request('/api/sessions/%s/output?cursor=0' % sid)['output'])
            finally:
                server.shutdown()
                server.server_close()
                thread.join()
                Handler.broker.db.close()


if __name__ == '__main__':
    unittest.main()
