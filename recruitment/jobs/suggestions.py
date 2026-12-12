"""Preliminary profile-based suggestions from normalized WorkIndia listings."""

from dataclasses import dataclass
from datetime import date
import re

from ..experience import experience_months
from ..linkedin import Profile
from ..matching import Job, Requirement, ShortlistEntry, rank_shortlist
from ..scoring import Evidence

ALIASES = {
    "backend": {"backend developer", "backend engineer", "back end engineer", "api engineer"},
    "software": {"software engineer", "software developer", "application developer", "software development engineer", "python developer", "software programmer", "web developer"},
    "delivery": {"delivery executive", "delivery partner", "delivery driver", "delivery boy"},
    "warehouse": {"warehouse worker", "warehouse associate", "warehouse executive", "picker packer"},
    "recruitment": {"recruiter", "hr recruiter", "ta specialist", "recruitment consultant"},
    "hr": {"hr executive", "hr generalist", "human resources administrator", "hr administrator"},
    "telesales": {"telecaller", "tele caller", "telesales executive", "telephone sales representative"},
}
FAMILIES = {alias: family for family, aliases in ALIASES.items() for alias in aliases}
ROLE_PATTERNS = (
    ("ai", r"machine learning|artificial intelligence|generative ai|gen ai|applied ai|ai (?:engineer|developer|architect|specialist|lead|researcher)|ml (?:engineer|developer|architect)"),
    ("architecture", r"(?:(?:software|solutions?|enterprise|cloud|technical|platform|application) architect(?:ure)?)"),
    ("data_engineering", r"data engineer(?:ing)?|etl developer"),
    ("data_analytics", r"data analy(?:st|tics)|business intelligence|bi developer"),
    ("backend", r"back ?end(?: (?:developer|engineer|development))?|api engineer"),
    ("full_stack", r"full stack (?:developer|engineer)"),
    ("software", r"software (?:development engineer|engineer|developer|programmer)"),
    ("recruitment", r"talent acquisition|recruitment consultant|technical recruiter|ta specialist"),
    ("hr", r"human resources|hr generalist|hr executive"),
    ("delivery", r"delivery (?:executive|partner|driver|boy)"),
    ("warehouse", r"warehouse (?:worker|associate|executive)|picker packer"),
)
SEARCH_TERMS = {
    "ai": ("ai engineer", "machine learning"),
    "architecture": ("software architect", "solution architect"),
    "data_engineering": ("data engineer", "etl developer"),
    "data_analytics": ("data analyst", "business intelligence"),
    "recruitment": ("recruiter", "talent acquisition"),
    "hr": ("hr executive", "human resources"),
}
BROAD_TERMS = {
    "backend": "developer", "software": "developer", "full_stack": "developer", "delivery": "delivery",
    "warehouse": "warehouse", "telesales": "telesales",
}
ADJACENT = {
    "backend": "software", "software": "backend", "full_stack": "software",
    "recruitment": "hr", "hr": "recruitment",
    "ai": "architecture", "architecture": "ai",
}
VAGUE_TITLES = {"talent", "management", "operations", "professional", "specialist", "consultant"}
OCCUPATION = re.compile(
    r"\b(?:engineer|developer|architect|analyst|recruiter|manager|designer|technician|coordinator|operator|accountant|driver|assistant|executive|consultant|specialist)\b"
)


def role_key(title: str) -> str:
    title = " ".join(re.findall(r"\w+", title.casefold().split("|", 1)[0]))
    title = re.sub(r"^(senior|junior|lead) ", "", title)
    if title in FAMILIES:
        return FAMILIES[title]
    return next(
        (family for family, pattern in ROLE_PATTERNS if re.search(rf"\b(?:{pattern})\b", title)),
        title,
    )


def search_keywords(profile: Profile, override: str | None) -> tuple[str, ...]:
    if override:
        return (override,)
    roles = sorted(profile.roles, key=lambda role: (role.current, role.end or role.start or date.min), reverse=True)
    titles = [re.split(r"[|,;]", role.title, maxsplit=1)[0].strip() or role.title for role in roles]
    terms = {}
    for title in titles:
        family = role_key(title)
        if family in VAGUE_TITLES:
            continue
        if family in SEARCH_TERMS:
            candidates = SEARCH_TERMS[family]
        elif family in BROAD_TERMS:
            candidates = (title, BROAD_TERMS[family])
        elif len(title.split()) <= 4:
            candidates = (title,)
        else:
            tokens = re.findall(r"\w+", title.casefold())
            head = next((index for index, word in enumerate(tokens) if OCCUPATION.fullmatch(word)), None)
            candidates = () if head is None else (" ".join(tokens[max(0, head - 1):head + 1]),)
        for term in candidates:
            terms.setdefault(term.casefold(), term)
        if len(terms) >= 2:
            break
    return tuple(terms.values())[:2]


