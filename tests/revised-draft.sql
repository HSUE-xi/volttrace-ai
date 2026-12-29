BEGIN;
DO $$
DECLARE target text;
BEGIN
    SELECT event_id INTO STRICT target FROM events
        WHERE site_id='HOME-001' AND workflow_status='rejected';
    IF (SELECT count(*) FROM approvals) <> 1 OR EXISTS (SELECT FROM work_orders) THEN
        RAISE EXCEPTION 'Unexpected side effects after rejection';
    END IF;
    IF (SELECT count(*) FROM drafts WHERE event_id=target) <> 1 OR
       (SELECT count(*) FROM investigations WHERE event_id=target) <> 1 THEN
        RAISE EXCEPTION 'Expected one investigation and one rejected draft before revision';
    END IF;
END $$;
COMMIT;
