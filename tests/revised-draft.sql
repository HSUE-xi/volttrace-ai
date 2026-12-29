BEGIN;
DO $$
DECLARE target text;
BEGIN
    SELECT event_id INTO STRICT target FROM events
        WHERE site_id='HOME-001' AND workflow_status='rejected';
    IF (SELECT count(*) FROM approvals) <> 1 OR EXISTS (SELECT FROM work_orders) THEN
        RAISE EXCEPTION 'Unexpected side effects after rejection';
    END IF;
    UPDATE events SET workflow_status='investigating' WHERE event_id=target;
    INSERT INTO investigations(investigation_id,event_id,status)
        VALUES ('check2',target,'completed');
    INSERT INTO evidence SELECT 'proof2','check2',target,t.site_id,t.asset_id,
        'telemetry',message_id::text,message_id,observed_at,'Second observation'
        FROM telemetry t JOIN events e ON e.last_message_id=t.message_id WHERE e.event_id=target;
    INSERT INTO drafts(event_id,draft_version,investigation_id,summary,sufficiency)
        VALUES (target,2,'check2','Simulated draft v2','high');
    INSERT INTO draft_evidence VALUES (target,2,'check2','proof2','supports');
    UPDATE events SET workflow_status='pending_approval' WHERE event_id=target;
END $$;
COMMIT;
