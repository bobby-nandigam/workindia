"""Synthetic profiles and job data for offline recommendation demos."""

from contextlib import closing
from dataclasses import asdict
from datetime import date

from ..linkedin import normalize_profile
from .catalog import connect, import_records, list_jobs
from .suggestions import suggest

PROFILES = {
    "software": "Software Engineer",
    "delivery": "Delivery Partner",
    "warehouse": "Warehouse Associate",
}

# Use the external format so the demo exercises the same normalization path.
DEMO_JOBS = [
    {
        "job_id": 1,
        "profile_job_title": "Python Developer",
        "branch_company_name": "Demo Software Studio",
        "branch_location_city_name": "Hyderabad",
        "job_experience": "1-3 years",
        "profile_salary_structure": "₹35,000–₹50,000 per month",
    },
    {
        "job_id": 2,
        "profile_job_title": "Backend Developer",
        "branch_company_name": "Demo Cloud Services",
        "branch_location_city_name": "Hyderabad",
        "job_experience": "2 years",
    },
    {
        "job_id": 3,
        "profile_job_title": "Delivery Executive",
        "branch_company_name": "Demo Local Logistics",
        "branch_location_city_name": "Hyderabad",
        "job_experience": "Fresher",
        "profile_qualification_required": "Valid driving licence",
    },
    {
        "job_id": 4,
        "profile_job_title": "Warehouse Associate",
        "branch_company_name": "Demo Distribution Centre",
        "branch_location_city_name": "Hyderabad",
        "job_experience": "6 months",
    },
]


def demo_results(selected: str, today: date) -> dict:
    city = "Hyderabad"
    with closing(connect(":memory:")) as catalog:
        import_records(catalog, DEMO_JOBS)
        listings = list_jobs(catalog, city, 100)
    profiles = PROFILES.items() if selected == "all" else [(selected, PROFILES[selected])]
    results = {}
    for name, title in profiles:
        profile = normalize_profile([{
            "experience": [{
                "position": title,
                "startDate": {"month": "Jan", "year": 2023},
                "endDate": {"month": "Dec", "year": 2025},
            }],
        }])
        matches = suggest(profile, listings, city=city, limit=10, today=today)
        results[name] = {
            "profile_role": title,
            "suggestions": [
                {"listing": listing, "match": asdict(match), "expiry_unknown": expiry_unknown}
                for match, listing, expiry_unknown in matches
            ],
        }
    return {"source": "synthetic_demo", "city": city, "profiles": results}
