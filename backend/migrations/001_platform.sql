CREATE TABLE mts.tasks (
    task_id uuid PRIMARY KEY,
    project_id text NOT NULL,
    title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 200),
    description text NOT NULL CHECK (length(btrim(description)) BETWEEN 1 AND 10000),
    allowed_paths text[] NOT NULL CHECK (cardinality(allowed_paths) > 0),
    acceptance text[] NOT NULL CHECK (cardinality(acceptance) > 0),
    base_commit_sha text CHECK (base_commit_sha ~ '^([0-9a-f]{40}|[0-9a-f]{64})$'),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN
        ('queued', 'routing', 'running', 'validating', 'ready_for_review',
         'accepted', 'rejected', 'failed', 'cancelled')),
    cancel_requested_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX tasks_order ON mts.tasks (created_at DESC, task_id DESC);
CREATE INDEX tasks_status_order ON mts.tasks (status, created_at DESC, task_id DESC);
CREATE INDEX tasks_project_order ON mts.tasks (project_id, created_at DESC, task_id DESC);
CREATE INDEX tasks_queue ON mts.tasks (created_at, task_id) WHERE status = 'queued';

CREATE TABLE mts.runs (
    run_id uuid PRIMARY KEY,
    task_id uuid NOT NULL UNIQUE REFERENCES mts.tasks(task_id),
    role text CHECK (role IN ('analyst', 'engineer', 'ml_engineer')),
    status text NOT NULL CHECK (status IN
        ('routing', 'running', 'validating', 'ready_for_review', 'accepted',
         'rejected', 'failed', 'cancelled')),
    base_commit_sha text CHECK (base_commit_sha ~ '^([0-9a-f]{40}|[0-9a-f]{64})$'),
    candidate_sha256 text CHECK (candidate_sha256 ~ '^[0-9a-f]{64}$'),
    lease_token uuid,
    lease_expires_at timestamptz,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz CHECK (finished_at >= started_at),
    result jsonb CHECK (jsonb_typeof(result) = 'object'),
    next_seq bigint NOT NULL DEFAULT 0 CHECK (next_seq >= 0),
    CHECK (
        (finished_at IS NULL AND result IS NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL
         AND status IN ('routing', 'running', 'validating'))
        OR
        (finished_at IS NOT NULL AND result IS NOT NULL AND lease_token IS NULL AND lease_expires_at IS NULL
         AND status IN ('ready_for_review', 'accepted', 'rejected', 'failed', 'cancelled'))
    )
);
CREATE UNIQUE INDEX one_active_run ON mts.runs ((true)) WHERE finished_at IS NULL;

CREATE TABLE mts.events (
    run_id uuid NOT NULL REFERENCES mts.runs(run_id),
    seq bigint NOT NULL CHECK (seq > 0),
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    kind text NOT NULL CHECK (kind IN
        ('routed', 'plan', 'tool_started', 'tool_finished', 'model_usage',
         'gate', 'repair', 'status', 'error', 'artifact')),
    message text NOT NULL,
    data jsonb NOT NULL CHECK (jsonb_typeof(data) = 'object'),
    PRIMARY KEY (run_id, seq)
);

CREATE TABLE mts.artifacts (
    artifact_id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES mts.runs(run_id),
    name text NOT NULL CHECK (length(name) > 0),
    media_type text NOT NULL CHECK (media_type !~ '[[:cntrl:]]' AND length(media_type) > 0),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    content bytea NOT NULL CHECK (octet_length(content) = size_bytes),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (run_id, name)
);
CREATE INDEX artifacts_order ON mts.artifacts (run_id, created_at, artifact_id);

CREATE TABLE mts.comments (
    comment_id uuid PRIMARY KEY,
    task_id uuid NOT NULL REFERENCES mts.tasks(task_id),
    kind text NOT NULL CHECK (kind IN ('tracker', 'review')),
    body text NOT NULL CHECK (length(btrim(body)) > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (task_id, kind)
);

GRANT SELECT, INSERT, UPDATE ON mts.tasks, mts.runs TO mts_app;
GRANT SELECT, INSERT ON mts.events TO mts_app;
GRANT SELECT ON mts.artifacts, mts.comments TO mts_app;
