import io
import json
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit

from recruitment.apify import SourceError
from recruitment.jobs.catalog import connect, import_records, list_jobs
from recruitment.jobs.suggestions import suggest
from recruitment.jobs.workindia import fetch_jobs
from recruitment.linkedin import PROFILE_MODE, fetch_profile, normalize_profile

FIXTURES = Path(__file__).parent / "fixtures"


class StubApify:
    def __init__(self, records):
        self.records = records

    def open(self, request, timeout):
        self.request = request
        return io.BytesIO(json.dumps(self.records).encode())


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


class JobSourceTests(TestCase):
    def test_workindia_request(self):
        records = fixture("workindia.synthetic.json")
        apify = StubApify(records)
        self.assertEqual(fetch_jobs(
            "test-token", city="Hyderabad", keyword="delivery", url=None, limit=1,
            max_pages=2, max_charge=Decimal("0.10"), opener=apify,
        ), records[:1])
        request = apify.request
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(request.get_method(), "POST")
        self.assertIn("shahidirfan~workindia-jobs-scraper", request.full_url)
        params = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(params["maxTotalChargeUsd"], ["0.10"])
        self.assertNotIn("test-token", request.full_url)
        self.assertEqual(json.loads(request.data)["results_wanted"], 1)

    def test_catalog_dedupe_stale_write_and_allowlist(self):
        records = fixture("workindia.synthetic.json")
        records[0]["contact_phone"] = "ignore me"
        with closing(connect(":memory:")) as catalog:
            self.assertEqual(import_records(catalog, records)["written"], 2)
            self.assertEqual(import_records(catalog, records)["unchanged"], 2)
            older = {**records[0], "collected_at": "2026-12-10T10:00:00Z", "profile_job_title": "Older"}
            self.assertEqual(import_records(catalog, [older])["unchanged"], 1)
            self.assertEqual(import_records(catalog, [{"job_id": True}])["invalid"], 1)
            jobs = list_jobs(catalog, "hyderabad", 10)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["title"], "Delivery Executive")
        self.assertNotIn("contact_phone", jobs[0])

    def test_linkedin_no_email_and_identity(self):
        records = fixture("linkedin.synthetic.json")
        apify = StubApify(records)
        profile = fetch_profile("test-token", "https://www.linkedin.com/in/synthetic-example/",
                                max_charge=Decimal("0.10"), opener=apify)
        self.assertEqual(profile.roles[0].start, date(2023, 1, 1))
        self.assertEqual(json.loads(apify.request.data), {
            "queries": ["synthetic-example"], "profileScraperMode": PROFILE_MODE,
        })
        self.assertIn("harvestapi~linkedin-profile-scraper", apify.request.full_url)
        with self.assertRaises(SourceError):
            fetch_profile("test-token", "https://www.linkedin.com/in/wrong/",
                          max_charge=Decimal("0.10"), opener=apify)

    def test_profile_to_catalog(self):
        profile = normalize_profile(fixture("linkedin.synthetic.json"))
        jobs = fixture("workindia.synthetic.json")
        expired = {**jobs[0], "job_id": "42", "expiry": "2026-12-10"}
        with closing(connect(":memory:")) as catalog:
            import_records(catalog, [*jobs, expired])
            result = suggest(profile, list_jobs(catalog, None, 10), city="Hyderabad",
                             limit=10, today=date(2026, 12, 12))
        self.assertEqual(len(result), 1)
        match, listing, expiry_unknown = result[0]
        self.assertEqual(match.eligibility.value, "potential")
        self.assertEqual(listing["title"], "Delivery Executive")
        self.assertIn("10th Pass: not demonstrated", match.gaps)
        self.assertTrue(expiry_unknown)

    def test_vague_current_title_uses_specific_recruitment_role(self):
        from recruitment.jobs.suggestions import search_keywords
        profile = normalize_profile([{"experience": [
            {"position": "Talent", "period": "Jan 2026 - Present"},
            {"position": "Senior Talent Acquisition Partner"},
        ]}])
        self.assertEqual(search_keywords(profile, None), ("recruiter", "talent acquisition"))
        with closing(connect(":memory:")) as catalog:
            import_records(catalog, [{
                "job_id": 55, "profile_job_title": "HR Recruiter",
                "branch_location_city_name": "Hyderabad",
            }])
            result = suggest(profile, list_jobs(catalog, None, 10), city="Hyderabad",
                             limit=10, today=date(2026, 12, 12))
        self.assertEqual(result[0][0].title, "HR Recruiter")

    def test_compound_ai_title_searches_and_matches_underlying_role(self):
        from recruitment.jobs.suggestions import search_keywords
        profile = normalize_profile([{"experience": [
            {"position": "Applied AI Architecture Leader, Financial Services"},
        ]}])
        self.assertEqual(search_keywords(profile, None), ("ai engineer", "machine learning"))
        self.assertEqual(search_keywords(profile, "AI architect"), ("AI architect",))
        with closing(connect(":memory:")) as catalog:
            import_records(catalog, [
                {"job_id": 10, "profile_job_title": "Generative AI Engineer"},
                {"job_id": 11, "profile_job_title": "Accountant"},
            ])
            result = suggest(profile, list_jobs(catalog, None, 10), city=None,
                             limit=10, today=date(2026, 12, 12))
        self.assertEqual([item[0].title for item in result], ["Generative AI Engineer"])

    def test_workindia_experience_codes_provide_score_without_gender_signals(self):
        from recruitment.jobs.suggestions import ExperienceRange, experience_range

        codes = {
            "0_6_months": ExperienceRange(0, 6), "1_2_years": ExperienceRange(12, 24),
            "gt_2_years": ExperienceRange(25), "gte_2_years": ExperienceRange(24),
            "lt_2_years": ExperienceRange(0, 23), "2_1_years": None,
            "1–2 years": ExperienceRange(12, 24),
        }
        for code, expected in codes.items():
            with self.subTest(code=code):
                self.assertEqual(experience_range(code), expected)
        profile = normalize_profile([{"experience": [{
            "position": "Software Engineer",
            "startDate": {"month": "Sep", "year": 2024},
            "period": "Sep 2024 - Present",
        }]}])
        with closing(connect(":memory:")) as catalog:
            import_records(catalog, [{
                "job_id": 11183814,
                "profile_job_title": "Associate Software Developer",
                "branch_location_city_name": "Hyderabad",
                "job_experience": "1_2_years",
                "profile_qualification_required": "Graduate / Female Only",
            }])
            result = suggest(profile, list_jobs(catalog, "Hyderabad", 10), city="Hyderabad",
                             limit=10, today=date(2026, 12, 12))
        match = result[0][0]
        self.assertEqual(match.score.value, 61.75)
        self.assertEqual(match.score.coverage, 0.45)
        experience = next(item.evidence for item in match.score.breakdown if item.dimension == "experience")
        self.assertEqual(experience.value, 0.5)
        self.assertIn("28 documented months", experience.source)
        self.assertIn("above the listing range 12–24 months", experience.source)
        self.assertIn("Graduate: not demonstrated", match.gaps)
        self.assertFalse(any("Female" in message for message in match.gaps))

    def test_internship_and_bounded_experience_are_not_exact_matches(self):
        profile = normalize_profile([{"experience": [{
            "position": "Software Engineer", "startDate": {"year": 2024, "month": "Feb"},
            "period": "Feb 2024 - Present",
        }]}])
        with closing(connect(":memory:")) as catalog:
            import_records(catalog, [{
                "job_id": 9064507,
                "profile_job_title": "Full Stack Developer Intern",
                "branch_location_city_name": "Hyderabad",
                "job_experience": "0_6_months",
            }])
            result = suggest(profile, list_jobs(catalog, "Hyderabad", 10), city="Hyderabad",
                             limit=10, today=date(2026, 12, 12))
        match = result[0][0]
        features = {item.dimension: item.evidence for item in match.score.breakdown if item.evidence}
        self.assertEqual(features["preferences"].value, 1)
        self.assertEqual(features["role"].value, 0.5)
        self.assertEqual(features["experience"].value, 0.5)
        self.assertIn("35 documented months", features["experience"].source)
        self.assertIn("above the listing range 0–6 months", features["experience"].source)
