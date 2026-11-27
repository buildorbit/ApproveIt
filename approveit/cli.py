"""Agent-facing CLI for approval-gated terminal sessions."""
import argparse
import re
import shlex
import sys
import threading
import time
import urllib.error
import uuid

from approveit.client import call


class ApprovalError(Exception):
    pass


class Session:
    def __init__(self, url, timeout):
        self.url, self.timeout = url.rstrip('/'), timeout
        self.id = call(self.url, '/api/sessions', {})['session_id']
        self.cursor = 0
        self.stop = threading.Event()
        self.output_thread = None

    def submit(self, text):
        rid = call(self.url, '/api/sessions/%s/input' % self.id, {'input': text})['request_id']
        print('Waiting for approval at %s (session %s, request %s)…' %
              (self.url, self.id[:8], rid[:8]), file=sys.stderr, flush=True)
        deadline = time.monotonic() + self.timeout if self.timeout else None
        while True:
            request = call(self.url, '/api/requests/' + rid)
            status = request['status']
            if status == 'sent':
                print('Approved and sent.', file=sys.stderr, flush=True)
                return
            if status not in ('pending', 'sending'):
                raise ApprovalError('Input was %s%s' % (status, ': ' + request['error'] if request.get('error') else ''))
            if deadline and time.monotonic() >= deadline:
                raise ApprovalError('Timed out waiting for approval; closing the session cancels any pending input.')
            time.sleep(0.3)

    def read(self):
        result = call(self.url, '/api/sessions/%s/output?cursor=%d' % (self.id, self.cursor))
        self.cursor = result['cursor']
        if result.get('truncated'):
            print('\n[Earlier terminal output was truncated.]', file=sys.stderr, flush=True)
        return result['output']

    def close(self):
        self.stop.set()
        if self.output_thread:
            self.output_thread.join(timeout=3)
        try:
            call(self.url, '/api/sessions/%s/close' % self.id, {})
        except (RuntimeError, urllib.error.URLError):
            pass


def interactive(session):
    def stream():
        while not session.stop.is_set():
            try:
                data = session.read()
                if data:
                    sys.stdout.write(data)
                    sys.stdout.flush()
            except (RuntimeError, urllib.error.URLError) as exc:
                print('\nTerminal output unavailable: %s' % exc, file=sys.stderr, flush=True)
                return
            session.stop.wait(0.15)

    print('Session %s. Each line needs approval. Type :quit to end.' % session.id[:8], file=sys.stderr, flush=True)
    session.output_thread = threading.Thread(target=stream, daemon=True)
    session.output_thread.start()
    while True:
        try:
            line = input('approveit> ')
        except EOFError:
            print(file=sys.stderr)
            return 0
        if line == ':quit':
            return 0
        if not line:
            continue
        try:
            session.submit(line + '\n')
        except ApprovalError as exc:
            print(str(exc), file=sys.stderr, flush=True)
            if 'Timed out' in str(exc):
                return 1


def run_one(session, command, command_timeout):
    # The complete wrapper is displayed for approval, including the command and completion marker.
    # The random marker lets us detect process completion, rather than guessing from output silence.
    marker = '__approveit_' + uuid.uuid4().hex + '__'
    wrapped = "sh -c %s; printf '\\n%s%%s\\n' \"$?\"\n" % (shlex.quote(command), marker)
    session.submit(wrapped)
    deadline = time.monotonic() + command_timeout if command_timeout else None
    output = ''
    pattern = re.compile(r'(?:\r?\n)' + re.escape(marker) + r'(\d+)\r?\n')
    while True:
        output += session.read()
        match = pattern.search(output)
        if match:
            sys.stdout.write(output[:match.start()])
            sys.stdout.flush()
            return int(match.group(1))
        if deadline and time.monotonic() >= deadline:
            if output:
                sys.stdout.write(output)
                sys.stdout.flush()
            raise ApprovalError('Timed out waiting for command completion; closing the session.')
        time.sleep(0.15)


def main():
    parser = argparse.ArgumentParser(description='Approval-gated terminal for agents')
    parser.add_argument('--url', default='http://127.0.0.1:8765', help='approveIt server URL')
    parser.add_argument('--approval-timeout', type=float, default=300, help='seconds to wait for approval; 0 means unlimited (default: 300)')
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('terminal', help='interactive line-by-line terminal')
    run = sub.add_parser('run', help='run one non-interactive shell command')
    run.add_argument('command', help='shell command to submit for approval')
    run.add_argument('--timeout', type=float, default=60, help='command timeout after approval; 0 means unlimited (default: 60 seconds)')
    args = parser.parse_args()
    if args.approval_timeout < 0 or (args.action == 'run' and args.timeout < 0):
        parser.error('timeouts cannot be negative')
    session = None
    try:
        session = Session(args.url, args.approval_timeout)
        return interactive(session) if args.action == 'terminal' else run_one(session, args.command, args.timeout)
    except (ApprovalError, RuntimeError, urllib.error.URLError, OSError) as exc:
        print('approveIt: %s' % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\napproveIt: interrupted; closing the session.', file=sys.stderr)
        return 130
    finally:
        if session:
            session.close()


if __name__ == '__main__':
    sys.exit(main())
