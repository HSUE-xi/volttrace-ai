-- Stand-in for a completed investigation on the actual MQTT-triggered event.
BEGIN;
INSERT INTO events(event_id,site_id,asset_id,fault_type,condition_status)
VALUES ('foreign-event','HOME-002','CIR-003','overload','active');
-- A pending version without supporting evidence must never authorize an order.
UPDATE events SET workflow_status='review_required' WHERE event_id='foreign-event';
INSERT INTO investigations(investigation_id,event_id,status)
    VALUES ('incomplete','foreign-event','completed');
INSERT INTO drafts(event_id,draft_version,investigation_id,summary,sufficiency)
    VALUES ('foreign-event',1,'incomplete','Missing support','unknown');
UPDATE events SET workflow_status='pending_approval' WHERE event_id='foreign-event';

DO $$
DECLARE ev events%ROWTYPE;
BEGIN
    SELECT * INTO STRICT ev FROM events
        WHERE site_id='HOME-001' AND asset_id='CIR-003' AND condition_status='active';
    UPDATE events SET workflow_status='analyzing' WHERE event_id=ev.event_id;
    UPDATE events SET workflow_status='investigating' WHERE event_id=ev.event_id;
    INSERT INTO investigations(investigation_id,event_id,status)
        VALUES ('check1',ev.event_id,'completed');
    INSERT INTO evidence SELECT 'proof1','check1',ev.event_id,t.site_id,t.asset_id,
        'telemetry',message_id::text,message_id,observed_at,'Synthetic observation'
        FROM telemetry t WHERE message_id=ev.trigger_message_id;
    INSERT INTO drafts(event_id,draft_version,investigation_id,summary,sufficiency)
        VALUES (ev.event_id,1,'check1','Simulated draft v1','medium');
    INSERT INTO draft_evidence VALUES (ev.event_id,1,'check1','proof1','supports');
    UPDATE events SET workflow_status='pending_approval' WHERE event_id=ev.event_id;
END $$;
COMMIT;
