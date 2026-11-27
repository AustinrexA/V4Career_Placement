-- Prevent the same canonical job URL from being stored under multiple sources.
-- Run only after confirming duplicate url_hash values have been consolidated.
CREATE UNIQUE INDEX IF NOT EXISTS uq_jobs_url_hash_global
    ON jobs (url_hash);
