from datetime import date
from unittest import TestCase

from recruitment.experience import experience_months
from recruitment.matching import (
    Eligibility, GateStatus, Job, Requirement, ShortlistEntry, evaluate, rank_shortlist,
)
from recruitment.scoring import Evidence, MATCH_WEIGHTS, profile_readiness, weighted_score


class ScoringTests(TestCase):
    def test_only_observed_dimensions_contribute(self):
        result = profile_readiness({"skills": Evidence(0.8, "project"), "experience": Evidence(0.6, "work")})
        self.assertEqual(result.value, 71.11)
        self.assertEqual(result.coverage, 0.4737)
        self.assertAlmostEqual(sum(x.points or 0 for x in result.breakdown), 640 / 9)

    def test_no_evidence_leaves_score_unset(self):
        self.assertIsNone(profile_readiness({}).value)

    def test_invalid_evidence(self):
        with self.assertRaises(ValueError):
            Evidence(float("nan"), "fixture")
        with self.assertRaises(ValueError):
            Evidence(1, " ")

    def test_inapplicable_features_leave_denominator(self):
        result = weighted_score({"a": 1, "b": 1}, {"a": Evidence(0.5, "source")}, inapplicable=frozenset({"b"}))
        self.assertEqual((result.value, result.coverage), (50, 1))


class MatchingTests(TestCase):
    features = {key: Evidence(0.9, "fixture") for key in MATCH_WEIGHTS}
    job = Job("j1", "Backend engineer", (Requirement("cert", "Required certification"),))

    def test_unknown_gate_cannot_be_qualified(self):
        match = evaluate(ShortlistEntry(self.job, self.features, {}))
        self.assertEqual(match.eligibility, Eligibility.POTENTIAL)
        self.assertIn("Required certification: not demonstrated", match.gaps)

    def test_failed_gate_excludes_high_score_job(self):
        entry = ShortlistEntry(self.job, self.features, {"cert": GateStatus.FAIL})
        self.assertEqual(evaluate(entry).score.value, 90)
        self.assertEqual(rank_shortlist([entry]), [])

    def test_pass_and_low_fit_is_stretch(self):
        features = {key: Evidence(0.3, "fixture") for key in MATCH_WEIGHTS}
        self.assertEqual(evaluate(ShortlistEntry(self.job, features, {"cert": GateStatus.PASS})).eligibility, Eligibility.STRETCH)

    def test_sparse_evidence_does_not_outrank_qualified(self):
        sparse = ShortlistEntry(Job("j2", "Sparse"), {"role": Evidence(1, "fixture")}, {})
        full = ShortlistEntry(self.job, self.features, {"cert": GateStatus.PASS})
        self.assertEqual([item.job_id for item in rank_shortlist([sparse, full])], ["j1", "j2"])

    def test_shortlist_is_bounded(self):
        entry = ShortlistEntry(Job("j2", "Backend engineer"), self.features, {})
        with self.assertRaisesRegex(ValueError, "1,000"):
            rank_shortlist([entry] * 1001)


class ExperienceTests(TestCase):
    def test_overlaps_and_gaps(self):
        intervals = [
            (date(2022, 1, 1), date(2022, 6, 1)),
            (date(2022, 5, 1), date(2022, 8, 1)),
            (date(2023, 1, 1), None),
        ]
        self.assertEqual(experience_months(intervals, as_of=date(2023, 4, 1)), 12)


class CompatibilityCalibrationTests(TestCase):
    def test_title_and_city_do_not_display_a_perfect_match(self):
        entry = ShortlistEntry(Job("12155185", "Software Developer"), {
            "role": Evidence(1, "Recorded software role", 0.9),
            "preferences": Evidence(1, "City matches"),
        }, {})
        result = evaluate(entry)
        self.assertIsNone(result.score.value)
        self.assertEqual(result.score.coverage, 0.25)
        self.assertEqual(result.eligibility, Eligibility.POTENTIAL)

    def test_missing_dimensions_do_not_inflate_numeric_score(self):
        entry = ShortlistEntry(Job("example", "Backend Engineer"), {
            "required_skills": Evidence(1, "Skill evidence"),
            "experience": Evidence(1, "Work history"),
        }, {})
        score = evaluate(entry).score
        self.assertEqual(score.value, 75)
        self.assertEqual(score.coverage, 0.5)
        self.assertAlmostEqual(sum(item.points for item in score.breakdown), 75)

    def test_complete_low_reliability_evidence_withholds_score(self):
        entry = ShortlistEntry(Job("example", "Backend Engineer"), {
            key: Evidence(1, "Unconfirmed evidence", 0.3) for key in MATCH_WEIGHTS
        }, {})
        self.assertIsNone(evaluate(entry).score.value)
