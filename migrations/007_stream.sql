ALTER TABLE generation_jobs ADD COLUMN preview text NOT NULL DEFAULT '';
CREATE INDEX generation_recent ON generation_jobs(branch_id,created_at DESC);
CREATE INDEX media_moderation ON media_assets(id DESC) WHERE status='review';
CREATE INDEX media_purge ON media_assets(created_at) WHERE status='deleting';
