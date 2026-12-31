ALTER TABLE characters ADD COLUMN popular_badge boolean NOT NULL DEFAULT false;
ALTER TABLE characters ADD COLUMN pinned boolean NOT NULL DEFAULT false;
CREATE INDEX editorial_queue ON characters(updated_at DESC,id DESC) WHERE visibility='public' AND status!='deleted';
CREATE INDEX character_audit ON admin_audit_logs(target,id DESC) WHERE action LIKE 'character.%';
