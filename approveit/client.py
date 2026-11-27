"""Small command-line client for local agents."""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def call(base, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(base + path, data=data, headers={'Content-Type': 'application/json'} if data is not None else {})
    try:
        with urllib.request.urlopen(request) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(json.load(exc).get('error', str(exc))) from exc


def main():
    parser = argparse.ArgumentParser(description='Use an approveIt local terminal')
    parser.add_argument('--url', default='http://127.0.0.1:8765')
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('start')
    send = sub.add_parser('send')
    send.add_argument('session')
    send.add_argument('input', help='Text to send; a newline is appended by default')
    send.add_argument('--no-newline', action='store_true')
    send.add_argument('--wait', action='store_true', help='Wait for the human decision')
    output = sub.add_parser('output')
    output.add_argument('session')
    output.add_argument('--cursor', type=int, default=0)
    close = sub.add_parser('close')
    close.add_argument('session')
    args = parser.parse_args()
    try:
        if args.action == 'start':
            result = call(args.url, '/api/sessions', {})
        elif args.action == 'send':
            content = args.input + ('' if args.no_newline else '\n')
            result = call(args.url, '/api/sessions/%s/input' % args.session, {'input': content})
            if args.wait:
                print('Waiting for approval: ' + result['request_id'], file=sys.stderr, flush=True)
                while True:
                    requests = call(args.url, '/api/requests')['requests']
                    match = next((r for r in requests if r['id'] == result['request_id']), None)
                    if match and match['status'] != 'pending':
                        result = match
                        break
                    time.sleep(1)
        elif args.action == 'output':
            result = call(args.url, '/api/sessions/%s/output?cursor=%s' % (args.session, args.cursor))
        else:
            result = call(args.url, '/api/sessions/%s/close' % args.session, {})
        print(json.dumps(result))
        if args.action == 'send' and args.wait and result['status'] != 'sent':
            sys.exit(1)
    except (RuntimeError, urllib.error.URLError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
