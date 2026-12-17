CREATE TABLE IF NOT EXISTS pt02_runs (
    scope text PRIMARY KEY, fingerprint text NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS pt02_assignments (
    scope text NOT NULL REFERENCES pt02_runs,
    pre text NOT NULL, profile text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
    aid text, arm text, stratum text, ids text[], order_id text,
    reserved_at timestamptz, confirmed_at timestamptz, completed_at timestamptz,
    PRIMARY KEY (scope,pre), UNIQUE (scope,aid),
    CHECK (ids IS NULL OR cardinality(ids)=12)
);
CREATE INDEX IF NOT EXISTS pt02_arm ON pt02_assignments(scope,stratum);
CREATE TABLE IF NOT EXISTS pt02_slots (
    scope text NOT NULL, aid text NOT NULL, article text NOT NULL,
    pos smallint CHECK(pos BETWEEN 1 AND 6), shown_at timestamptz,
    PRIMARY KEY (scope,aid,article), UNIQUE(scope,aid,pos),
    FOREIGN KEY(scope,aid) REFERENCES pt02_assignments(scope,aid),
    CHECK(shown_at IS NULL OR pos IS NOT NULL)
);
