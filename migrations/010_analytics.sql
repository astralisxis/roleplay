CREATE INDEX generation_period ON generation_jobs(finished_at,model_id);
CREATE INDEX token_period ON token_transactions(created_at,kind);
CREATE INDEX signup_period ON users(created_at);
CREATE INDEX branch_period ON story_branches(created_at);
CREATE OR REPLACE FUNCTION record_activity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE users SET seen_at=NEW.created_at WHERE id=NEW.user_id AND seen_at<NEW.created_at;
    RETURN NEW;
END $$;
CREATE TRIGGER analytics_activity AFTER INSERT ON analytics_events FOR EACH ROW EXECUTE FUNCTION record_activity();
CREATE OR REPLACE VIEW generation_metrics AS
SELECT j.id,j.user_id,j.model_id,j.kind,j.created_at,j.finished_at,j.status,j.attempts,
    coalesce(nullif(j.metadata->>'provider',''),nullif(m.capabilities->>'provider',''),m.adapter) AS provider,
    coalesce(j.cost,CASE WHEN jsonb_typeof(j.metadata->'cost')='number' THEN (j.metadata->>'cost')::numeric END) AS cost,
    j.metadata->>'cost_source' AS cost_source,
    (j.status='done' AND t.id IS NOT NULL) AS success
FROM generation_jobs j JOIN ai_models m ON m.id=j.model_id
LEFT JOIN token_transactions t ON t.reference=j.id::text AND t.user_id=j.user_id
    AND t.kind='spend' AND t.status='confirmed' AND t.amount=-1;
