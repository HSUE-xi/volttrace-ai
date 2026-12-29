-- For an empty VoltTrace database only. Apply atomically with ON_ERROR_STOP.
BEGIN;
CREATE TABLE users (
    user_id text PRIMARY KEY,
    display_name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE sites (
    site_id varchar(64) PRIMARY KEY,
    name text NOT NULL
);
CREATE TABLE site_members (
    site_id varchar(64) REFERENCES sites,
    user_id text REFERENCES users,
    member_role text NOT NULL CHECK (member_role IN ('resident','electrician','admin')),
    PRIMARY KEY (site_id,user_id),
    UNIQUE (site_id,user_id,member_role)
);
CREATE TABLE assets (
    site_id varchar(64) REFERENCES sites,
    asset_id varchar(64),
    name text NOT NULL,
    rated_current_a numeric CHECK (rated_current_a > 0),
    PRIMARY KEY (site_id,asset_id)
);
CREATE TABLE appliances (
    appliance_id text PRIMARY KEY,
    site_id varchar(64) NOT NULL,
    asset_id varchar(64) NOT NULL,
    name text NOT NULL,
    FOREIGN KEY (site_id,asset_id) REFERENCES assets
);
CREATE TABLE telemetry (
    message_id uuid PRIMARY KEY,
    site_id varchar(64) NOT NULL,
    asset_id varchar(64) NOT NULL,
    observed_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    payload jsonb NOT NULL,
    FOREIGN KEY (site_id,asset_id) REFERENCES assets,
    UNIQUE (site_id,asset_id,message_id),
    CHECK ((payload->>'message_id' = message_id::text
        AND payload->>'site_id' = site_id AND payload->>'asset_id' = asset_id
        AND (payload->>'timestamp')::timestamptz = observed_at
        AND jsonb_typeof(payload->'measurements') = 'object') IS TRUE)
);
CREATE INDEX ix_asset_history ON telemetry(site_id,asset_id,observed_at DESC,message_id DESC);
CREATE TABLE waveforms (
    waveform_id text PRIMARY KEY,
    message_id uuid NOT NULL REFERENCES telemetry,
    storage_key text UNIQUE NOT NULL,
    sample_rate_hz integer NOT NULL CHECK (sample_rate_hz > 0),
    duration_ms integer NOT NULL CHECK (duration_ms > 0)
);
CREATE TABLE predictions (
    prediction_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    waveform_id text NOT NULL REFERENCES waveforms,
    model_name text NOT NULL,
    model_version text NOT NULL,
    predictions jsonb NOT NULL CHECK (jsonb_typeof(predictions) = 'object'),
    data_quality text NOT NULL CHECK (data_quality IN ('valid','degraded')),
    inference_time_ms numeric NOT NULL CHECK (inference_time_ms >= 0)
);
CREATE TABLE events (
    event_id text PRIMARY KEY,
    site_id varchar(64) NOT NULL,
    asset_id varchar(64) NOT NULL,
    fault_type text NOT NULL,
    condition_status text NOT NULL CHECK (condition_status IN ('active','recovered')),
    workflow_status text NOT NULL CHECK (workflow_status IN ('detected','analyzing','investigating',
        'review_required','pending_approval','approved','rejected','notifying','notified','failed','closed')),
    opened_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (site_id,event_id),
    UNIQUE (site_id,asset_id,event_id),
    FOREIGN KEY (site_id,asset_id) REFERENCES assets
);
CREATE UNIQUE INDEX one_active_fault ON events(site_id,asset_id,fault_type)
    WHERE condition_status='active';
CREATE TABLE investigations (
    investigation_id text PRIMARY KEY,
    event_id text NOT NULL REFERENCES events,
    status text NOT NULL CHECK (status IN ('running','completed','failed','review_required')),
    started_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (event_id,investigation_id)
);
CREATE TABLE tool_calls (
    call_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    investigation_id text NOT NULL REFERENCES investigations,
    tool_name text NOT NULL,
    success boolean NOT NULL,
    duration_ms integer NOT NULL CHECK (duration_ms >= 0),
    called_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE evidence (
    evidence_id text PRIMARY KEY,
    investigation_id text NOT NULL,
    event_id text NOT NULL,
    site_id varchar(64) NOT NULL,
    asset_id varchar(64) NOT NULL,
    source_type text NOT NULL,
    source_id text NOT NULL,
    message_id uuid,
    observed_at timestamptz NOT NULL,
    observation text NOT NULL,
    UNIQUE (investigation_id,evidence_id),
    FOREIGN KEY (event_id,investigation_id) REFERENCES investigations(event_id,investigation_id),
    FOREIGN KEY (site_id,asset_id,event_id) REFERENCES events(site_id,asset_id,event_id),
    FOREIGN KEY (site_id,asset_id,message_id) REFERENCES telemetry(site_id,asset_id,message_id),
    CHECK (source_type <> 'telemetry' OR (message_id IS NOT NULL AND source_id=message_id::text))
);
CREATE TABLE drafts (
    event_id text,
    draft_version integer CHECK (draft_version > 0),
    investigation_id text NOT NULL,
    summary text NOT NULL,
    missing text[] NOT NULL DEFAULT '{}',
    sufficiency text NOT NULL CHECK (sufficiency IN ('high','medium','low','unknown')),
    PRIMARY KEY (event_id,draft_version),
    UNIQUE (event_id,draft_version,investigation_id),
    FOREIGN KEY (event_id,investigation_id) REFERENCES investigations(event_id,investigation_id)
);
CREATE TABLE draft_evidence (
    event_id text,
    draft_version integer,
    investigation_id text NOT NULL,
    evidence_id text,
    relation text NOT NULL CHECK (relation IN ('supports','conflicts')),
    PRIMARY KEY (event_id,draft_version,evidence_id),
    FOREIGN KEY (event_id,draft_version,investigation_id)
        REFERENCES drafts(event_id,draft_version,investigation_id),
    FOREIGN KEY (investigation_id,evidence_id) REFERENCES evidence(investigation_id,evidence_id)
);
CREATE TABLE approvals (
    approval_id text PRIMARY KEY,
    event_id text NOT NULL,
    site_id varchar(64) NOT NULL,
    draft_version integer NOT NULL,
    user_id text NOT NULL,
    member_role text NOT NULL DEFAULT 'resident' CHECK (member_role='resident'),
    decision text NOT NULL CHECK (decision IN ('approve','reject')),
    reason text,
    decided_at timestamptz NOT NULL DEFAULT now(),
    CHECK (decision <> 'reject' OR (reason IS NOT NULL AND btrim(reason) <> '')),
    UNIQUE (event_id,draft_version),
    UNIQUE (approval_id,decision),
    FOREIGN KEY (site_id,event_id) REFERENCES events(site_id,event_id),
    FOREIGN KEY (event_id,draft_version) REFERENCES drafts,
    FOREIGN KEY (site_id,user_id,member_role) REFERENCES site_members(site_id,user_id,member_role)
);
CREATE TABLE work_orders (
    work_order_id text PRIMARY KEY,
    approval_id text UNIQUE NOT NULL,
    decision text NOT NULL DEFAULT 'approve' CHECK (decision='approve'),
    status text NOT NULL CHECK (status IN ('created','accepted','in_progress','completed','closed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (approval_id,decision) REFERENCES approvals(approval_id,decision)
);
CREATE TABLE audit_logs (
    log_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id text NOT NULL REFERENCES events,
    actor text NOT NULL,
    action text NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE jobs (
    job_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id text NOT NULL REFERENCES events,
    job_type text NOT NULL,
    dedup_key text NOT NULL UNIQUE,
    status text NOT NULL CHECK (status IN ('queued','running','done','failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz
);
CREATE INDEX ix_ready_jobs ON jobs(available_at) WHERE status='queued';
COMMIT;
