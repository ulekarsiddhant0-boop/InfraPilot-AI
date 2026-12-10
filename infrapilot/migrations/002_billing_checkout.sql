CREATE TABLE IF NOT EXISTS billing_checkouts (
    workspace_id TEXT PRIMARY KEY REFERENCES workspaces(id), plan TEXT NOT NULL,
    nonce TEXT NOT NULL, expires BIGINT NOT NULL
);
ALTER TABLE billing_subscriptions ADD COLUMN customer_id TEXT;
