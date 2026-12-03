CREATE TABLE mts.registered_projects (
    project_id text PRIMARY KEY,
    title text NOT NULL,
    description text NOT NULL,
    base_repo text NOT NULL,
    base_commit_sha text NOT NULL CHECK (base_commit_sha ~ '^[0-9a-f]{40}$'),
    evaluation_dir text NOT NULL,
    allowed_paths text[] NOT NULL CHECK (cardinality(allowed_paths) > 0),
    acceptance text[] NOT NULL CHECK (cardinality(acceptance) > 0),
    evaluation_task text NOT NULL,
    materialization jsonb NOT NULL CHECK (jsonb_typeof(materialization) = 'object')
);

GRANT SELECT, INSERT, UPDATE ON mts.registered_projects TO mts_app;
GRANT INSERT ON mts.artifacts, mts.comments TO mts_app;
