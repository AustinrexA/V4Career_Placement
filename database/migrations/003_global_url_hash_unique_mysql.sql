-- Prevent the same canonical job URL from being stored under multiple sources.
-- Run only after confirming duplicate url_hash values have been consolidated.
-- MySQL does not support CREATE INDEX IF NOT EXISTS; check information_schema.statistics first.
CREATE UNIQUE INDEX uq_jobs_url_hash_global
    ON jobs (url_hash);
