-- Deliberately incomplete control case in the second home only.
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

COMMIT;
