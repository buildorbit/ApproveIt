import tempfile
import time
import unittest
from pathlib import Path
from approveit.server import Broker


class BrokerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.broker = Broker(str(Path(self.tmp.name) / 'history.db'))
        self.sid = self.broker.create_session()

    def tearDown(self):
        self.broker.close_session(self.sid)
        self.broker.db.close()
        self.tmp.cleanup()

    def test_approval_delivers_and_denial_does_not(self):
        denied = self.broker.submit(self.sid, 'echo NEVER_SHOULD_RUN_123\n')
        self.assertEqual(self.broker.decide(denied, 'deny'), 'denied')
        approved = self.broker.submit(self.sid, 'printf APPROVED_MARKER_%s 456\n')
        self.assertEqual(self.broker.decide(approved, 'approve'), 'sent')
        deadline = time.time() + 3
        output = ''
        while time.time() < deadline:
            output = self.broker.output(self.sid, 0)['output']
            if 'APPROVED_MARKER_456' in output:
                break
            time.sleep(.05)
        self.assertIn('APPROVED_MARKER_456', output)
        self.assertNotIn('NEVER_SHOULD_RUN_123', output)
        with self.assertRaises(ValueError):
            self.broker.decide(approved, 'approve')

    def test_pending_is_cancelled_when_closed(self):
        rid = self.broker.submit(self.sid, 'echo hi\n')
        self.assertTrue(self.broker.close_session(self.sid))
        self.assertEqual(next(r for r in self.broker.requests() if r['id'] == rid)['status'], 'cancelled')
        with self.assertRaises(ValueError):
            self.broker.decide(rid, 'approve')

    def test_only_one_pending(self):
        self.broker.submit(self.sid, 'echo one\n')
        with self.assertRaises(ValueError):
            self.broker.submit(self.sid, 'echo two\n')


if __name__ == '__main__':
    unittest.main()
