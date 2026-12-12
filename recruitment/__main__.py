"""Run a synthetic example through the actual Python scoring functions."""

import json
from dataclasses import asdict

from .matching import GateStatus, Job, Requirement, ShortlistEntry, rank_shortlist
from .scoring import Evidence, profile_readiness


def main():
    readiness = profile_readiness({
        "skills": Evidence(0.8, "API project with reviewed Python and SQL work", 0.9),
        "experience": Evidence(0.6, "24 months of verified backend experience"),
    })
    features = {
        "required_skills": Evidence(0.9, "Python, FastAPI and PostgreSQL project evidence"),
        "experience": Evidence(0.9, "Work history demonstrates backend API ownership"),
        "role": Evidence(0.95, "Backend engineer role history"),
        "domain_projects": Evidence(0.8, "Built and maintained a service with async workers"),
        "seniority": Evidence(0.75, "Project scope aligns with individual contributor role"),
        "preferences": Evidence(1, "Candidate selected remote work"),
        "preferred_skills": Evidence(0.25, "Deployment evidence does not demonstrate Kubernetes"),
    }
    credential = Requirement("credential", "Required professional credential")
    shortlist = [
        ShortlistEntry(Job("backend-1", "Backend Engineer"), features, {}),
        ShortlistEntry(Job("backend-2", "Regulated Systems Engineer", (credential,)), features, {}),
        ShortlistEntry(
            Job("backend-3", "Credentialed Systems Engineer", (credential,)),
            features, {"credential": GateStatus.FAIL},
        ),
    ]
    print(json.dumps({
        "fixture": "synthetic",
        "readiness": asdict(readiness),
        "recommendations": [asdict(item) for item in rank_shortlist(shortlist)],
    }, indent=2))


if __name__ == "__main__":
    main()
