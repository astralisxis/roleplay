ALTER TABLE reports ADD COLUMN status text NOT NULL DEFAULT 'review' CHECK(status IN ('review','resolved','dismissed'));
ALTER TABLE reports ADD COLUMN decision text;
ALTER TABLE reports ADD COLUMN reviewed_at timestamptz;
ALTER TABLE comments ADD COLUMN decision text;
ALTER TABLE comments ADD COLUMN reviewed_at timestamptz;
CREATE INDEX reports_queue ON reports(created_at DESC) WHERE status='review';
CREATE INDEX comments_queue ON comments(created_at DESC) WHERE status='review';
CREATE TABLE editorial_collections (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name text NOT NULL CHECK(length(name) BETWEEN 1 AND 100),
 description text NOT NULL DEFAULT '',
 position integer NOT NULL DEFAULT 0,
 enabled boolean NOT NULL DEFAULT false,
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE editorial_collection_characters (
 collection_id bigint NOT NULL REFERENCES editorial_collections ON DELETE CASCADE,
 character_id bigint NOT NULL REFERENCES characters ON DELETE CASCADE,
 position integer NOT NULL DEFAULT 0,
 PRIMARY KEY(collection_id,character_id)
);
CREATE INDEX author_followers ON author_follows(author_id,user_id);
