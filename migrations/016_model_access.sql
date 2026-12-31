ALTER TABLE users ADD COLUMN model_segments text[] NOT NULL DEFAULT '{}'
    CHECK (cardinality(model_segments) <= 32);

-- Never consult user-editable profile settings for entitlements.
CREATE VIEW available_models AS
SELECT u.id AS user_id, m.* FROM users u JOIN ai_models m
    ON m.segment = 'all' OR m.segment = ANY(u.model_segments)
WHERE u.status = 'active' AND m.enabled AND m.adapter = 'chat_completions';
