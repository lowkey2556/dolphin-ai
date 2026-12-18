-- Person A tables: users, audit log, documents, chunks. Idempotent.

CREATE TABLE IF NOT EXISTS users (
    id            serial PRIMARY KEY,
    username      text UNIQUE NOT NULL,
    password_hash text NOT NULL,
    roles         text[] NOT NULL DEFAULT '{}',
    active        boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- Append-only audit log with a hash chain: each row's hash covers the
-- previous row's hash, so a changed or removed row breaks the chain.
CREATE TABLE IF NOT EXISTS audit_log (
    id          bigserial PRIMARY KEY,
    action      text NOT NULL,      -- build, edit, approve, reject, publish, run_step, login, pin_set, role_change
    run_id      text,               -- NULL for events outside a run
    user_id     text NOT NULL,
    agent_id    text NOT NULL,
    step        text NOT NULL,
    payload     jsonb NOT NULL,
    at          timestamptz NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    prev_hash   text NOT NULL,
    hash        text NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS audit_log_run ON audit_log (run_id);
CREATE INDEX IF NOT EXISTS audit_log_action ON audit_log (action);

CREATE OR REPLACE FUNCTION audit_log_no_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only (% refused)', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log;
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_no_change();
DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log;
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_no_change();

CREATE TABLE IF NOT EXISTS documents (
    doc_id      text PRIMARY KEY,
    title       text NOT NULL,
    tags        text[] NOT NULL DEFAULT '{}',
    revision    text,
    source_path text NOT NULL,
    sha256      text NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now()
);

-- chunks.id is also the FAISS vector id (IndexIDMap).
CREATE TABLE IF NOT EXISTS chunks (
    id       bigserial PRIMARY KEY,
    doc_id   text NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    section  text NOT NULL,            -- e.g. "4.2"
    heading  text NOT NULL,            -- e.g. "4 How to test"
    page     int,
    text     text NOT NULL,
    tags     text[] NOT NULL DEFAULT '{}',
    tsv      tsvector GENERATED ALWAYS AS (to_tsvector('english', heading || ' ' || text)) STORED
);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_tags ON chunks USING gin (tags);

-- Saved agents (built or edited configs). Status lives inside config.
-- version goes up on every change, so an approval names the exact version reviewed.
CREATE TABLE IF NOT EXISTS agents (
    id         text PRIMARY KEY,
    config     jsonb NOT NULL,
    version    int NOT NULL DEFAULT 1,
    edited_by  text NOT NULL,           -- last editor: may not approve their own change
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Private snapshot for each run, including its original agent configuration.
CREATE TABLE IF NOT EXISTS run_checkpoints (
    run_id text PRIMARY KEY,
    state jsonb NOT NULL
);

-- Second factor for senior roles (officer, master, admin): a personal PIN,
-- stored as a scrypt hash like the password. Checked locally, so it works
-- with no network. Wrong tries count up; too many lock the PIN for a while.
ALTER TABLE users ADD COLUMN IF NOT EXISTS pin_hash         text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS pin_failures     int NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS pin_locked_until timestamptz;

-- Approval log: every approval, rejection, escalation acknowledgement and
-- role change, with who, when, from where and how they confirmed it.
-- Append-only, like audit_log.
CREATE TABLE IF NOT EXISTS approval_log (
    id             bigserial PRIMARY KEY,
    action         text NOT NULL,      -- agent_approve, agent_reject, permit_approve, permit_reject,
                                       -- escalation_ack, role_change, pin_reset
    target         text NOT NULL,      -- agent id, run id or username
    detail         jsonb NOT NULL DEFAULT '{}',
    user_id        text NOT NULL,
    username       text NOT NULL,
    roles          text[] NOT NULL,
    factor         text NOT NULL,      -- how they confirmed: pin (card later)
    ip             text,               -- address the API saw
    forwarded_for  text,               -- X-Forwarded-For as received (set by the web proxy)
    device_id      text,               -- X-Device-Id header, as the client reports it
    user_agent     text,
    at             timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS approval_log_action ON approval_log (action);
CREATE INDEX IF NOT EXISTS approval_log_target ON approval_log (target);

DROP TRIGGER IF EXISTS approval_log_append_only ON approval_log;
CREATE TRIGGER approval_log_append_only BEFORE UPDATE OR DELETE ON approval_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_no_change();
DROP TRIGGER IF EXISTS approval_log_no_truncate ON approval_log;
CREATE TRIGGER approval_log_no_truncate BEFORE TRUNCATE ON approval_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_no_change();
