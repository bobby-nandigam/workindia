"""Local job catalog for CLI ingestion and inspection."""

import json
import sqlite3
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from ..linkedin import Profile, Role
from .workindia import normalize_listing

SCHEMA = """
CREATE TABLE IF NOT EXISTS workindia_jobs (
    id TEXT PRIMARY KEY,
    city_key TEXT,
    collected_at TEXT NOT NULL,
    listing TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS linkedin_profile_cache (
    handle TEXT PRIMARY KEY,
    roles_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS workindia_jobs_city
ON workindia_jobs(city_key, collected_at DESC, id);
CREATE INDEX IF NOT EXISTS workindia_jobs_recent
ON workindia_jobs(collected_at DESC, id);
"""
UPSERT = """
INSERT INTO workindia_jobs(id, city_key, collected_at, listing)
VALUES (?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    city_key=excluded.city_key, collected_at=excluded.collected_at, listing=excluded.listing
WHERE excluded.collected_at > workindia_jobs.collected_at
"""


def import_records(connection: sqlite3.Connection, records: list) -> dict[str, int]:
    stats = {"received": len(records), "written": 0, "unchanged": 0, "invalid": 0}
    imported_at = datetime.now(UTC)
    with connection:
        for item in records:
            try:
                job = normalize_listing(item, imported_at)
            except ValueError:
                stats["invalid"] += 1
                continue
            result = connection.execute(UPSERT, (
                job.id, job.city.casefold() if job.city else None, job.collected_at,
                json.dumps(asdict(job), ensure_ascii=False),
            ))
            stats["written" if result.rowcount else "unchanged"] += 1
    return stats


def connect(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    try:
        connection.executescript(SCHEMA)
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def list_jobs(connection: sqlite3.Connection, city: str | None, limit: int) -> list[dict]:
    if not 1 <= limit <= 1000:
        raise ValueError("Catalog query limit must be between 1 and 1,000.")
    if city:
        rows = connection.execute(
            "SELECT listing FROM workindia_jobs WHERE city_key=? ORDER BY collected_at DESC,id LIMIT ?",
            (" ".join(city.split()).casefold(), limit),
        )
    else:
        rows = connection.execute(
            "SELECT listing FROM workindia_jobs ORDER BY collected_at DESC,id LIMIT ?", (limit,),
        )
    return [json.loads(row[0]) for row in rows]


def get_profile(connection: sqlite3.Connection, handle: str) -> Profile | None:
    row = connection.execute(
        "SELECT roles_json FROM linkedin_profile_cache WHERE handle=?", (handle.casefold(),),
    ).fetchone()
    if row is None:
        return None
    return Profile(tuple(
        Role(
            title=role["title"],
            start=date.fromisoformat(role["start"]) if role["start"] else None,
            end=date.fromisoformat(role["end"]) if role["end"] else None,
            current=role["current"],
        )
        for role in json.loads(row[0])
    ))


def cache_profile(connection: sqlite3.Connection, handle: str, profile: Profile) -> None:
    with connection:
        connection.execute(
            "INSERT INTO linkedin_profile_cache(handle, roles_json) VALUES (?, ?) "
            "ON CONFLICT(handle) DO UPDATE SET roles_json=excluded.roles_json",
            (handle.casefold(), json.dumps([asdict(role) for role in profile.roles], default=date.isoformat)),
        )


def forget_profile(connection: sqlite3.Connection, handle: str) -> bool:
    with connection:
        deleted = connection.execute(
            "DELETE FROM linkedin_profile_cache WHERE handle=?", (handle.casefold(),),
        )
    return deleted.rowcount > 0
