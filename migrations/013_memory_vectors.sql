-- Derived cache, rebuilt on demand after a logical restore.
CREATE TABLE memory_vectors (
    memory_id bigint PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE,
    model text NOT NULL,
    embedding real[] NOT NULL CHECK (array_ndims(embedding)=1 AND cardinality(embedding) BETWEEN 1 AND 4096)
);
CREATE FUNCTION invalidate_memory_vector() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM memory_vectors WHERE memory_id=OLD.id;
    RETURN NEW;
END $$;
CREATE TRIGGER invalidate_memory_vector AFTER UPDATE OF content ON memories
    FOR EACH ROW WHEN (OLD.content IS DISTINCT FROM NEW.content) EXECUTE FUNCTION invalidate_memory_vector();
