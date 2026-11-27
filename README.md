# approveIt

A local prototype that lets an agent submit terminal input for a human to approve or deny. A persistent terminal is shared across submissions, so it can run interactive tools such as `psql`.

## Start with Docker

Docker Compose starts both approveIt and a disposable PostgreSQL database:

```sh
docker compose up -d --build --wait
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). If a locally started approveIt already uses port 8765, stop it first or use `APPROVEIT_PORT=8766 docker compose up -d --build --wait` and open port 8766. The database is published on `127.0.0.1:55432`. Both ports are bound to localhost on the host. The application also listens on its container network, so other containers on that network can access it without authentication. This setup is for trusted local testing only.

To stop the containers, run `docker compose down`. Named volumes retain the database and approval history. `docker compose down -v` deletes **both** volumes and their data.

## Start without Docker

Python 3.9+ on macOS or Linux; no packages required.

```sh
python3 -m approveit.server
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Select a session in the browser to view its terminal output alongside pending approvals. The view is a plain output log, not a full terminal emulator; it can include sensitive output. Output is retained in memory for active sessions and the 20 most recently closed sessions, and disappears when the server restarts. History is stored in `~/.approveit/history.sqlite3` by default; use `--data /path/to/history.sqlite3` or `--port 8766` to change these. The server listens only on IPv4 localhost. Stop it with Ctrl-C.

## Try it

In another terminal, create a session and copy its ID:

```sh
python3 -m approveit.client start
python3 -m approveit.client send SESSION_ID 'echo hello' --wait
```

Approve the input in the browser. Then read the terminal output and close the session:

```sh
python3 -m approveit.client output SESSION_ID
python3 -m approveit.client close SESSION_ID
```

`send` appends Enter by default. Use `--no-newline` to submit other text. `output` returns a JSON cursor; pass it with `--cursor` on the next call to read only newer output. Output arrives asynchronously and can appear after a request becomes `sent`. `sent` means bytes were delivered to the terminal, not that the command completed or succeeded. Terminal output is kept in memory (up to one million characters per session); history stores the input and decision, not output or process exit status.

For PostgreSQL, start the server with the desired `PGHOST`, `PGDATABASE`, `PGUSER`, and credential configuration in its environment; start a session, submit `psql`, approve it, and then submit SQL blocks. Use a dedicated read-only PostgreSQL account. The server inherits its launch environment into the shell. Do not put passwords in submitted input: inputs are stored in the local history database. This prototype does not redact terminal output or secrets.

## Test the Docker setup

The Compose setup includes sample revenue data and a read-only test user. The credentials in `compose.yaml` and `docker/postgres/init.sql` are deliberately public; use them only for the demo. Initialization happens only on a fresh database volume.

After starting Docker Compose, create a terminal session from another host terminal:

```sh
docker compose exec -T approveit python -m approveit.client start
```

Copy the session ID and substitute it below. Submit `psql`, then approve it in the browser. The approveIt container already has the PostgreSQL client and demo connection settings:

```sh
docker compose exec -T approveit python -m approveit.client send SESSION_ID 'psql' --wait
```

Submit a query, approve it in the browser, and read the result:

```sh
docker compose exec -T approveit python -m approveit.client send SESSION_ID 'SELECT * FROM monthly_revenue;' --wait
docker compose exec -T approveit python -m approveit.client output SESSION_ID
```

Output arrives asynchronously; run the output command again if the result is not there yet. The demo user can select the table but cannot insert, update, or delete. Finish by submitting `\q`, approving it, and closing the session:

```sh
docker compose exec -T approveit python -m approveit.client send SESSION_ID '\q' --wait
docker compose exec -T approveit python -m approveit.client close SESSION_ID
```

The Compose database is also reachable from a host PostgreSQL client at `127.0.0.1:55432`, database `approveit_demo`, user `approveit_readonly`, password `approveit_readonly_test`. Its admin password is `approveit_admin_test`. If approveIt runs locally rather than in Docker, start `psql` on the host with these connection settings. The test password is visible to processes in the container and is not a secret.

## Agent integration

The client above is usable from an agent that can run commands. For a native integration, expose the following local HTTP calls as agent tools. A submission is asynchronous: show the user the browser URL and poll `/api/requests` until its status changes. All POST bodies are JSON.

- `POST /api/sessions` with `{}` → `{ "session_id": "..." }`.
- `POST /api/sessions/SESSION_ID/input` with `{ "input": "echo hello\n" }` → `{ "request_id": "..." }`. Include a newline to press Enter.
- `GET /api/sessions` → recent sessions and their open/closed status.
- `GET /api/requests` → recent requests and their status (`pending`, `sent`, `denied`, `cancelled`, `failed`, or `sending`).
- `GET /api/sessions/SESSION_ID/output?cursor=0` → output and next cursor.
- `POST /api/sessions/SESSION_ID/close` with `{}` → close the session and cancel pending input.
- The local review page uses `POST /api/requests/REQUEST_ID/decision` with `{ "decision": "approve" }` or `"deny"`.

Only one request can be pending per session. On restart, sessions are closed and pending requests cancelled. A `sending` history entry means delivery was interrupted and its outcome is unknown; it is never replayed automatically.

## Prototype boundaries

This is a trusted local, single-user experiment, not a security sandbox. There is no authentication: any local process can create sessions, approve requests, and read history. Approved commands run with the server user's permissions and environment. An agent with another shell or network path can bypass approveIt. A terminal program may act on input before Enter, run subprocesses, or continue running after an approval; reviewing text does not enforce SQL read-only access or make secrets inaccessible. Escape/control sequences and terminal output may be misleading. Only use it with commands and environments you trust.

Run tests with `python3 -m unittest discover -s tests -v`.
