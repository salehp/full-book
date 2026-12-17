-- Full Book tables and grants. Run as fullbook_owner.
-- Every statement is safe to run again, so `fullbook.stores.migrate` runs this
-- file on every start. infra/postgres/init/02_schema.sql holds the same
-- statements for the first start of the database; a test keeps the two equal.

CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    plan_id       TEXT,
    household_id  TEXT,
    status        TEXT NOT NULL,
    mode          TEXT NOT NULL,
    started_at    TIMESTAMPTZ NOT NULL,
    finished_at   TIMESTAMPTZ,
    started_by    TEXT
);
-- For a database made before the column existed.
ALTER TABLE runs ADD COLUMN IF NOT EXISTS started_by TEXT;
CREATE INDEX IF NOT EXISTS runs_household_idx ON runs (household_id);
CREATE INDEX IF NOT EXISTS runs_plan_idx ON runs (plan_id);

-- One row for each plan. `doc` is the whole Plan; the columns exist for queries.
CREATE TABLE IF NOT EXISTS plans (
    plan_id       TEXT PRIMARY KEY,
    household_id  TEXT NOT NULL,
    run_id        TEXT NOT NULL,
    version       INTEGER NOT NULL,
    status        TEXT NOT NULL,
    lane          TEXT NOT NULL,
    score         DOUBLE PRECISION,
    created_at    TIMESTAMPTZ NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL,
    doc           JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS plans_household_idx ON plans (household_id);
CREATE INDEX IF NOT EXISTS plans_status_idx ON plans (status);
CREATE INDEX IF NOT EXISTS plans_run_idx ON plans (run_id);

CREATE TABLE IF NOT EXISTS insights (
    insight_id    TEXT PRIMARY KEY,
    household_id  TEXT NOT NULL,
    kind          TEXT NOT NULL,
    score         DOUBLE PRECISION NOT NULL,
    plan_id       TEXT,
    created_at    TIMESTAMPTZ NOT NULL,
    doc           JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS insights_household_idx ON insights (household_id);

-- One decision for each plan. A second insert for the same plan changes nothing,
-- so a graph that resumes twice still leaves one approval.
CREATE TABLE IF NOT EXISTS approvals (
    approval_id   TEXT PRIMARY KEY,
    plan_id       TEXT NOT NULL UNIQUE,
    version       INTEGER NOT NULL,
    decision      TEXT NOT NULL,
    approver_id   TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL,
    doc           JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS ask_answers (
    answer_id     TEXT PRIMARY KEY,
    thread_id     TEXT NOT NULL,
    run_id        TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL,
    doc           JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS ask_answers_thread_idx ON ask_answers (thread_id, created_at);

-- The evidence registry: every fact a gateway returned during a run.
-- A plan statement may only cite a ref that is in here for its own run.
-- Rows are inserted and never changed: the app role may not update them.
CREATE TABLE IF NOT EXISTS evidence (
    run_id        TEXT NOT NULL,
    ref           TEXT NOT NULL,
    doc           JSONB NOT NULL,
    recorded_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, ref)
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts            TIMESTAMPTZ NOT NULL DEFAULT now(),
    run_id        TEXT NOT NULL,
    plan_id       TEXT,
    household_id  TEXT,
    actor         TEXT NOT NULL,
    user_id       TEXT,
    kind          TEXT NOT NULL,
    title         TEXT NOT NULL,
    payload       JSONB NOT NULL DEFAULT '{}'::jsonb,
    duration_ms   INTEGER,
    tokens_in     INTEGER,
    tokens_out    INTEGER,
    cost_usd      DOUBLE PRECISION
);
-- The person a row belongs to. For a database made before the column existed.
ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS user_id TEXT;
CREATE INDEX IF NOT EXISTS audit_events_user_idx ON audit_events (user_id, event_id);
CREATE INDEX IF NOT EXISTS audit_events_run_idx ON audit_events (run_id, event_id);
CREATE INDEX IF NOT EXISTS audit_events_plan_idx ON audit_events (plan_id, event_id);
CREATE INDEX IF NOT EXISTS audit_events_kind_idx ON audit_events (kind);

-- Audit rows cannot be changed or removed by any role, the owner included.
-- The demo reset drops and recreates the table; it never edits it in place.
CREATE OR REPLACE FUNCTION audit_events_are_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$;

CREATE OR REPLACE TRIGGER audit_events_no_change
    BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_events_are_append_only();

CREATE OR REPLACE TRIGGER audit_events_no_truncate
    BEFORE TRUNCATE ON audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION audit_events_are_append_only();

-- What the app role may do.
GRANT USAGE ON SCHEMA public TO fullbook_app;
GRANT SELECT, INSERT, UPDATE ON runs, plans, insights, ask_answers TO fullbook_app;
GRANT SELECT, INSERT ON approvals TO fullbook_app;

-- The evidence registry: insert and read, nothing else. The REVOKE is for a
-- database that was made when the app role could still update it.
REVOKE ALL ON evidence FROM fullbook_app;
GRANT SELECT, INSERT ON evidence TO fullbook_app;

-- The audit log: insert and read, nothing else.
REVOKE ALL ON audit_events FROM fullbook_app;
GRANT SELECT, INSERT ON audit_events TO fullbook_app;
