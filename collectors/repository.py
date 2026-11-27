"""Database repository for V4Career job collection and persistence."""
import json
from collectors.db import get_connection, is_mysql

NAUKRI_SOURCE_NAMES = ("Naukri", "Naukri via Apify")


def is_naukri_source(name, base_url):
    normalized_name = (name or "").strip().casefold()
    normalized_url = (base_url or "").strip().casefold()
    return normalized_name in {item.casefold() for item in NAUKRI_SOURCE_NAMES} and "naukri.com" in normalized_url


def _in_clause(values):
    return ",".join(["%s"] * len(values))


def ensure_source(cursor, name, base_url, source_type="job_website"):
    """Create or update a source and return its ID without engine-specific upsert SQL."""
    if is_naukri_source(name, base_url):
        names = [item.casefold() for item in NAUKRI_SOURCE_NAMES]
        cursor.execute(
            f"SELECT id FROM sources WHERE LOWER(name) IN ({_in_clause(names)}) AND LOWER(base_url) LIKE %s ORDER BY CASE WHEN LOWER(name) = %s THEN 0 ELSE 1 END, id LIMIT 1",
            tuple(names) + ("%naukri.com%", "naukri via apify"),
        )
        row = cursor.fetchone()
        if row is not None:
            return row[0]
    cursor.execute("SELECT id FROM sources WHERE name = %s LIMIT 1", (name,))
    row = cursor.fetchone()
    if row:
        if source_type == "company_career":
            cursor.execute("UPDATE sources SET base_url = %s, source_type = %s, is_enabled = TRUE, updated_at = CURRENT_TIMESTAMP WHERE id = %s", (base_url, source_type, row[0]))
        else:
            cursor.execute("UPDATE sources SET base_url = %s, source_type = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s", (base_url, source_type, row[0]))
        return row[0]
    if is_mysql():
        cursor.execute("INSERT INTO sources (name, base_url, source_type, is_enabled) VALUES (%s, %s, %s, TRUE)", (name, base_url, source_type))
        return cursor.lastrowid
    cursor.execute("INSERT INTO sources (name, base_url, source_type, is_enabled) VALUES (%s, %s, %s, TRUE) RETURNING id", (name, base_url, source_type))
    return cursor.fetchone()[0]


def get_naukri_source_ids(cursor, name, base_url):
    if not is_naukri_source(name, base_url):
        return []
    names = [item.casefold() for item in NAUKRI_SOURCE_NAMES]
    cursor.execute(f"SELECT id FROM sources WHERE LOWER(name) IN ({_in_clause(names)}) AND LOWER(base_url) LIKE %s", tuple(names) + ("%naukri.com%",))
    return [row[0] for row in cursor.fetchall()]


def start_run(cursor, source_id):
    if is_mysql():
        cursor.execute("INSERT INTO collection_runs (source_id, status) VALUES (%s, 'running')", (source_id,))
        return cursor.lastrowid
    cursor.execute("INSERT INTO collection_runs (source_id, status) VALUES (%s, 'running') RETURNING id", (source_id,))
    return cursor.fetchone()[0]


def _serialized_skills(job):
    skills = job.get("skills")
    return json.dumps(skills, ensure_ascii=False) if isinstance(skills, (list, dict)) else skills


def _serialized_json(value, default=None):
    return json.dumps(value if value is not None else ({} if default is None else default), ensure_ascii=False)


def _json_cast():
    # The active V4Career deployment uses Neon PostgreSQL. Keep MySQL syntax
    # compatible for installations that still use that engine.
    return "CAST(%s AS JSON)" if is_mysql() else "CAST(%s AS JSONB)"



