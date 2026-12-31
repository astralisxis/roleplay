ALTER TABLE memory_jobs ADD COLUMN retry_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX memory_due ON memory_jobs(retry_at,source_id) WHERE status IN ('pending','running');
ALTER TABLE memories ADD COLUMN fact_key text;
CREATE UNIQUE INDEX memory_revision ON memories(branch_id,source_id,fact_key) WHERE fact_key IS NOT NULL;
CREATE VIEW current_memories AS
 SELECT DISTINCT ON (branch_id, fact_key, CASE WHEN fact_key IS NULL THEN id END) *
 FROM memories ORDER BY branch_id, fact_key, CASE WHEN fact_key IS NULL THEN id END, source_id DESC NULLS LAST, id DESC;
