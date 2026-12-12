"""Compatibility and explanations for a pre-retrieved job shortlist."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from itertools import islice

from .scoring import Evidence, Score, compatibility_score


class GateStatus(str, Enum):
    PASS = "pass"
    UNKNOWN = "unknown"
    FAIL = "fail"


class Eligibility(str, Enum):
    QUALIFIED = "qualified"
    POTENTIAL = "potential"
    STRETCH = "stretch"
    NOT_ELIGIBLE = "not_eligible"


@dataclass(frozen=True)
class Requirement:
    key: str
    label: str


@dataclass(frozen=True)
class Job:
    id: str
    title: str
    mandatory: tuple[Requirement, ...] = ()
    inapplicable: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Gate:
    requirement: Requirement
    status: GateStatus


@dataclass(frozen=True)
class Match:
    job_id: str
    title: str
    eligibility: Eligibility
    score: Score
    mandatory_checks: tuple[Gate, ...]
    positive_matches: tuple[str, ...]
    gaps: tuple[str, ...]


@dataclass(frozen=True)
class ShortlistEntry:
    job: Job
    features: Mapping[str, Evidence | None]
    requirement_checks: Mapping[str, GateStatus]


def evaluate(entry: ShortlistEntry) -> Match:
    job = entry.job
    checks = tuple(
        Gate(requirement, entry.requirement_checks.get(requirement.key, GateStatus.UNKNOWN))
        for requirement in job.mandatory
    )
    if any(not isinstance(gate.status, GateStatus) for gate in checks):
        raise ValueError("Requirement checks must use GateStatus")
    score = compatibility_score(entry.features, inapplicable=job.inapplicable)
    statuses = {gate.status for gate in checks}
    if GateStatus.FAIL in statuses:
        eligibility = Eligibility.NOT_ELIGIBLE
    elif GateStatus.UNKNOWN in statuses or score.value is None or score.coverage < 0.6 or score.confidence < 0.5:
        eligibility = Eligibility.POTENTIAL
    elif score.value < 75:
        eligibility = Eligibility.STRETCH
    else:
        eligibility = Eligibility.QUALIFIED

    positive = [f"{gate.requirement.label}: verified" for gate in checks if gate.status == GateStatus.PASS]
    gaps = [
        f"{gate.requirement.label}: {'not met' if gate.status == GateStatus.FAIL else 'not demonstrated'}"
        for gate in checks if gate.status != GateStatus.PASS
    ]
    for item in score.breakdown:
        label = item.dimension.replace("_", " ")
        if item.evidence is None:
            gaps.append(f"{label}: evidence unavailable")
        elif item.evidence.value >= 0.75:
            positive.append(f"{label}: {item.evidence.source}")
        elif item.evidence.value < 0.5:
            gaps.append(f"{label}: limited fit ({item.evidence.source})")
    return Match(job.id, job.title, eligibility, score, checks, tuple(positive), tuple(gaps))


def rank_shortlist(entries: Iterable[ShortlistEntry], *, limit: int = 20) -> list[Match]:
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    priority = {Eligibility.QUALIFIED: 0, Eligibility.POTENTIAL: 1, Eligibility.STRETCH: 2}
    shortlist = list(islice(entries, 1001))
    if len(shortlist) > 1000:
        raise ValueError("shortlist may contain at most 1,000 jobs")
    results = [evaluate(entry) for entry in shortlist]
    eligible = (match for match in results if match.eligibility in priority)
    return sorted(eligible, key=lambda match: (
        priority[match.eligibility],
        -(match.score.value if match.score.value is not None else -1),
        -match.score.confidence,
        -sum(item.weight * item.evidence.reliability * (item.evidence.value - 0.5)
             for item in match.score.breakdown if item.evidence is not None),
        match.job_id,
    ))[:limit]
