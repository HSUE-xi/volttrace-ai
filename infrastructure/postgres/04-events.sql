BEGIN;
-- Preserve the original tables. The progress row serializes each asset and rule.
CREATE TABLE rule_progress (
    site_id varchar(64),
    asset_id varchar(64),
    fault_type text,
    last_at timestamptz,
    candidate_at timestamptz,
    parameters text,
    PRIMARY KEY (site_id,asset_id,fault_type),
    FOREIGN KEY (site_id,asset_id) REFERENCES assets
);
ALTER TABLE events
    ALTER COLUMN workflow_status SET DEFAULT 'detected',
    ADD COLUMN started_at timestamptz,
    ADD COLUMN last_at timestamptz,
    ADD COLUMN recovered_at timestamptz,
    ADD COLUMN peak_value double precision,
    ADD COLUMN observation_count integer NOT NULL DEFAULT 0,
    ADD COLUMN rule_snapshot jsonb,
    ADD COLUMN trigger_message_id uuid,
    ADD COLUMN last_message_id uuid,
    ADD FOREIGN KEY (site_id,asset_id,trigger_message_id) REFERENCES telemetry(site_id,asset_id,message_id),
    ADD FOREIGN KEY (site_id,asset_id,last_message_id) REFERENCES telemetry(site_id,asset_id,message_id);
CREATE INDEX events_by_site ON events(site_id,opened_at DESC,event_id DESC);
CREATE INDEX event_audit ON audit_logs(event_id,log_id);

CREATE FUNCTION guard_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.condition_status='recovered' AND NEW.condition_status <> 'recovered' THEN
        RAISE EXCEPTION 'Recovered events cannot be reopened' USING ERRCODE='23514';
    END IF;
    IF NEW.workflow_status <> OLD.workflow_status AND NOT (CASE OLD.workflow_status
        WHEN 'detected' THEN NEW.workflow_status IN ('analyzing','review_required')
        WHEN 'analyzing' THEN NEW.workflow_status IN ('investigating','review_required','failed')
        WHEN 'investigating' THEN NEW.workflow_status IN ('pending_approval','review_required','failed')
        WHEN 'review_required' THEN NEW.workflow_status IN ('investigating','pending_approval','closed')
        WHEN 'pending_approval' THEN NEW.workflow_status IN ('approved','rejected')
        WHEN 'approved' THEN NEW.workflow_status='notifying'
        WHEN 'notifying' THEN NEW.workflow_status IN ('notified','failed')
        WHEN 'failed' THEN NEW.workflow_status IN ('review_required','analyzing','notifying')
        WHEN 'rejected' THEN NEW.workflow_status IN ('investigating','closed')
        WHEN 'notified' THEN NEW.workflow_status='closed'
        ELSE false END) THEN
        RAISE EXCEPTION 'Invalid workflow transition' USING ERRCODE='23514';
    END IF;
    IF NEW.workflow_status <> OLD.workflow_status
       AND NEW.workflow_status IN ('approved','rejected','notifying') THEN
      IF NOT EXISTS (
        SELECT 1 FROM approvals a WHERE a.event_id=NEW.event_id
        AND a.draft_version=(SELECT max(draft_version) FROM drafts WHERE event_id=NEW.event_id)
        AND a.decision=CASE WHEN NEW.workflow_status='rejected' THEN 'reject' ELSE 'approve' END
    ) THEN
        RAISE EXCEPTION 'Missing matching decision' USING ERRCODE='23514';
      END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER guard_event BEFORE UPDATE OF workflow_status,condition_status ON events
FOR EACH ROW EXECUTE FUNCTION guard_event();

CREATE FUNCTION log_event_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' OR NEW.condition_status IS DISTINCT FROM OLD.condition_status THEN
        INSERT INTO audit_logs(event_id,actor,action) VALUES
        (NEW.event_id,current_user,'condition:' || NEW.condition_status);
    END IF;
    IF TG_OP='INSERT' OR NEW.workflow_status IS DISTINCT FROM OLD.workflow_status THEN
        INSERT INTO audit_logs(event_id,actor,action) VALUES
        (NEW.event_id,current_user,'workflow:' || NEW.workflow_status);
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER event_changes AFTER INSERT OR UPDATE OF condition_status,workflow_status ON events
FOR EACH ROW EXECUTE FUNCTION log_event_change();

GRANT SELECT ON assets,events TO vt_writer;
GRANT SELECT,INSERT,UPDATE ON rule_progress TO vt_writer;
GRANT INSERT (event_id,site_id,asset_id,fault_type,condition_status,opened_at,
    started_at,last_at,peak_value,observation_count,rule_snapshot,trigger_message_id,last_message_id),
    UPDATE (condition_status,last_at,recovered_at,peak_value,observation_count,last_message_id)
    ON events TO vt_writer;
GRANT INSERT ON audit_logs TO vt_writer;
GRANT SELECT ON events,audit_logs TO vt_reader;
COMMIT;