@dataclass(frozen=True)
class ExperienceRange:
    minimum: int
    maximum: int | None = None

    def assess(self, months: int) -> tuple[float, str]:
        if self.maximum is not None:
            target = f"listing range {self.minimum}–{self.maximum} months"
        elif self.minimum:
            target = f"listing minimum {self.minimum} months"
        else:
            target = "listing states no minimum experience"
        if months < self.minimum:
            return 0, f"{months} documented months in related roles; below the {target}"
        if self.maximum is not None and months > self.maximum:
            return 0.5, f"{months} documented months in related roles; above the {target}"
        relation = f"within the {target}" if self.maximum is not None else target
        return 1, f"{months} documented months in related roles; {relation}"


def experience_range(label: str | None) -> ExperienceRange | None:
    if not label:
        return None
    label = label.strip().casefold()
    if label in {"fresher", "freshers", "no experience required"}:
        return ExperienceRange(0)
    coded = re.fullmatch(r"(?:(gt|gte|lt|lte)_)?(\d+)(?:_to)?(?:_(\d+))?_(years?|months?)", label)
    if coded:
        operator, lower, upper, unit = coded.groups()
        if upper is not None and (operator is not None or int(upper) < int(lower)):
            return None
        multiplier = 12 if unit.startswith("year") else 1
        minimum = int(lower) * multiplier
        if operator in {"lt", "lte"}:
            maximum = minimum - (operator == "lt")
            return ExperienceRange(0, maximum) if maximum >= 0 else None
        return ExperienceRange(
            minimum + (operator == "gt"),
            int(upper) * multiplier if upper is not None else None,
        )
    match = re.fullmatch(r"(\d+)(?:\s*[-–—]\s*(\d+)|\+)?\s*(years?|yrs?|months?|mos?)", label)
    if not match:
        return None
    lower, upper, unit = match.groups()
    if upper is not None and int(upper) < int(lower):
        return None
    multiplier = 12 if unit.startswith("y") else 1
    return ExperienceRange(int(lower) * multiplier, int(upper) * multiplier if upper is not None else None)


def is_internship(title: str) -> bool:
    return re.search(r"\b(?:intern|internship|apprentice|apprenticeship)\b", title, re.I) is not None


def expiry_date(listing: dict) -> date | None:
    try:
        return date.fromisoformat((listing["expiry"] or "")[:10])
    except ValueError:
        return None


def browse_listings(listings: list[dict], keyword: str, today: date, limit: int = 10) -> list[dict]:
    preferred = role_key(keyword)
    active = [
        listing for listing in listings
        if (expires := expiry_date(listing)) is None or expires >= today
    ]
    if preferred:
        active.sort(key=lambda listing: role_key(listing["title"]) != preferred)
    return active[:limit]


def suggest(profile: Profile, listings: list[dict], *, city: str | None, limit: int, today: date):
    roles_by_key = {}
    for role in profile.roles:
        roles_by_key.setdefault(role_key(role.title), []).append(role)
    shortlist = []
    by_id = {}
    expiry_unknown = set()
    for listing in listings:
        expiry = expiry_date(listing)
        if expiry is not None and expiry < today:
            continue
        if expiry is None:
            expiry_unknown.add(listing["id"])
        key = role_key(listing["title"])
        roles = roles_by_key.get(key)
        if not key:
            continue
        strength = 1.0
        if not roles and key in ADJACENT:
            roles = roles_by_key.get(ADJACENT[key])
            strength = 0.65
        if not roles:
            continue
        same_level = [role for role in roles if is_internship(role.title) == is_internship(listing["title"])]
        if not same_level:
            strength = min(strength, 0.5)
            explanation = (
                "The listing is an internship; the related profile roles are not internships."
                if is_internship(listing["title"])
                else "The related profile experience is from internships."
            )
        elif strength == 1:
            explanation = f"Same role family in profile and listing ({listing['title']})."
        else:
            explanation = "Related role family. Review the specific responsibilities."
        features = {"role": Evidence(strength, explanation, 0.9)}
        if city and listing["city"]:
            features["preferences"] = Evidence(
                float(listing["city"].casefold() == city.casefold()), f"Listing city: {listing['city']}",
            )
        required = experience_range(listing["experience_text"])
        periods = [(role.start, role.end) for role in (same_level or roles)
                   if role.start and ((role.end and role.end >= role.start) or role.current)]
        if required is not None and periods:
            months = experience_months(periods, as_of=today)
            fit, detail = required.assess(months)
            features["experience"] = Evidence(fit, detail, 0.85 if strength == 1 else 0.7)
        # Scraped job text may omit requirements. Keep these suggestions tentative.
        requirements = [Requirement("validate_listing", "Employer requirements and listing status")]
        qualification_parts = [part.strip() for part in (listing["qualification_text"] or "").split("/")]
        qualification = " / ".join(
            part for part in qualification_parts
            if part and not re.search(r"\b(?:female|male|women|men|gender)\b", part, re.I)
        )
        if qualification:
            requirements.append(Requirement("qualification", qualification))
        shortlist.append(ShortlistEntry(Job(listing["id"], listing["title"], tuple(requirements)), features, {}))
        by_id[listing["id"]] = listing
    return [
        (match, by_id[match.job_id], match.job_id in expiry_unknown)
        for match in rank_shortlist(shortlist, limit=limit)
    ]
