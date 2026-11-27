# approveIt: research and proposed MVP

Research snapshot: 27 November 2026. This is a proposal for discussion, not an implementation or a claim of production readiness.

## Product direction

approveIt is a service-agnostic approval and access-lifecycle broker for agent identities. An agent requests a named, predefined access scope on a configured resource; an authorized human decides; the broker issues and later revokes a time-limited grant through an adapter. The first end-to-end target is a PostgreSQL database with a read-only scope.

The differentiator to validate is the agent-to-human workflow and a small, consistent adapter contract. Mature products already cover substantial parts of this problem; building approveIt is justified if that focused workflow or deployment model meets needs that existing tools do not. Evaluate using Vault as a credential-issuing backend before committing to a long-term custom secrets engine.

## Reference projects

| Reference | Relevant mature capability | Lesson for approveIt |
| --- | --- | --- |
| [Teleport access requests](https://goteleport.com/docs/admin-guides/access-controls/access-requests/) | Requests for temporary resource or role access, authorized reviewers, and no self-approval; some governance capabilities are enterprise features. | Keep request, reviewer authorization, and grant separate; prohibit self-approval. |
| [StrongDM access workflows](https://docs.strongdm.com/admin/access/access-workflows) | Named resource workflows, requester and approver eligibility, review context, notifications, and early revocation. | Give reviewers the reason, precise scope, resource, and time bounds; begin with one human decision. |
| [HashiCorp Vault database secrets](https://developer.hashicorp.com/vault/docs/secrets/databases) and [leases](https://docs.hashicorp.com/vault/docs/concepts/lease) | Dynamically generated per-consumer database credentials with leases and revocation; database integrations use plugins. | Treat issuance and revocation as a separate adapter-backed lifecycle, with unique credentials and durable lease metadata. Revocation can fail and needs operational attention. |
| [AWS Systems Manager JIT node access](https://docs.aws.amazon.com/systems-manager/latest/userguide/systems-manager-just-in-time-node-access.html) | Requests with a reason, approval policies, temporary session tokens, and lifecycle events for a specific service. | Record identity and decisions and expose lifecycle events; keep service-specific mechanics outside the request model. |

These are architectural references, not proof that their exact feature sets, licensing, or operational tradeoffs fit this project. In particular, Vault is a secrets and leasing system, not by itself the proposed human approval workflow.

## Proposed MVP

Single organization, self-hosted, API-first, with one PostgreSQL resource type and a single predefined read-only scope per resource. A human can use documented API calls to review requests; a web UI is deferred. Configure resources and identities administratively, outside the agent API.

1. **Identity and authorization:** distinct individually attributable agent and human identities using revocable, hashed API keys over TLS. Configure which agents may request which resource/scope and which humans may approve or revoke each resource. No shared approver identity or self-approval. Rate-limit and audit authentication failures. Local keys are a bootstrap mechanism; SSO/MFA are later work.
2. **Request:** an authenticated agent submits a configured resource ID, allowed scope ID, nonempty reason, and requested absolute expiry. Validate expiry is in the future and no later than the configured maximum duration. The pending request has a separate configurable review deadline; it expires without approval when that deadline or the requested access expiry passes. The agent can inspect only its own requests and grants.
3. **Decision:** an authorized human lists and inspects pending requests and approves or denies once, with an optional decision reason. The decision is atomic: competing decisions cannot both succeed. Approval never widens scope or extends requested expiry. If already expired, approval fails. No automatic approval, delegated chains, or renewal in v1.
4. **Issue and retrieve:** approval initiates one grant for the original agent. Create a unique, short-lived PostgreSQL login bound to an administrator-defined read-only role, never arbitrary agent-provided SQL or privileges. The effective expiry is at most the requested expiry and configured maximum. The requester retrieves the credential over TLS via an authenticated, one-time endpoint; it never appears in approval responses, notifications, URLs, logs, or audit records. Store any temporarily retained secret encrypted with a separately managed key, delete it after retrieval or expiry, and document that a lost response requires a new request. Never claim a credential is issued until provisioning succeeds.
5. **Expiry and revocation:** a durable background worker handles due expiry and authorized early revocation, including retries after restarts. Disable login and terminate the grant's existing sessions, remove its role/membership as appropriate, and verify cleanup. Track revocation as pending, complete, or failed; expose and alert on unresolved failures. Access removal is best effort when the target is unreachable, not an unconditional immediate guarantee.
6. **Audit and visibility:** persist append-only application audit events for request, decision, issuance, retrieval, expiry, revocation, and failures, with actor, resource, scope, timestamps, outcome, and correlation IDs. Restrict audit reads to authorized humans. Never include secret material. This is an operational audit trail, not a tamper-proof or query-level audit; protect storage and backups.
7. **Notification:** emit a durable, retryable notification for a pending request through one configured channel (a generic webhook is the proposed first integration); the API remains usable if delivery fails. Authenticate the webhook destination, avoid secrets in payloads, and record delivery failures. Approval and denial are performed through the authenticated API, not webhook callbacks.

## Lifecycle and adapter boundary

Keep the business model independent of PostgreSQL:

- **Resource:** opaque ID, adapter type and administrator-owned configuration. **Scope:** an administrator-defined, human-readable capability mapped by the adapter to service-specific rights.
- **Request:** requester, resource, scope, reason, requested expiry, review deadline and immutable decision. Suggested states: `pending`, `approved`, `denied`, `expired`.
- **Grant:** linked to one approved request; contains effective expiry, adapter reference and lifecycle status. Suggested states: `provisioning`, `active`, `revoking`, `revoked`, `expired`, `failed`. `expired` means cleanup confirmed after the deadline, not merely that time has passed. Store cleanup failures and retry metadata separately from the request decision.
- **Adapter operations:** validate configured resource/scope; provision with a stable grant ID and effective expiry; revoke and verify by that ID. Provision and revoke must be idempotent or support reconciliation after unknown outcomes. The core owns authorization, timing, persistence, audit and retries. Adapter results contain opaque references and one-time secret material; avoid a database-specific shape in the core.

Do not assume a single atomic transaction spans broker storage and the target service. Persist intent before external operations; reconcile incomplete operations after a crash, including provisioning that succeeded remotely but whose response was lost. Concurrent retrieval, expiry, and revocation must not release a credential for a non-active grant. Specify secure key management, audit retention, and the exact reconciliation algorithm during design.

## PostgreSQL constraints

- Restrict the adapter to a tested PostgreSQL version and password-authenticated connections, TLS verification, and preconfigured roles. Validate effective privileges, including `PUBLIC` grants, schema access, role inheritance and default privileges; the label “read-only” alone is insufficient. The adapter's administrative identity is powerful and needs narrowly scoped rights, network controls, and secure secret storage.
- PostgreSQL [`VALID UNTIL`](https://www.postgresql.org/docs/17/sql-createrole.html) expires the password, not the role, and does not enforce expiry for non-password authentication. It does not itself terminate existing sessions. Require compatible `pg_hba.conf` rules and combine expiry with explicit cleanup.
- [Session termination](https://www.postgresql.org/docs/16/functions-admin.html) requires sufficient privileges and must be checked for success. Existing sessions may remain if the database is unreachable or termination fails. Define and test behavior through connection poolers before supporting them.
- PostgreSQL warns that role password statements can expose plaintext through logging or transport ([ALTER ROLE documentation](https://www.postgresql.org/docs/current/sql-alterrole.html)). Use verified TLS, an appropriate SCRAM verifier strategy, and safe logging configuration; validate this in integration tests.

## MVP acceptance criteria

- An allowed agent requests the configured scope; an authorized human sees its reason and exact deadline, approves once, and only that agent can retrieve and use its unique credential to read allowed data. A disallowed write and access to an unapproved resource fail.
- Unauthorized agents/reviewers, self-approval, invalid scopes, expired requests, duplicate decisions and duplicate retrieval are rejected. A denied or expired request never creates a usable credential.
- Early revocation and expiry prevent new logins and terminate existing sessions when the target is reachable; the API reports pending/failure rather than success when cleanup cannot be verified. Restarting the worker resumes pending cleanup.
- Provisioning timeouts, duplicate jobs, lost responses, simultaneous decision/revocation/retrieval and broker restarts do not create untracked usable credentials; reconciliation finds and removes or records any orphaned role.
- Audit records show the lifecycle and failures without passwords or API keys. A failed notification is retried and does not silently approve or block manual review.

## Explicitly deferred

SSO/MFA, a browser UI, multiple approval steps, policy language, automatic approval, credential renewal, multiple organizations, arbitrary SQL permissions, additional adapters, proxy/session recording, query-level audit, push/email/chat integrations beyond the initial webhook, and production-scale high availability. Prioritize these from actual user feedback rather than assuming they are required for the first end-to-end test.

## Decisions to validate before implementation

- Who operates the first deployment, and which agents, approvers, and PostgreSQL environment will pilot it?
- Is API-only human review acceptable for the pilot, and which webhook receiver is available?
- Is direct PostgreSQL role management acceptable, or should a Vault-backed adapter be the first implementation? Compare operational ownership and dependencies before deciding.
- What maximum access duration, review deadline, allowed schemas/tables, notification delivery objective, and revocation retry/alert thresholds fit the pilot?
- What identity, retention, encryption-key management, and deployment requirements must be met before real sensitive data is used?
