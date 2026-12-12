"""Import a candidate-authorized LinkedIn profile without contact enrichment."""

import calendar
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import unquote, urlsplit

from .apify import SourceError, run_actor

ACTOR = "harvestapi~linkedin-profile-scraper"
PROFILE_MODE = "Profile details no email ($4 per 1k)"


@dataclass(frozen=True)
class Role:
    title: str
    start: date | None
    end: date | None
    current: bool


@dataclass(frozen=True)
class Profile:
    roles: tuple[Role, ...]


def profile_handle(url: str) -> str:
    parsed = urlsplit(url)
    path = unquote(parsed.path).strip("/").split("/")
    if (parsed.scheme != "https" or parsed.netloc.casefold() not in {"linkedin.com", "www.linkedin.com"}
            or len(path) != 2 or path[0] != "in" or not re.fullmatch(r"[\w-]{1,150}", path[1])):
        raise ValueError("Use a public LinkedIn profile URL in the form https://www.linkedin.com/in/your-name.")
    return path[1]


def date_month(value) -> date | None:
    if not isinstance(value, dict):
        return None
    month = value.get("month")
    if isinstance(month, str):
        months = {name.casefold(): i for i, name in enumerate(calendar.month_abbr) if name}
        month = months.get(month[:3].casefold())
    year = value.get("year")
    if type(year) is not int or type(month) is not int or not 1 <= month <= 12 or not 1 <= year <= 9999:
        return None
    return date(year, month, 1)


def normalize_profile(records: list) -> Profile:
    if len(records) != 1 or not isinstance(records[0], dict):
        raise SourceError("Expected exactly one LinkedIn profile.")
    jobs = records[0].get("experience")
    if not isinstance(jobs, list):
        raise SourceError("LinkedIn source returned no usable experience section.")
    roles = []
    for job in jobs:
        if not isinstance(job, dict) or not isinstance(job.get("position"), str):
            continue
        title = " ".join(job["position"].split())[:250]
        start = date_month(job.get("startDate"))
        end = date_month(job.get("endDate"))
        period = job.get("period")
        end_label = job.get("endDate")
        marker = end_label.get("text") if isinstance(end_label, dict) else end_label
        current = (re.search(r"\bpresent\s*$", period, re.I) is not None if isinstance(period, str) else False)
        current = current or (isinstance(marker, str) and marker.strip().casefold() == "present")
        if title:
            roles.append(Role(title, start, end, current and end is None))
    if not roles:
        raise SourceError("LinkedIn source returned no usable job titles.")
    return Profile(tuple(roles))


def fetch_profile(token, url, *, max_charge, opener=None) -> Profile:
    handle = profile_handle(url)
    records = run_actor(
        ACTOR, token, {"queries": [handle], "profileScraperMode": PROFILE_MODE},
        fields=("publicIdentifier", "experience"),
        limit=1, max_charge=max_charge, opener=opener,
    )
    if records and isinstance(records[0], dict):
        identity = records[0].get("publicIdentifier")
        if not isinstance(identity, str) or identity.casefold() != handle.casefold():
            raise SourceError("LinkedIn response did not confirm the requested profile identity.")
    return normalize_profile(records)
