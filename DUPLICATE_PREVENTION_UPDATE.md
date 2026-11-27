# V4Career global job URL deduplication update

## What changed
- `collectors/repository.py` now searches `jobs.url_hash` across every source before inserting.
- PostgreSQL inserts use `ON CONFLICT (url_hash) DO UPDATE`.
- MySQL inserts use `ON DUPLICATE KEY UPDATE`.
- The existing `source_id` is deliberately not changed when another source discovers the same URL.
- Empty incoming skills/metadata/apply options do not erase existing enriched values; descriptions keep the longer version.
- Added regression tests in `tests/test_repository_deduplication.py`.

## Database migration (Neon PostgreSQL)
The migration adds a global unique index. Run this once in the Neon SQL Editor after confirming the duplicate URL-hash groups have been consolidated:

```sql
CREATE UNIQUE INDEX IF NOT EXISTS uq_jobs_url_hash_global
    ON jobs (url_hash);
```

The updated PostgreSQL schema also contains this index for fresh installations.

## Verification
Focused tests:
```powershell
python -m pytest -q tests/test_normalization.py tests/test_repository_deduplication.py
```

The migration is not automatically executed by the application. Do not start a scraper until the unique index has been successfully created.
