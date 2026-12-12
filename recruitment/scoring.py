"""Weighted scoring with separate evidence coverage and confidence."""

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite

READINESS_WEIGHTS = {
    "skills": 25, "experience": 20, "projects": 15, "role": 15,
    "domain": 10, "credentials": 5, "achievements": 5,
}
MATCH_WEIGHTS = {
    "required_skills": 30, "experience": 20, "role": 15,
    "domain_projects": 10, "seniority": 10, "preferences": 10,
    "preferred_skills": 5,
}


@dataclass(frozen=True)
class Evidence:
    value: float
    source: str
    reliability: float = 1

    def __post_init__(self):
        for value in (self.value, self.reliability):
            if not isfinite(value) or not 0 <= value <= 1:
                raise ValueError("Evidence value and reliability must be between 0 and 1")
        if not self.source.strip():
            raise ValueError("Evidence must identify its source")


@dataclass(frozen=True)
class Contribution:
    dimension: str
    weight: float
    evidence: Evidence | None
    points: float | None


@dataclass(frozen=True)
class Score:
    value: float | None
    coverage: float
    confidence: float
    breakdown: tuple[Contribution, ...]


def weighted_score(
    weights: Mapping[str, float],
    evidence: Mapping[str, Evidence | None],
    *,
    inapplicable: frozenset[str] = frozenset(),
) -> Score:
    if set(evidence) - weights.keys() or inapplicable - weights.keys():
        raise ValueError("Unknown scoring dimension")
    if not weights or any(not isfinite(w) or w <= 0 for w in weights.values()):
        raise ValueError("Weights must be finite and positive")
    applicable = {key: weight for key, weight in weights.items() if key not in inapplicable}
    total = sum(applicable.values())
    observed = sum(weight for key, weight in applicable.items() if evidence.get(key) is not None)
    breakdown = []
    confidence_mass = 0.0
    for key, weight in applicable.items():
        item = evidence.get(key)
        points = None
        if item is not None:
            points = 100 * weight * item.value / observed
            confidence_mass += weight * item.reliability
        breakdown.append(Contribution(key, weight, item, points))
    return Score(
        round(sum(item.points or 0 for item in breakdown), 2) if observed else None,
        round(observed / total, 4) if total else 0,
        round(confidence_mass / total, 4) if total else 0,
        tuple(breakdown),
    )


def profile_readiness(evidence: Mapping[str, Evidence | None]) -> Score:
    return weighted_score(READINESS_WEIGHTS, evidence)


def compatibility_score(
    evidence: Mapping[str, Evidence | None],
    *,
    inapplicable: frozenset[str] = frozenset(),
) -> Score:
    """Shrink the observed fit toward neutral according to evidence reliability."""
    observed = weighted_score(MATCH_WEIGHTS, evidence, inapplicable=inapplicable)
    total = sum(item.weight for item in observed.breakdown)
    if observed.coverage < 0.45 or observed.confidence < 0.4:
        return Score(
            None, observed.coverage, observed.confidence,
            tuple(Contribution(item.dimension, item.weight, item.evidence, None)
                  for item in observed.breakdown),
        )
    breakdown = []
    for item in observed.breakdown:
        value = 0.5
        if item.evidence is not None:
            value += item.evidence.reliability * (item.evidence.value - 0.5)
        breakdown.append(Contribution(
            item.dimension, item.weight, item.evidence, 100 * item.weight * value / total,
        ))
    return Score(
        round(sum(item.points for item in breakdown), 2),
        observed.coverage, observed.confidence, tuple(breakdown),
    )
