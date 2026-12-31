ALTER TABLE generation_jobs ADD COLUMN lease_until timestamptz;
ALTER TABLE generation_jobs ADD COLUMN attempts integer NOT NULL DEFAULT 0 CHECK(attempts>=0);
CREATE INDEX generation_lease_queue ON generation_jobs(status,lease_until,created_at);
