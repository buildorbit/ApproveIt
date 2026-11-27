# approveIt

**Human approval for the commands an AI agent runs against protected resources.**

approveIt is a local prototype that gives agents an approval-gated terminal. An agent submits input through the approveIt CLI, a human reviews it in the browser, and approveIt sends it to a terminal session only after approval. Use it for selected workflows, such as querying a database, while the agent continues using its normal tools for other work.

## Features

- **Human-in-the-loop execution:** approve or deny the exact terminal input before it is sent.
- **Agent-facing CLI:** use an interactive session for tools such as `psql`, or run a single command and wait for its result.
- **Session context:** inspect terminal output alongside pending approvals in the browser.
- **Persistent terminal sessions:** keep a CLI open across multiple individually reviewed inputs.
- **Local approval history:** record submitted inputs, decisions, and delivery outcomes.
- **PostgreSQL demo:** try the workflow with sample data and a read-only test account using Docker Compose.
- **Integration API:** create sessions, submit input, check decisions, and retrieve output over local HTTP.

## Quick start

Requires Docker and Docker Compose. From the project directory:

```sh
docker compose up -d --build --wait
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Compose starts approveIt and a disposable PostgreSQL database. If port 8765 is already in use, set `APPROVEIT_PORT=8766` before the command and open port 8766 instead.

In a second terminal, start the agent-facing CLI inside the approveIt container:

```sh
docker compose exec -T approveit python -m approveit terminal
```

At the `approveit>` prompt, enter `psql` and approve it in the browser. Then enter the following query and approve that too:

```sql
SELECT * FROM monthly_revenue;
```

The CLI displays the query result. Enter `:quit` to close the session. For a one-command alternative:

```sh
docker compose exec -T approveit python -m approveit run 'psql -c "SELECT * FROM monthly_revenue;"'
```

The database contains sample data and uses public, predefined test credentials. The account can read the sample table but cannot modify it. Stop the services with `docker compose down`. Data persists in Docker volumes; `docker compose down -v` deletes the database **and** approval history.

## Use with an agent

Give an agent access to the CLI and tell it to use approveIt for the protected workflow. For example:

> Use approveIt to query the reporting database. Submit the SQL through `psql` and wait for human approval.

The CLI creates a session, submits each input, waits for approval, and returns output. The agent environment must support running the CLI and waiting for a human decision. This prototype does not yet provide a native MCP server or automatically intercept existing agent tools.

To run without Docker, use Python 3.9+ on macOS or Linux:

```sh
python3 -m approveit.server        # start the server
python3 -m approveit terminal      # in a second terminal
python3 -m approveit run 'echo hello'
```

Optionally install the CLI with `python3 -m pip install -e .` and use `approveit` in place of `python3 -m approveit`. The server inherits its environment into terminal sessions; configure PostgreSQL connection settings there if testing outside Docker. For another server port, pass `--url http://127.0.0.1:PORT` before the CLI subcommand. Run `python3 -m approveit --help` for options.

## How it works

1. The agent submits terminal input through the CLI or local API.
2. approveIt displays the input and session context in the review page.
3. A person approves or denies the input. Approved input is sent to the session; denied input is not.
4. Terminal output is returned to the agent and displayed in the browser.

The interactive CLI is line-oriented and not a full terminal emulator. A `run` command is submitted with a shell wrapper that the reviewer can see. A `sent` outcome means input was delivered to the terminal; it does not by itself mean the command succeeded. Output is kept in memory while the server runs and may contain sensitive data. Approval history is stored in SQLite.

## Local prototype boundaries

approveIt is intended for **trusted local testing**, not production security enforcement. There is no authentication or authorization: local processes can use the API and make decisions. The Docker container is also reachable by other containers on its network. Commands run with the terminal process's permissions and environment, so they may read or expose configured credentials. approveIt does not redact secrets from output or history.

Approval covers the input sent through approveIt, not every action a program may later perform. An agent with another terminal, network path, or credential can bypass it. Database permissions—not the approval screen—enforce the PostgreSQL demo's read-only access.

Run the test suite with `python3 -m unittest discover -s tests -v`.