def update_existing_job(cursor, job_id, job):
    """Update an existing job while keeping SQL compatible with MySQL and PostgreSQL.

    Use a bound boolean for salary presence instead of testing untyped NULL
    parameters in SQL; PostgreSQL cannot infer the type of those parameters.
    """
    salary_min = job.get("salary_min")
    salary_max = job.get("salary_max")
    has_salary = salary_min is not None or salary_max is not None
    salary_currency = job.get("salary_currency") or "INR"
    salary_period = job.get("salary_period") or "year"

    cursor.execute(f"""
        UPDATE jobs SET
            external_id = COALESCE(%s, external_id),
            url_hash = COALESCE(%s, url_hash),
            title = %s,
            company = %s,
            location = %s,
            experience = %s,
            salary_min = COALESCE(%s, salary_min),
            salary_max = COALESCE(%s, salary_max),
            salary_currency = CASE
                WHEN %s THEN %s ELSE salary_currency END,
            salary_period = CASE
                WHEN %s THEN %s ELSE salary_period END,
            skills = COALESCE(%s, skills),
            description = CASE
                WHEN %s::text IS NOT NULL AND (description IS NULL OR CHAR_LENGTH(%s) > CHAR_LENGTH(description))
                THEN %s ELSE description END,
            job_url = %s,
            posted_at = COALESCE(%s, posted_at),
            status = %s,
            country = COALESCE(%s, country),
            work_mode = COALESCE(%s, work_mode),
            employment_type = COALESCE(%s, employment_type),
            company_logo = COALESCE(%s, company_logo),
            posted_via = COALESCE(%s, posted_via),
            apply_options = COALESCE({_json_cast()}, apply_options),
            raw_metadata = COALESCE({_json_cast()}, raw_metadata),
            last_seen_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = %s
    """, (
        job.get("external_id"),
        job.get("url_hash"),
        job["title"],
        job.get("company"),
        job.get("location"),
        job.get("experience"),
        salary_min,
        salary_max,
        has_salary,
        salary_currency,
        has_salary,
        salary_period,
        _serialized_skills(job),
        job.get("description") or None,
        job.get("description") or None,
        job.get("description") or None,
        job["job_url"],
        job.get("posted_at"),
        job.get("status", "unknown"),
        job.get("country"),
        job.get("work_mode"),
        job.get("employment_type"),
        job.get("company_logo"),
        job.get("posted_via"),
        _serialized_json(job.get("apply_options")) if job.get("apply_options") else None,
        _serialized_json(job.get("raw_metadata"), default={}) if job.get("raw_metadata") else None,
        job_id,
    ))


def upsert_job(cursor, source_id, job, naukri_source_ids=None):
    """Upsert globally by canonical URL hash, regardless of collecting source.

    The first source attribution is retained when another portal discovers the
    same URL. A global unique index on jobs.url_hash makes this safe under
    concurrent collector runs as well.
    """
    url_hash_value = job["url_hash"]

    # Cross-source match: the same vacancy must not be inserted twice.
    cursor.execute(
        "SELECT id FROM jobs WHERE url_hash = %s ORDER BY id LIMIT 1",
        (url_hash_value,),
    )
    existing = cursor.fetchone()
    if existing:
        update_existing_job(cursor, existing[0], job)
        return "updated"

    # Keep the existing source-scoped external-ID behaviour for URLs that
    # genuinely change while the portal's external ID remains stable.
    external_id = job.get("external_id")
    if external_id not in (None, ""):
        cursor.execute(
            "SELECT id FROM jobs WHERE source_id = %s AND external_id = %s "
            "ORDER BY id LIMIT 1",
            (source_id, str(external_id)),
        )
        existing_external = cursor.fetchone()
        if existing_external:
            update_existing_job(cursor, existing_external[0], job)
            return "updated"

    # Build one portable insert statement. The global URL-hash uniqueness
    # constraint handles a concurrent insert between SELECT and INSERT.
    insert_sql = f"""
        INSERT INTO jobs (
            source_id, external_id, url_hash, title, company, location,
            experience, salary_min, salary_max, salary_currency,
            salary_period, skills, description, job_url, posted_at, status,
            country, work_mode, employment_type, company_logo, posted_via,
            apply_options, raw_metadata, last_seen_at
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, {_json_cast()}, {_json_cast()},
            CURRENT_TIMESTAMP
        )
    """
    params = (
        source_id, job.get("external_id"), url_hash_value, job["title"],
        job.get("company"), job.get("location"), job.get("experience"),
        job.get("salary_min"), job.get("salary_max"),
        job.get("salary_currency", "INR"), job.get("salary_period", "year"),
        _serialized_skills(job), job.get("description"), job["job_url"],
        job.get("posted_at"), job.get("status", "unknown"), job.get("country"),
        job.get("work_mode"), job.get("employment_type"),
        job.get("company_logo"), job.get("posted_via"),
        _serialized_json(job.get("apply_options")),
        _serialized_json(job.get("raw_metadata"), default={}),
    )

    if is_mysql():
        # ON DUPLICATE KEY UPDATE also handles a concurrent collector race.
        cursor.execute(insert_sql + """
            ON DUPLICATE KEY UPDATE
                id = LAST_INSERT_ID(id),
                external_id = COALESCE(VALUES(external_id), external_id),
                title = VALUES(title),
                company = COALESCE(VALUES(company), company),
                location = COALESCE(VALUES(location), location),
                experience = COALESCE(VALUES(experience), experience),
                salary_min = COALESCE(VALUES(salary_min), salary_min),
                salary_max = COALESCE(VALUES(salary_max), salary_max),
                description = COALESCE(VALUES(description), description),
                job_url = VALUES(job_url),
                posted_at = COALESCE(VALUES(posted_at), posted_at),
                status = VALUES(status),
                skills = COALESCE(VALUES(skills), skills),
                country = COALESCE(VALUES(country), country),
                work_mode = COALESCE(VALUES(work_mode), work_mode),
                employment_type = COALESCE(VALUES(employment_type), employment_type),
                company_logo = COALESCE(VALUES(company_logo), company_logo),
                posted_via = COALESCE(VALUES(posted_via), posted_via),
                apply_options = VALUES(apply_options),
                raw_metadata = VALUES(raw_metadata),
                last_seen_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
        """, params)
        return "inserted" if cursor.rowcount == 1 else "updated"

    cursor.execute(insert_sql + """
        ON CONFLICT (url_hash) DO UPDATE SET
            external_id = COALESCE(EXCLUDED.external_id, jobs.external_id),
            title = EXCLUDED.title,
            company = COALESCE(EXCLUDED.company, jobs.company),
            location = COALESCE(EXCLUDED.location, jobs.location),
            experience = COALESCE(EXCLUDED.experience, jobs.experience),
            salary_min = COALESCE(EXCLUDED.salary_min, jobs.salary_min),
            salary_max = COALESCE(EXCLUDED.salary_max, jobs.salary_max),
            description = COALESCE(EXCLUDED.description, jobs.description),
            job_url = EXCLUDED.job_url,
            posted_at = COALESCE(EXCLUDED.posted_at, jobs.posted_at),
            status = EXCLUDED.status,
            skills = COALESCE(EXCLUDED.skills, jobs.skills),
            country = COALESCE(EXCLUDED.country, jobs.country),
            work_mode = COALESCE(EXCLUDED.work_mode, jobs.work_mode),
            employment_type = COALESCE(EXCLUDED.employment_type, jobs.employment_type),
            company_logo = COALESCE(EXCLUDED.company_logo, jobs.company_logo),
            posted_via = COALESCE(EXCLUDED.posted_via, jobs.posted_via),
            apply_options = EXCLUDED.apply_options,
            raw_metadata = EXCLUDED.raw_metadata,
            last_seen_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        RETURNING (xmax = 0) AS inserted
    """, params)
    result = cursor.fetchone()
    return "inserted" if result and result[0] else "updated"


