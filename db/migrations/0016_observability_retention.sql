CREATE TABLE careersignal.observability_retention (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    enabled boolean NOT NULL DEFAULT false,
    retention_days integer NOT NULL DEFAULT 30
        CHECK (retention_days BETWEEN 3 AND 3650),
    last_run_at timestamptz,
    last_status text
        CHECK (last_status IN ('dry_run', 'requested', 'verified', 'failed')),
    last_count integer CHECK (last_count IS NULL OR last_count >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT, UPDATE
    ON careersignal.observability_retention TO careersignal_app;
