-- Probe only in the isolated demo database. Never persist probe records.
BEGIN;
INSERT INTO users(user_id, display_name) VALUES ('test-resident','resident'),('test-tech','electrician');
INSERT INTO site_members VALUES ('HOME-001','test-resident','resident'),('HOME-001','test-tech','electrician');
INSERT INTO events(event_id,site_id,asset_id,fault_type,condition_status,workflow_status)
VALUES ('test-event','HOME-001','CIR-002','demo','active','pending_approval');
INSERT INTO investigations(investigation_id,event_id,status) VALUES ('test-investigation','test-event','completed');
INSERT INTO drafts(event_id,draft_version,investigation_id,summary,sufficiency) VALUES
('test-event',1,'test-investigation','demo','low'),('test-event',2,'test-investigation','demo','medium');
DO $$
BEGIN
    BEGIN
        UPDATE events SET workflow_status='notified' WHERE event_id='test-event';
        RAISE EXCEPTION 'illegal workflow jump';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE events SET workflow_status='approved' WHERE event_id='test-event';
        RAISE EXCEPTION 'missing approval';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO approvals(approval_id,event_id,site_id,draft_version,user_id,decision)
        VALUES ('wrong','test-event','HOME-001',1,'test-tech','approve');
        RAISE EXCEPTION 'non-resident approved';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO approvals(approval_id,event_id,site_id,draft_version,user_id,decision)
        VALUES ('wrong','test-event','HOME-001',1,'test-resident','reject');
        RAISE EXCEPTION 'rejection without reason';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    INSERT INTO approvals(approval_id,event_id,site_id,draft_version,user_id,decision,reason)
    VALUES ('rejected','test-event','HOME-001',1,'test-resident','reject','missing evidence');
    BEGIN
        UPDATE events SET workflow_status='rejected' WHERE event_id='test-event';
        RAISE EXCEPTION 'stale decision';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO work_orders(work_order_id,approval_id,status) VALUES ('wo1','rejected','created');
        RAISE EXCEPTION 'order from rejection';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    INSERT INTO approvals(approval_id,event_id,site_id,draft_version,user_id,decision)
    VALUES ('approved','test-event','HOME-001',2,'test-resident','approve');
    UPDATE events SET workflow_status='approved' WHERE event_id='test-event';
    UPDATE events SET workflow_status='notifying' WHERE event_id='test-event';
    UPDATE events SET workflow_status='notified' WHERE event_id='test-event';
    UPDATE events SET condition_status='recovered' WHERE event_id='test-event';
    IF (SELECT workflow_status FROM events WHERE event_id='test-event') <> 'notified' THEN
        RAISE EXCEPTION 'recovery changed workflow';
    END IF;
    BEGIN
        UPDATE events SET condition_status='active' WHERE event_id='test-event';
        RAISE EXCEPTION 'reopened recovered event';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    UPDATE events SET workflow_status='closed' WHERE event_id='test-event';
    INSERT INTO work_orders(work_order_id,approval_id,status) VALUES ('wo2','approved','created');
    BEGIN
        INSERT INTO work_orders(work_order_id,approval_id,status) VALUES ('wo3','approved','created');
        RAISE EXCEPTION 'duplicate work order';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
END $$;
ROLLBACK;
