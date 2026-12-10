CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, plan TEXT NOT NULL,
    sandbox_state TEXT NOT NULL, active_scenario TEXT, demo INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS memberships (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id), user_id TEXT NOT NULL REFERENCES users(id),
    role TEXT NOT NULL CHECK (role IN ('owner','admin','approver','viewer')),
    PRIMARY KEY (workspace_id, user_id)
);
CREATE TABLE IF NOT EXISTS sessions (
    hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    expires BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS services (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id), id TEXT NOT NULL,
    name TEXT NOT NULL, description TEXT NOT NULL, environment TEXT NOT NULL,
    PRIMARY KEY (workspace_id, id)
);
CREATE TABLE IF NOT EXISTS edges (
    workspace_id TEXT NOT NULL, source TEXT NOT NULL, target TEXT NOT NULL,
    PRIMARY KEY (workspace_id, source, target),
    FOREIGN KEY (workspace_id, source) REFERENCES services(workspace_id, id),
    FOREIGN KEY (workspace_id, target) REFERENCES services(workspace_id, id)
);
CREATE TABLE IF NOT EXISTS ingest_keys (
    hash TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    workspace_id TEXT NOT NULL, id TEXT NOT NULL, service TEXT NOT NULL, ts BIGINT NOT NULL,
    kind TEXT NOT NULL, simulated INTEGER NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (workspace_id, id), FOREIGN KEY (workspace_id, service) REFERENCES services(workspace_id, id)
);
CREATE INDEX IF NOT EXISTS events_recent ON events (workspace_id, simulated, ts DESC);
CREATE INDEX IF NOT EXISTS events_explorer ON events (workspace_id, ts DESC, id DESC);
CREATE TABLE IF NOT EXISTS jobs (
    workspace_id TEXT PRIMARY KEY REFERENCES workspaces(id), attempts INTEGER NOT NULL DEFAULT 0,
    due BIGINT NOT NULL, failed INTEGER NOT NULL DEFAULT 0, pending BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS incidents (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id), id TEXT NOT NULL, title TEXT NOT NULL,
    severity TEXT NOT NULL, status TEXT NOT NULL, source TEXT NOT NULL, fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, detail TEXT NOT NULL, snapshot TEXT,
    PRIMARY KEY (workspace_id, id)
);
CREATE INDEX IF NOT EXISTS incidents_recent ON incidents (workspace_id, created_at DESC);
CREATE TABLE IF NOT EXISTS usage (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id), month TEXT NOT NULL,
    events BIGINT NOT NULL DEFAULT 0, processed_events BIGINT NOT NULL DEFAULT 0,
    investigations INTEGER NOT NULL DEFAULT 0, cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
    PRIMARY KEY (workspace_id, month)
);
CREATE TABLE IF NOT EXISTS comments (
    id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, incident_id TEXT NOT NULL,
    author TEXT NOT NULL, body TEXT NOT NULL, at TEXT NOT NULL,
    FOREIGN KEY (workspace_id, incident_id) REFERENCES incidents(workspace_id, id)
);
CREATE TABLE IF NOT EXISTS audit (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id), seq INTEGER NOT NULL, incident_id TEXT,
    at TEXT NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, detail TEXT NOT NULL,
    previous_hash TEXT NOT NULL, hash TEXT NOT NULL,
    PRIMARY KEY (workspace_id, seq)
);
CREATE TABLE IF NOT EXISTS billing_events (
    id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id), processed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS billing_subscriptions (
    subscription_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id), plan TEXT NOT NULL,
    event_created BIGINT NOT NULL, active INTEGER NOT NULL
);
