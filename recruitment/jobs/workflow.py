"""Shared cache-first workflow for the CLI and local browser UI."""

from contextlib import closing
from dataclasses import asdict
from decimal import Decimal
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ..linkedin import Profile, fetch_profile, profile_handle
from .catalog import cache_profile, connect, get_profile, import_records, list_jobs
from .suggestions import search_keywords, suggest
from .workindia import fetch_jobs


def recommendations(
    db: Path, *, city: str | None, limit: int, call_actor,
    linkedin_url: str | None = None, profile: Profile | None = None,
    charge: Decimal | None = None, keyword: str | None = None, report=lambda _message: None,
) -> list[dict]:
    if not 1 <= limit <= 100:
        raise ValueError("Recommendation limit must be between 1 and 100.")
    if linkedin_url:
        handle = profile_handle(linkedin_url)
        with closing(connect(db)) as catalog:
            profile = get_profile(catalog, handle)
        if profile is None:
            if charge is None:
                raise ValueError("This profile is not cached. Enable live lookup to import it.")
            profile = call_actor(fetch_profile, linkedin_url, max_charge=charge)
            with closing(connect(db)) as catalog:
                cache_profile(catalog, handle, profile)
    if profile is None:
        raise ValueError("Enter a LinkedIn profile URL.")

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    with closing(connect(db)) as catalog:
        listings = list_jobs(catalog, city, 1000)
    matches = suggest(profile, listings, city=city, limit=limit, today=today)
    if not matches and charge is not None:
        keywords = search_keywords(profile, keyword)
        if not keywords:
            report("No specific search term could be derived. Enter a target role to search WorkIndia.")
        for term in keywords:
            records = call_actor(
                fetch_jobs, city=city, keyword=term, url=None, limit=30,
                max_pages=3, max_charge=charge / len(keywords),
            )
            with closing(connect(db)) as catalog:
                stats = import_records(catalog, records)
                listings = list_jobs(catalog, city, 1000)
            if stats["received"]:
                report(f"WorkIndia returned {stats['received']} listings for {term!r}; {stats['written']} saved.")
            else:
                report(f"WorkIndia was called for {term!r} and returned no listings.")
            matches = suggest(profile, listings, city=city, limit=limit, today=today)
            if matches:
                break
    if not matches:
        report(f"No suitable WorkIndia jobs found among {len(listings)} cached listings for {city or 'the selected area'}.")
        if charge is not None:
            report("You can try a different city or enter a target role.")
        else:
            report("Enable live lookup to search beyond the local catalog.")
    return [
        {"match": asdict(match), "listing": listing, "expiry_unknown": expiry_unknown}
        for match, listing, expiry_unknown in matches
    ]
