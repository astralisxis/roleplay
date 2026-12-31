CREATE TABLE moderation_jobs (
    message_id bigint PRIMARY KEY REFERENCES messages ON DELETE CASCADE,
    attempts int NOT NULL DEFAULT 0,
    retry_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','failed','done'))
);
CREATE INDEX moderation_pending ON moderation_jobs(retry_at) WHERE status IN ('pending','running');
ALTER TABLE moderation_events ADD COLUMN message_id bigint UNIQUE REFERENCES messages ON DELETE CASCADE;
ALTER TABLE moderation_events ADD COLUMN explanation text;
CREATE INDEX signal_filter ON moderation_events(status,risk,id DESC) WHERE message_id IS NOT NULL;
CREATE TABLE moderation_decisions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id bigint NOT NULL REFERENCES moderation_events ON DELETE CASCADE,
    status text NOT NULL CHECK(status IN ('safe','violation','review')),
    note text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
