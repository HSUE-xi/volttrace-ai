-- Fresh local database only. The HTTP process never receives owner or MQTT credentials.
\getenv secret_dir VT_SECRETS
BEGIN;
SELECT set_config('volttrace.secrets', :'secret_dir', true);
DO $$
BEGIN
    EXECUTE format('CREATE ROLE vt_api LOGIN PASSWORD %L',
                   trim(pg_read_file(current_setting('volttrace.secrets') || '/api.password')));
END $$;

CREATE TABLE auth_accounts (
    user_id text PRIMARY KEY REFERENCES users,
    service_site varchar(64) REFERENCES sites,
    salt bytea NOT NULL CHECK (octet_length(salt)=16),
    password_digest bytea NOT NULL CHECK (octet_length(password_digest)=64),
    enabled boolean NOT NULL DEFAULT true,
    failures integer NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 5),
    blocked_until timestamptz
);
CREATE TABLE auth_sessions (
    token_digest bytea PRIMARY KEY CHECK (octet_length(token_digest)=32),
    user_id text NOT NULL REFERENCES auth_accounts,
    site_id varchar(64) NOT NULL REFERENCES sites,
    member_role text NOT NULL CHECK (member_role IN ('resident','electrician','admin','service')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '30 minutes',
    revoked_at timestamptz
);
CREATE INDEX auth_sessions_by_user ON auth_sessions(user_id, expires_at);
GRANT USAGE ON SCHEMA public TO vt_api;
GRANT SELECT, UPDATE(failures,blocked_until) ON auth_accounts TO vt_api;
GRANT SELECT, INSERT(token_digest,user_id,site_id,member_role), UPDATE(revoked_at) ON auth_sessions TO vt_api;
GRANT SELECT ON site_members,events,drafts,draft_evidence,evidence,investigations,
    approvals,work_orders,audit_logs TO vt_api;
GRANT UPDATE(workflow_status) ON events TO vt_api;
GRANT INSERT ON approvals,work_orders,audit_logs TO vt_api;

-- Restrict business data even if a handler forgets a WHERE clause.
-- The API sets all three values transaction-locally after validating the session.
ALTER TABLE events ENABLE ROW LEVEL SECURITY;
CREATE POLICY ingest_events ON events TO vt_writer USING (true) WITH CHECK (true);
CREATE POLICY inspect_events ON events FOR SELECT TO vt_reader USING (true);
CREATE POLICY read_events ON events FOR SELECT TO vt_api
    USING (site_id=current_setting('vt.site',true));
CREATE POLICY decide_events ON events FOR UPDATE TO vt_api
    USING (site_id=current_setting('vt.site',true) AND current_setting('vt.role',true)='resident')
    WITH CHECK (site_id=current_setting('vt.site',true) AND workflow_status IN ('approved','rejected'));

ALTER TABLE approvals ENABLE ROW LEVEL SECURITY;
CREATE POLICY read_approvals ON approvals FOR SELECT TO vt_api
    USING (site_id=current_setting('vt.site',true));
CREATE POLICY write_approvals ON approvals FOR INSERT TO vt_api
    WITH CHECK (site_id=current_setting('vt.site',true) AND user_id=current_setting('vt.actor',true)
                AND current_setting('vt.role',true)='resident');

ALTER TABLE work_orders ENABLE ROW LEVEL SECURITY;
CREATE POLICY read_orders ON work_orders FOR SELECT TO vt_api
    USING (EXISTS (SELECT 1 FROM approvals a WHERE a.approval_id=work_orders.approval_id));
CREATE POLICY write_orders ON work_orders FOR INSERT TO vt_api
    WITH CHECK (EXISTS (SELECT 1 FROM approvals a WHERE a.approval_id=work_orders.approval_id
        AND a.user_id=current_setting('vt.actor',true) AND current_setting('vt.role',true)='resident'));

ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;
CREATE POLICY inspect_audit ON audit_logs FOR SELECT TO vt_reader USING (true);
CREATE POLICY ingest_audit ON audit_logs FOR INSERT TO vt_writer WITH CHECK (true);
CREATE POLICY append_audit ON audit_logs FOR INSERT TO vt_api
    WITH CHECK (EXISTS (SELECT 1 FROM events e WHERE e.event_id=audit_logs.event_id));

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['drafts','draft_evidence','evidence','investigations','audit_logs'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
        EXECUTE format('CREATE POLICY read_scoped ON %I FOR SELECT TO vt_api
            USING (EXISTS (SELECT 1 FROM events e WHERE e.event_id=%I.event_id))',t,t);
    END LOOP;
END $$;
COMMIT;
