BEGIN;
INSERT INTO sites VALUES ('HOME-001','示範住宅');
INSERT INTO assets(site_id,asset_id,name) VALUES
('HOME-001','CIR-001','客廳'),('HOME-001','CIR-002','廚房'),
('HOME-001','CIR-003','浴室'),('HOME-001','CIR-004','臥室'),
('HOME-001','CIR-005','陽台'),('HOME-001','CIR-006','書房');
-- Synthetic circuit ratings for test data only.
UPDATE assets SET rated_current_a=20 WHERE site_id='HOME-001' AND rated_current_a IS NULL;
COMMIT;
