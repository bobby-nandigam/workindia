"""Apify actor adapter and WorkIndia field normalization."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import urlsplit

from ..apify import run_actor

ACTOR = "shahidirfan~workindia-jobs-scraper"
FIELDS = {
    "title": "profile_job_title",
    "company": "branch_company_name",
    "city": "branch_location_city_name",
    "locality": "branch_location_name",
    "salary_text": "profile_salary_structure",
    "experience_text": "job_experience",
    "qualification_text": "profile_qualification_required",
    "industry": "profile_industry_display_name",
    "employment_type": "employment_type",
    "published_at": "created_at",
    "expiry": "expiry",
}


def workindia_url(value: str) -> str:
    try:
        url = urlsplit(value)
        if (url.scheme == "https" and url.netloc.lower() in {"www.workindia.in", "workindia.in"}
                and url.path.startswith("/") and all(ord(char) > 32 for char in value)):
            return value
    except ValueError:
        pass
    raise ValueError("Use a public https://www.workindia.in/ listing or job URL.")


def fetch_jobs(
    token: str, *, city: str | None, keyword: str | None, url: str | None,
    limit: int, max_pages: int, max_charge: Decimal, opener=None,
) -> list:
    if not 1 <= limit <= 100 or not 1 <= max_pages <= 10:
        raise ValueError("Use a result limit of 1–100 and a page limit of 1–10.")
    query = {"results_wanted": limit, "max_pages": max_pages, "includeDetails": True}
    if url:
        query["url"] = workindia_url(url)
    if city:
        query["city"] = city
    if keyword:
        query["keyword"] = keyword
    return run_actor(
        ACTOR, token, query,
        fields=("job_id", "source_url", "collected_at", *FIELDS.values()),
        limit=limit, max_charge=max_charge, opener=opener,
    )


@dataclass(frozen=True)
class Listing:
    id: str
    title: str
    collected_at: str
    company: str | None
    city: str | None
    locality: str | None
    salary_text: str | None
    experience_text: str | None
    qualification_text: str | None
    industry: str | None
    employment_type: str | None
    published_at: str | None
    expiry: str | None
    source_url: str | None


def normalize_listing(record: object, imported_at: datetime) -> Listing:
    if not isinstance(record, dict):
        raise ValueError("Expected a job object")
    external_id = record.get("job_id")
    if type(external_id) is int:
        external_id = str(external_id)
    if not isinstance(external_id, str) or not (
        1 <= len(external_id) <= 30 and external_id.isascii() and external_id.isdecimal()
    ) or int(external_id) <= 0:
        raise ValueError("Missing or invalid job ID")

    def text(value, bound=500):
        return " ".join(value.split())[:bound] or None if isinstance(value, str) else None

    fields = {key: text(record.get(source)) for key, source in FIELDS.items()}
    if not fields["title"]:
        raise ValueError("Missing job title")
    timestamp = text(record.get("collected_at"))
    if timestamp:
        observed = datetime.fromisoformat(timestamp)
        if observed.tzinfo is None:
            raise ValueError("Actor collection timestamp must include a time zone")
    else:
        observed = imported_at
    source_url = text(record.get("source_url"), 2048)
    if source_url:
        try:
            source_url = workindia_url(source_url)
        except ValueError:
            source_url = None
    return Listing(
        id=f"workindia:{int(external_id)}", source_url=source_url,
        collected_at=observed.astimezone(UTC).isoformat(timespec="microseconds"), **fields,
    )