def finish_run(cursor, run_id, status, found, inserted, updated, error=None):
    cursor.execute("""UPDATE collection_runs SET finished_at = CURRENT_TIMESTAMP, status = %s,
        records_found = %s, records_inserted = %s, records_updated = %s, error_message = %s WHERE id = %s""",
        (status, found, inserted, updated, error, run_id))


def save_jobs(source_name, base_url, jobs, source_type="job_website"):
    """Persist collected jobs and collection-run metrics."""
    connection = cursor = None
    run_id = None
    found, inserted, updated = len(jobs), 0, 0
    try:
        connection = get_connection()
        cursor = connection.cursor()
        source_id = ensure_source(cursor, source_name, base_url, source_type)
        naukri_source_ids = get_naukri_source_ids(cursor, source_name, base_url)
        run_id = start_run(cursor, source_id)
        connection.commit()
        for job in jobs:
            outcome = upsert_job(cursor, source_id, job, naukri_source_ids=naukri_source_ids)
            inserted += outcome == "inserted"
            updated += outcome == "updated"
        finish_run(cursor, run_id, "success", found, inserted, updated)
        connection.commit()
        return {"source": source_name, "found": found, "inserted": inserted, "updated": updated}
    except Exception as exc:
        if connection:
            try:
                connection.rollback()
            except Exception:
                pass
        if connection and run_id is not None:
            try:
                if cursor is None:
                    cursor = connection.cursor()
                finish_run(cursor, run_id, "failed", found, 0, 0, str(exc)[:60000])
                connection.commit()
            except Exception:
                try:
                    connection.rollback()
                except Exception:
                    pass
        raise
    finally:
        if cursor:
            try: cursor.close()
            except Exception: pass
        if connection:
            try: connection.close()
            except Exception: pass


def record_failed_run(source_name, base_url, error, source_type="company_career"):
    """Record a collector failure in the existing cross-database run history."""
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        source_id = ensure_source(cursor, source_name, base_url, source_type)
        run_id = start_run(cursor, source_id)
        finish_run(cursor, run_id, "failed", 0, 0, 0, str(error)[:60000])
        connection.commit()
        return {"source": source_name, "status": "failed", "error": str(error)}
    except Exception:
        if connection:
            try:
                connection.rollback()
            except Exception:
                pass
        raise
    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass
        if connection:
            try:
                connection.close()
            except Exception:
                pass
