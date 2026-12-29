-- Additive access for the isolated development database only.
BEGIN;
CREATE UNIQUE INDEX one_running_investigation ON investigations(event_id) WHERE status='running';
CREATE INDEX investigations_by_event ON investigations(event_id,started_at DESC);
CREATE INDEX tools_by_investigation ON tool_calls(investigation_id,call_id);
CREATE INDEX evidence_by_event ON evidence(event_id,observed_at,evidence_id);

-- Existing resident decisions remain separate from service workflow transitions.
CREATE POLICY investigate_events ON events FOR UPDATE TO vt_api
    USING (site_id=current_setting('vt.site',true) AND current_setting('vt.role',true)='service')
    WITH CHECK (site_id=current_setting('vt.site',true) AND current_setting('vt.role',true)='service'
        AND workflow_status IN ('analyzing','investigating','pending_approval','failed','review_required'));

GRANT INSERT(investigation_id,event_id,status), UPDATE(status) ON investigations TO vt_api;
GRANT INSERT ON evidence,drafts,draft_evidence TO vt_api;
GRANT SELECT, INSERT(investigation_id,tool_name,success,duration_ms) ON tool_calls TO vt_api;

CREATE POLICY start_investigation ON investigations FOR INSERT TO vt_api
    WITH CHECK (current_setting('vt.role',true)='service' AND status='running'
        AND EXISTS (SELECT FROM events e WHERE e.event_id=investigations.event_id));
CREATE POLICY finish_investigation ON investigations FOR UPDATE TO vt_api
    USING (current_setting('vt.role',true)='service' AND status='running'
        AND EXISTS (SELECT FROM events e WHERE e.event_id=investigations.event_id))
    WITH CHECK (status IN ('completed','failed','review_required'));

ALTER TABLE tool_calls ENABLE ROW LEVEL SECURITY;
CREATE POLICY read_tools ON tool_calls FOR SELECT TO vt_api
    USING (EXISTS (SELECT FROM investigations i WHERE i.investigation_id=tool_calls.investigation_id));
CREATE POLICY record_tools ON tool_calls FOR INSERT TO vt_api
    WITH CHECK (current_setting('vt.role',true)='service' AND EXISTS (
        SELECT FROM investigations i WHERE i.investigation_id=tool_calls.investigation_id
        AND i.status='running'));

-- Only metadata needed to verify provenance. No payload access for the HTTP role.
ALTER TABLE telemetry ENABLE ROW LEVEL SECURITY;
CREATE POLICY receive_telemetry ON telemetry TO vt_writer USING (true) WITH CHECK (true);
CREATE POLICY verify_telemetry ON telemetry FOR SELECT TO vt_reader USING (true);
GRANT SELECT(site_id,asset_id,message_id,observed_at) ON telemetry TO vt_api;
CREATE POLICY source_telemetry ON telemetry FOR SELECT TO vt_api
    USING (site_id=current_setting('vt.site',true) AND current_setting('vt.role',true)='service');

CREATE POLICY record_evidence ON evidence FOR INSERT TO vt_api
    WITH CHECK (current_setting('vt.role',true)='service' AND site_id=current_setting('vt.site',true)
        AND source_type='telemetry' AND EXISTS (
            SELECT FROM investigations i WHERE i.investigation_id=evidence.investigation_id
            AND i.event_id=evidence.event_id AND i.status='running')
        AND EXISTS (SELECT FROM telemetry t WHERE t.message_id=evidence.message_id
            AND t.site_id=evidence.site_id AND t.asset_id=evidence.asset_id
            AND t.observed_at=evidence.observed_at));

CREATE POLICY submit_draft ON drafts FOR INSERT TO vt_api
    WITH CHECK (current_setting('vt.role',true)='service' AND EXISTS (
        SELECT FROM investigations i WHERE i.investigation_id=drafts.investigation_id
        AND i.event_id=drafts.event_id AND i.status='completed'));
CREATE POLICY cite_evidence ON draft_evidence FOR INSERT TO vt_api
    WITH CHECK (current_setting('vt.role',true)='service' AND EXISTS (
        SELECT FROM drafts d WHERE d.event_id=draft_evidence.event_id
        AND d.draft_version=draft_evidence.draft_version
        AND d.investigation_id=draft_evidence.investigation_id));
COMMIT;
