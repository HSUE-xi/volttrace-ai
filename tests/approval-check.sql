BEGIN;
DO $$
BEGIN
    IF (SELECT count(*) FROM investigations) <> 5
       OR (SELECT count(*) FROM tool_calls) <> 2
       OR (SELECT count(*) FROM evidence) <> 3
       OR (SELECT count(*) FROM drafts) <> 3
       OR (SELECT count(*) FROM draft_evidence) <> 3
       OR (SELECT count(*) FROM draft_evidence WHERE relation='conflicts') <> 1
       OR (SELECT count(*) FROM audit_logs WHERE actor='agent' AND action LIKE 'draft:%') <> 2
       OR (SELECT count(*) FROM approvals) <> 2
       OR (SELECT count(*) FROM approvals WHERE user_id='alice' AND site_id='HOME-001') <> 2
       OR (SELECT count(*) FROM work_orders) <> 1
       OR (SELECT count(*) FROM audit_logs WHERE actor='alice'
           AND action IN ('decision:reject:v1','decision:approve:v2')) <> 2
       OR EXISTS (SELECT FROM events WHERE site_id='HOME-002' AND workflow_status <> 'pending_approval')
    THEN RAISE EXCEPTION 'Decision, audit or order mismatch'; END IF;
END $$;
-- Only synthetic fixtures in this isolated project.
UPDATE auth_sessions SET expires_at=now()-interval '1 minute' WHERE user_id='alice';
UPDATE auth_accounts SET enabled=false WHERE user_id='tech';
UPDATE site_members SET member_role='electrician' WHERE site_id='HOME-001' AND user_id='bob';
SET LOCAL ROLE vt_api;
DO $$
BEGIN
    IF EXISTS (SELECT FROM events) OR EXISTS (SELECT FROM work_orders)
       OR has_table_privilege('vt_api','telemetry','INSERT')
       OR has_column_privilege('vt_api','telemetry','payload','SELECT')
       OR has_table_privilege('vt_api','evidence','UPDATE')
       OR has_table_privilege('vt_api','drafts','DELETE')
       OR has_table_privilege('vt_writer','approvals','INSERT')
    THEN RAISE EXCEPTION 'Unscoped access or invalid grant'; END IF;
    PERFORM set_config('vt.site','HOME-002',true);
    IF (SELECT count(*) FROM events) <> 1 OR (SELECT count(*) FROM drafts) <> 1
       OR EXISTS (SELECT FROM drafts WHERE event_id <> 'foreign-event')
       OR EXISTS (SELECT FROM approvals) OR EXISTS (SELECT FROM work_orders)
       OR EXISTS (SELECT FROM draft_evidence) OR EXISTS (SELECT FROM tool_calls)
       OR EXISTS (SELECT message_id FROM telemetry)
       OR EXISTS (SELECT FROM evidence) OR EXISTS (SELECT FROM investigations WHERE event_id <> 'foreign-event')
       OR EXISTS (SELECT FROM audit_logs WHERE event_id <> 'foreign-event')
    THEN RAISE EXCEPTION 'Row isolation failed'; END IF;
END $$;
COMMIT;
