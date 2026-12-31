CREATE TABLE service_usage (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    service text NOT NULL CHECK (service IN ('builder','memory','moderation','embedding')),
    model text NOT NULL,
    elapsed_ms bigint NOT NULL CHECK (elapsed_ms >= 0),
    failed boolean NOT NULL,
    cost numeric CHECK (cost >= 0),
    source text CHECK (source IN ('provider','tariff')),
    input_tokens bigint, output_tokens bigint
);
CREATE INDEX service_period ON service_usage(created_at,service);
CREATE TRIGGER service_usage_guard BEFORE UPDATE OR DELETE ON service_usage
    FOR EACH ROW EXECUTE FUNCTION append_only();
