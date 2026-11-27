import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from approveit.server import Broker, Handler


class CLITest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.broker = Broker(str(Path(self.temp.name) / 'history.db'))
        Handler.broker = self.broker
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:%s' % self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.broker.db.close()
        self.temp.cleanup()

    def invoke_and_decide(self, command, decision):
        proc = subprocess.Popen([sys.executable, '-m', 'approveit', '--url', self.url, 'run', command],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                requests = self.broker.requests()
                if requests:
                    self.broker.decide(requests[0]['id'], decision)
                    break
                time.sleep(.05)
            else:
                self.fail('CLI did not submit a request')
            stdout, stderr = proc.communicate(timeout=8)
            return proc.returncode, stdout, stderr
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_approved_command_and_exit_status(self):
        code, out, err = self.invoke_and_decide('printf result_%s 734; exit 7', 'approve')
        self.assertEqual(code, 7, err)
        self.assertIn('result_734', out)
        self.assertEqual(self.broker.requests()[0]['status'], 'sent')

    def test_interactive_session_preserves_shell_state(self):
        proc = subprocess.Popen([sys.executable, '-m', 'approveit', '--url', self.url, 'terminal'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            for command in ('TEST_APPROVEIT_VAR=held', 'printf value_%s "$TEST_APPROVEIT_VAR"'):
                proc.stdin.write(command + '\n')
                proc.stdin.flush()
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    pending = [r for r in self.broker.requests() if r['status'] == 'pending']
                    if pending:
                        self.broker.decide(pending[0]['id'], 'approve')
                        break
                    time.sleep(.05)
                else:
                    self.fail('interactive CLI did not submit input')
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                sessions = self.broker.list_sessions()
                if sessions and 'value_held' in self.broker.output(sessions[0]['id'], 0)['output']:
                    break
                time.sleep(.05)
            else:
                self.fail('shell state was not retained')
            proc.stdin.write(':quit\n')
            proc.stdin.flush()
            stdout, stderr = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0, stderr)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_denied_command_never_runs(self):
        path = Path(self.temp.name) / 'should-not-exist'
        code, out, err = self.invoke_and_decide('touch ' + str(path), 'deny')
        self.assertEqual(code, 1)
        self.assertIn('denied', err)
        self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
