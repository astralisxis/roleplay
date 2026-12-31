CREATE TABLE infrastructure_costs (
    day date NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    amount numeric(16,6) NOT NULL CHECK (amount >= 0),
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 240),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (day, revision)
);
