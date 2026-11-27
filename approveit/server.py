"""Local approval-gated PTY. This is a trusted single-user prototype."""
import argparse
import json
import os
import pty
import select
import signal
import sqlite3
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
MAX_BODY = 65536


class Broker:
    def __init__(self, db_path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, created REAL NOT NULL, status TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, input TEXT NOT NULL,
              status TEXT NOT NULL, created REAL NOT NULL, decided REAL, error TEXT);
        ''')
        # A terminal cannot survive a server restart. Do not silently execute old requests.
        self.db.execute("UPDATE sessions SET status='closed' WHERE status='open'")
        self.db.execute("UPDATE requests SET status='cancelled', decided=? WHERE status='pending'", (time.time(),))
        self.db.commit()
        self.sessions = {}
        self.closed_output = {}

    def create_session(self):
        master, slave = pty.openpty()
        try:
            proc = subprocess.Popen([os.environ.get('SHELL', '/bin/sh'), '-i'], stdin=slave, stdout=slave,
                                    stderr=slave, start_new_session=True, close_fds=True)
        except Exception:
            os.close(master)
            raise
        finally:
            os.close(slave)
        sid = uuid.uuid4().hex
        with self.lock:
            self.sessions[sid] = {'fd': master, 'process': proc, 'output': '', 'offset': 0}
            self.db.execute('INSERT INTO sessions VALUES (?, ?, ?)', (sid, time.time(), 'open'))
            self.db.commit()
        threading.Thread(target=self._read, args=(sid,), daemon=True).start()
        return sid

    def _read(self, sid):
        while True:
            with self.lock:
                session = self.sessions.get(sid)
                if not session:
                    return
                fd = session['fd']
            try:
                ready, _, _ = select.select([fd], [], [], 0.5)
                if not ready:
                    continue
                data = os.read(fd, 4096)
                if not data:
                    break
            except (OSError, ValueError):
                break
            with self.lock:
                session = self.sessions.get(sid)
                if not session:
                    return
                session['output'] += data.decode('utf-8', errors='replace')
                # Keep bounded output and preserve an absolute cursor.
                if len(session['output']) > 1_000_000:
                    removed = len(session['output']) - 1_000_000
                    session['output'] = session['output'][removed:]
                    session['offset'] += removed
        self.close_session(sid)

    def close_session(self, sid):
        with self.lock:
            session = self.sessions.pop(sid, None)
            if session is None:
                return False
            self.closed_output[sid] = {'output': session['output'], 'offset': session['offset']}
            if len(self.closed_output) > 20:
                del self.closed_output[next(iter(self.closed_output))]
            self.db.execute("UPDATE sessions SET status='closed' WHERE id=?", (sid,))
            self.db.execute("UPDATE requests SET status='cancelled', decided=? WHERE session_id=? AND status='pending'", (time.time(), sid))
            self.db.commit()
            try:
                os.killpg(session['process'].pid, signal.SIGHUP)
            except ProcessLookupError:
                pass
            try:
                os.close(session['fd'])
            except OSError:
                pass
            threading.Thread(target=self._reap, args=(session['process'],), daemon=True).start()
            return True

    @staticmethod
    def _reap(proc):
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()

    def submit(self, sid, content):
        if not isinstance(content, str) or not content or len(content.encode()) > 32768 or '\x00' in content:
            raise ValueError('input must be nonempty text up to 32 KiB without NUL')
        # Each submission is one reviewable block; callers explicitly include newlines.
        with self.lock:
            if sid not in self.sessions:
                raise ValueError('session is not open')
            if self.db.execute("SELECT 1 FROM requests WHERE session_id=? AND status='pending'", (sid,)).fetchone():
                raise ValueError('session already has a pending request')
            rid = uuid.uuid4().hex
            self.db.execute('INSERT INTO requests (id,session_id,input,status,created) VALUES (?,?,?,?,?)',
                            (rid, sid, content, 'pending', time.time()))
            self.db.commit()
            return rid

    def decide(self, rid, decision):
        if decision not in ('approve', 'deny'):
            raise ValueError('decision must be approve or deny')
        with self.lock:
            row = self.db.execute('SELECT * FROM requests WHERE id=?', (rid,)).fetchone()
            if not row or row['status'] != 'pending':
                raise ValueError('request not found or already decided')
            session = self.sessions.get(row['session_id'])
            if not session:
                raise ValueError('session is not open')
            status, error = 'denied', None
            if decision == 'approve':
                # Persist intent before writing: a crash never replays an approved input.
                self.db.execute("UPDATE requests SET status='sending', decided=? WHERE id=?", (time.time(), rid))
                self.db.commit()
                try:
                    data = row['input'].encode('utf-8')
                    while data:
                        written = os.write(session['fd'], data)
                        data = data[written:]
                    status = 'sent'
                except OSError as exc:
                    status, error = 'failed', str(exc)
            self.db.execute('UPDATE requests SET status=?, decided=?, error=? WHERE id=?', (status, time.time(), error, rid))
            self.db.commit()
            return status

    def request(self, rid):
        with self.lock:
            row = self.db.execute('SELECT * FROM requests WHERE id=?', (rid,)).fetchone()
            return dict(row) if row else None

    def requests(self):
        with self.lock:
            return [dict(r) for r in self.db.execute('SELECT * FROM requests ORDER BY created DESC LIMIT 200')]

    def list_sessions(self):
        with self.lock:
            return [dict(row) for row in self.db.execute(
                'SELECT id, created, status FROM sessions ORDER BY created DESC LIMIT 100')]

    def output(self, sid, cursor):
        with self.lock:
            session = self.sessions.get(sid) or self.closed_output.get(sid)
            if not session:
                raise ValueError('session output is unavailable')
            start = session['offset']
            end = start + len(session['output'])
            if cursor < 0 or cursor > end:
                raise ValueError('invalid cursor')
            return {'output': session['output'][max(cursor, start)-start:], 'cursor': end, 'truncated': cursor < start}


class Handler(BaseHTTPRequestHandler):
    broker = None

    def log_message(self, fmt, *args):
        pass

    def respond(self, status, data, kind='application/json; charset=utf-8'):
        body = json.dumps(data).encode() if kind.startswith('application/json') else data
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'")
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def safe_request(self):
        host = self.headers.get('Host', '')
        ports = {self.server.server_port, getattr(self.server, 'public_port', self.server.server_port)}
        if host not in {f'{name}:{port}' for name in ('127.0.0.1', 'localhost') for port in ports}:
            return False
        origin = self.headers.get('Origin')
        return not origin or origin in ('http://' + host,)

    def do_GET(self):
        if not self.safe_request():
            return self.respond(403, {'error': 'invalid host or origin'})
        parsed = urlparse(self.path)
        if parsed.path == '/':
            return self.respond(200, (ROOT / 'index.html').read_bytes(), 'text/html; charset=utf-8')
        if parsed.path == '/app.js':
            return self.respond(200, (ROOT / 'app.js').read_bytes(), 'text/javascript; charset=utf-8')
        if parsed.path == '/api/requests':
            return self.respond(200, {'requests': self.broker.requests()})
        if parsed.path == '/api/sessions':
            return self.respond(200, {'sessions': self.broker.list_sessions()})
        parts = parsed.path.strip('/').split('/')
        if len(parts) == 3 and parts[:2] == ['api', 'requests']:
            result = self.broker.request(parts[2])
            return self.respond(200, result) if result else self.respond(404, {'error': 'request not found'})
        if len(parts) == 4 and parts[:2] == ['api', 'sessions'] and parts[3] == 'output':
            from urllib.parse import parse_qs
            try:
                cursor = int(parse_qs(parsed.query).get('cursor', ['0'])[0])
                return self.respond(200, self.broker.output(parts[2], cursor))
            except ValueError as exc:
                return self.respond(400, {'error': str(exc)})
        self.respond(404, {'error': 'not found'})

    def do_POST(self):
        if not self.safe_request():
            return self.respond(403, {'error': 'invalid host or origin'})
        if self.headers.get_content_type() != 'application/json':
            return self.respond(415, {'error': 'application/json required'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0 or length > MAX_BODY:
                raise ValueError('invalid body length')
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError('JSON object required')
            parts = urlparse(self.path).path.strip('/').split('/')
            if parts == ['api', 'sessions']:
                return self.respond(201, {'session_id': self.broker.create_session()})
            if len(parts) == 4 and parts[:2] == ['api', 'sessions'] and parts[3] == 'input':
                return self.respond(201, {'request_id': self.broker.submit(parts[2], body.get('input'))})
            if len(parts) == 4 and parts[:2] == ['api', 'sessions'] and parts[3] == 'close':
                if not self.broker.close_session(parts[2]):
                    raise ValueError('session is not open')
                return self.respond(200, {'status': 'closed'})
            if len(parts) == 4 and parts[:2] == ['api', 'requests'] and parts[3] == 'decision':
                return self.respond(200, {'status': self.broker.decide(parts[2], body.get('decision'))})
            return self.respond(404, {'error': 'not found'})
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            return self.respond(400, {'error': str(exc)})


def main():
    parser = argparse.ArgumentParser(description='approveIt local terminal approval prototype')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--host', default='127.0.0.1', help='bind address (default: 127.0.0.1)')
    parser.add_argument('--public-port', type=int, default=None, help='additional localhost port accepted in Host headers')
    parser.add_argument('--data', default=str(Path.home() / '.approveit' / 'history.sqlite3'))
    args = parser.parse_args()
    path = Path(args.data).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    Handler.broker = Broker(str(path))
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.public_port = args.public_port if args.public_port is not None else server.server_port
    print('approveIt running at http://127.0.0.1:%d' % server.server_port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for sid in list(Handler.broker.sessions):
            Handler.broker.close_session(sid)
        server.server_close()


if __name__ == '__main__':
    main()
