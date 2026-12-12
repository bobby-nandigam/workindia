# API contracts for Phases 2–9

OIDC bearer tokens with issuer, audience and expiry validation. Candidate ownership comes from the token mapping. Employer mutations require the scoped employer role and resource ownership. Analytics requires an explicit analyst scope and minimum aggregation thresholds. Validate bounded strings and arrays, content type and upload size. Use a request ID, redacted structured logs, route latency/error metrics and traces. Use structured problem responses with 400/401/403/404/409/412/422/429/503 as appropriate. Collection endpoints use opaque snapshot-aware keyset cursors and a default/max limit of 20/100. Mutations accept idempotency keys scoped to actor and route, with request hash conflict detection.

| Method and route | Behavior |
|---|---|
| POST /api/v1/candidates/profile | Create or update owned profile. Require expected revision on updates, bump atomically, emit profile update. |
| POST /api/v1/candidates/resume/parse | Accept consented PDF/DOCX multipart, queue isolated extraction, return 202 and task identifier. Candidate reviews extracted evidence before committing it. |
| GET /api/v1/candidates/{id}/score | Read role-family readiness breakdown with coverage, confidence and version. |
| GET /api/v1/candidates/{id}/skills | List normalized claims, evidence and provenance. |
| GET /api/v1/candidates/{id}/recommendations | Ranked, paginated, current and eligible jobs with reasons and limitations. |
| GET /api/v1/jobs/{id}/compatibility/{candidate_id} | Score one public job for the owned candidate and return gate outcomes. |
| POST /api/v1/jobs | Validate structured criteria and employer role; return versioned listing. |
| POST /api/v1/recommendations/feedback | Record typed, deduplicated events tied to a served recommendation and requester. |
| GET /api/v1/recommendations/explain/{id} | Return a historical explanation for the owner with an indication if source revisions changed. |
| GET /api/v1/analytics/matching | Return access-controlled, time-bounded aggregate cohorts. |

Recommendation records include compatibility, eligibility, coverage, confidence, positives, gaps, requirement evaluations and source revisions. Unknown mandatory eligibility must be visible. An expired or unauthorized resource must not leak through a previously cached result. Future supporting endpoints cover parser task status, evidence correction, consent withdrawal and erasure.
