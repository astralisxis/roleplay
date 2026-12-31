CREATE TABLE platform_settings (
    key text PRIMARY KEY,
    value jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE setting_revisions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key text NOT NULL REFERENCES platform_settings(key),
    previous jsonb NOT NULL,
    value jsonb NOT NULL,
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX settings_history ON setting_revisions(key,id DESC);
ALTER TABLE story_branches ADD COLUMN created_at timestamptz;
UPDATE story_branches b SET created_at=c.created_at FROM chats c WHERE c.id=b.chat_id;
ALTER TABLE story_branches ALTER COLUMN created_at SET DEFAULT now(), ALTER COLUMN created_at SET NOT NULL;
