CREATE TABLE users (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, telegram_id bigint NOT NULL UNIQUE CHECK(telegram_id>0),
 name text NOT NULL, avatar text, status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','blocked','deleting')),
 language text NOT NULL DEFAULT 'ru', settings jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now(), seen_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE user_age_consents (user_id bigint REFERENCES users ON DELETE CASCADE, version text, accepted_at timestamptz NOT NULL DEFAULT now(), metadata jsonb NOT NULL DEFAULT '{}', PRIMARY KEY(user_id,version));
CREATE TABLE sessions (digest text PRIMARY KEY, user_id bigint REFERENCES users ON DELETE CASCADE, scope text NOT NULL CHECK(scope IN ('user','owner')), expires timestamptz NOT NULL, CHECK((scope='user')=(user_id IS NOT NULL)));
CREATE INDEX session_expiry ON sessions(expires);
CREATE TABLE limits (bucket text PRIMARY KEY, hits int NOT NULL, expires timestamptz NOT NULL);
CREATE TABLE admin_audit_logs (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, actor text NOT NULL, action text NOT NULL, target text NOT NULL, reason text, created_at timestamptz NOT NULL DEFAULT now());
CREATE FUNCTION append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'append-only'; END $$;
CREATE TRIGGER audit_guard BEFORE UPDATE OR DELETE ON admin_audit_logs FOR EACH ROW EXECUTE FUNCTION append_only();
CREATE TABLE app_settings (name text, version int, value jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(name,version));
CREATE TABLE ai_models (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, name text NOT NULL, description text NOT NULL DEFAULT '', adapter text NOT NULL, remote_id text NOT NULL,
 enabled boolean NOT NULL DEFAULT false, position int NOT NULL DEFAULT 0, capabilities jsonb NOT NULL DEFAULT '{}', limits jsonb NOT NULL DEFAULT '{}', cost jsonb NOT NULL DEFAULT '{}', segment text NOT NULL DEFAULT 'all', UNIQUE(adapter,remote_id)
);
CREATE TABLE characters (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, author_id bigint NOT NULL REFERENCES users, name text NOT NULL, description text NOT NULL, visibility text NOT NULL CHECK(visibility IN ('public','private')),
 status text NOT NULL CHECK(status IN ('draft','review','published','hidden','rejected','deleted')), version int NOT NULL DEFAULT 1, featured boolean NOT NULL DEFAULT false,
 published_at timestamptz, updated_at timestamptz NOT NULL DEFAULT now(), CHECK(status!='published' OR visibility='public')
);
CREATE TABLE character_versions (character_id bigint REFERENCES characters, version int, author_id bigint NOT NULL REFERENCES users, profile jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(character_id,version));
ALTER TABLE characters ADD FOREIGN KEY(id,version) REFERENCES character_versions(character_id,version) DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE character_tags(character_id bigint REFERENCES characters, kind text, tag text, PRIMARY KEY(character_id,kind,tag));
CREATE INDEX tag_lookup ON character_tags(kind,tag,character_id);
CREATE INDEX catalog_sort ON characters(status,published_at DESC,id);
CREATE INDEX catalog_search ON characters USING gin(to_tsvector('simple',name||' '||description));
CREATE TABLE chats(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, user_id bigint NOT NULL REFERENCES users, character_id bigint NOT NULL REFERENCES characters, title text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(id,character_id), UNIQUE(id,user_id));
CREATE TABLE story_branches (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, chat_id bigint NOT NULL, character_id bigint NOT NULL, version int NOT NULL, model_id bigint NOT NULL REFERENCES ai_models, title text NOT NULL,
 settings jsonb NOT NULL DEFAULT '{}', state jsonb NOT NULL DEFAULT '{}', archived boolean NOT NULL DEFAULT false, pinned boolean NOT NULL DEFAULT false, updated_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(chat_id,character_id) REFERENCES chats(id,character_id) ON DELETE CASCADE, FOREIGN KEY(character_id,version) REFERENCES character_versions, UNIQUE(id,chat_id)
);
CREATE INDEX chat_owner ON chats(user_id,character_id);
CREATE INDEX branch_list ON story_branches(chat_id,updated_at DESC);
CREATE TABLE generation_jobs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id bigint NOT NULL REFERENCES users, branch_id bigint REFERENCES story_branches ON DELETE SET NULL, model_id bigint NOT NULL REFERENCES ai_models,
 request_key uuid NOT NULL, kind text NOT NULL, status text NOT NULL CHECK(status IN ('pending','running','done','cancelled','failed')), payload jsonb NOT NULL DEFAULT '{}', metadata jsonb NOT NULL DEFAULT '{}',
 error text, cost numeric(18,9), created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz, UNIQUE(user_id,request_key), UNIQUE(id,branch_id), UNIQUE(id,user_id)
);
CREATE UNIQUE INDEX one_generation ON generation_jobs(branch_id) WHERE status IN ('pending','running');
CREATE TABLE messages (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, branch_id bigint NOT NULL REFERENCES story_branches ON DELETE CASCADE, role text NOT NULL CHECK(role IN ('user','assistant','intro')), content text NOT NULL,
 active boolean NOT NULL DEFAULT true, generation_id uuid UNIQUE, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(branch_id,id), FOREIGN KEY(generation_id,branch_id) REFERENCES generation_jobs(id,branch_id) DEFERRABLE INITIALLY DEFERRED,
 CHECK((role='assistant')=(generation_id IS NOT NULL))
);
CREATE INDEX timeline ON messages(branch_id,id DESC) WHERE active;
CREATE INDEX message_search ON messages USING gin(to_tsvector('simple',content));
CREATE TABLE branch_summaries (branch_id bigint, source_id bigint, summary text NOT NULL, state jsonb NOT NULL, PRIMARY KEY(branch_id,source_id), FOREIGN KEY(branch_id,source_id) REFERENCES messages(branch_id,id) ON DELETE CASCADE);
CREATE TABLE memories (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, branch_id bigint NOT NULL REFERENCES story_branches ON DELETE CASCADE, source_id bigint, kind text NOT NULL, content text NOT NULL, importance int NOT NULL DEFAULT 1, confidence real NOT NULL DEFAULT 1, pinned boolean NOT NULL DEFAULT false, embedding_ref text, created_at timestamptz NOT NULL DEFAULT now(), FOREIGN KEY(branch_id,source_id) REFERENCES messages(branch_id,id) ON DELETE CASCADE);
CREATE INDEX memory_lookup ON memories(branch_id,pinned DESC,importance DESC);
CREATE TABLE relationship_states (branch_id bigint PRIMARY KEY REFERENCES story_branches ON DELETE CASCADE, levels jsonb NOT NULL DEFAULT '{}');
CREATE TABLE relationship_events (branch_id bigint, source_id bigint, changes jsonb NOT NULL, reason text NOT NULL, PRIMARY KEY(branch_id,source_id), FOREIGN KEY(branch_id,source_id) REFERENCES messages(branch_id,id) ON DELETE CASCADE);
CREATE TABLE memory_jobs(branch_id bigint, source_id bigint, status text NOT NULL DEFAULT 'pending', attempts int NOT NULL DEFAULT 0, PRIMARY KEY(branch_id,source_id), FOREIGN KEY(branch_id,source_id) REFERENCES messages(branch_id,id) ON DELETE CASCADE);
