CREATE TABLE experiments (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE,
    run_id uuid NOT NULL REFERENCES runs(id),
    model jsonb NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE experiment_sessions (
    id uuid PRIMARY KEY,
    experiment_id uuid NOT NULL REFERENCES experiments(id),
    request_key text,
    assigned_sign text NOT NULL CHECK (assigned_sign IN ('new','old')),
    propensity double precision NOT NULL CHECK (propensity > 0 AND propensity <= 1),
    eligible boolean NOT NULL,
    actual_sign text CHECK (actual_sign IN ('new','old')),
    dwell_seconds double precision CHECK (dwell_seconds BETWEEN 1 AND 3600),
    long_dwell boolean,
    opened_by uuid NOT NULL REFERENCES users(id),
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    outcome_at timestamptz,
    CONSTRAINT session_request_key UNIQUE (experiment_id, request_key),
    CHECK (closed_at IS NULL OR closed_at >= opened_at),
    CHECK ((dwell_seconds IS NULL) = (long_dwell IS NULL))
);
-- The shared new sign has at most one holder per experiment until that session closes.
CREATE UNIQUE INDEX experiment_new_sign_holder ON experiment_sessions (experiment_id)
    WHERE assigned_sign = 'new' AND closed_at IS NULL;
CREATE INDEX experiment_sessions_opened ON experiment_sessions (experiment_id, opened_at, id);
