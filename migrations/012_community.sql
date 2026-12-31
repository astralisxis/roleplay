CREATE TABLE published_stories(
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id bigint NOT NULL REFERENCES users,
    branch_id bigint NOT NULL REFERENCES story_branches ON DELETE CASCADE,
    title text NOT NULL,
    excerpts jsonb NOT NULL,
    status text NOT NULL DEFAULT 'review' CHECK(status IN ('review','published','hidden','rejected')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX publisher_stories ON published_stories(user_id,created_at DESC);
CREATE INDEX notifications_owner ON notifications(user_id,id DESC);
CREATE INDEX user_messages_by_time ON messages(created_at) WHERE role='user';
CREATE FUNCTION withdraw_stories() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM published_stories WHERE branch_id=OLD.branch_id AND excerpts @> jsonb_build_array(jsonb_build_object('id',OLD.id));
    RETURN OLD;
END $$;
CREATE TRIGGER story_delete AFTER DELETE ON messages FOR EACH ROW EXECUTE FUNCTION withdraw_stories();
CREATE TRIGGER story_edit AFTER UPDATE OF active ON messages FOR EACH ROW WHEN (OLD.active AND NOT NEW.active) EXECUTE FUNCTION withdraw_stories();
CREATE FUNCTION unpublish_stories() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE published_stories SET status='hidden' WHERE branch_id IN (SELECT id FROM story_branches WHERE character_id=OLD.id) AND status IN ('review','published');
    RETURN NEW;
END $$;
CREATE TRIGGER story_privacy AFTER UPDATE OF status,visibility ON characters FOR EACH ROW WHEN (NEW.status<>'published' OR NEW.visibility<>'public') EXECUTE FUNCTION unpublish_stories();
