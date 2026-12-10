# Security model

## Accounts and tenant isolation

Passwords are hashed with scrypt and a random salt. Sessions expire after seven days. Sign-out revokes the database record, and browser cookies are HTTP-only, same-site, and secure under HTTPS settings. State-changing browser requests require JSON and reject a cross-origin browser request. Use `INFRAPILOT_ORIGIN` for the public custom domain or the host-provided origin. The server serves UI and API from one origin and sends content security headers.

The session determines the workspace. Membership authorizes a workspace switch, and workspace-scoped reads, writes, and foreign keys protect tenant records. Members can review and comment. Approvers can operate the simulator and approve recovery. Admins can register services and dependencies, manage permitted team roles, and rotate the tenant's ingestion key. Only owners can grant the admin role. Ingestion keys are stored as hashes, are scoped to ingestion, and are issued once on rotation.

## Telemetry and providers

Send a JSON object with `events` to `POST /api/ingest` using the workspace's bearer key. An event requires `id`, `service`, `ts` in Unix milliseconds, `kind`, and `name`. Metrics also require a finite numeric `value`. The API accepts at most 500 events and one MiB per request. An event ID is unique within a workspace. Accepted events persist before the worker runs, and deduplication makes an ingestion retry safe. Rate limits, bounded request concurrency, queue limits, and bounded worker retries protect the demo instance.

The ingestion boundary redacts common credential forms. Collectors should minimize and redact sensitive fields before transmission. The optional provider receives numeric anomaly features and opaque indexes. The response parser accepts a permutation of those indexes under a one-call budget and a fixed schema. No log text, trace message, credentials, or recovery control is passed to the provider. Configure it only through trusted deployment settings.

## Recovery and audit

Recovery reads a persisted recommendation and workspace role. The executor accepts only a known action and its matching sandbox service. The application records approval, execution, verification, and rollback alongside the corresponding state changes. Verification applies fixed health thresholds to newly generated simulator samples. A verification failure restores the pre-action simulator state. A manual rollback can restore the most recent verified scenario while its snapshot is valid.

Database triggers reject updates or deletes of audit rows. Each entry includes the hash of the preceding entry, and the audit API validates the chain. The database owner can alter schema and has to be trusted. Use separate database credentials from the hosting secret manager and restrict administrative access and backups. Hosted `/metrics` needs a configured bearer token.

## Deployment boundary

This build uses application-enforced tenant isolation and has a single web/worker process per deployment. HTTP throttling is process-local. Telemetry and audit tables retain what they receive, so agree on data retention and capacity before a long-running installation. Email verification, account recovery, external notifications, and customer-managed SSO are outside the current release. Stripe integration is test mode only. CI scans the pinned runtime dependencies and exercises the database adapters.
