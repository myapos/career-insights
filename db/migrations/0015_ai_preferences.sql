CREATE TABLE careersignal.ai_preferences (
    account_id uuid PRIMARY KEY
        REFERENCES careersignal.candidate_accounts(id) ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider IN ('cloud', 'ollama')),
    model text NOT NULL CHECK (
        (provider = 'cloud' AND model = '') OR
        (provider = 'ollama' AND length(btrim(model)) BETWEEN 1 AND 200)
    ),
    updated_at timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT, UPDATE, DELETE
    ON careersignal.ai_preferences TO careersignal_app;
