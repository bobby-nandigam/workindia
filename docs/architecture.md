# Architecture and implementation plan

## Services and ownership

```mermaid
flowchart LR
    Client --> Edge[Gateway and OIDC]
    Edge --> Profile[Candidate Profile API]
    Edge --> Catalog[Job Catalog API]
    Edge --> Match[Matching API]
    Edge --> Feedback[Feedback API]
    Profile --> P[(Profile schema)]
    Catalog --> C[(Catalog schema)]
    Feedback --> F[(Feedback schema)]
    Profile --> O[(Transactional outbox)]
    Catalog --> O
    O --> Workers[Parsing and embedding workers]
    Workers --> Search[(Search projections)]
    Match --> Search
    Match --> R[(Versioned recommendation snapshots)]
```

Each service owns its writes. Start with separate FastAPI process types and Python domain packages, colocated on one host for the pilot. Put use cases between transport and storage, program to repository and encoder interfaces, and keep pure scoring independent of both SQL and FastAPI. In Phase 1, logical schemas share PostgreSQL and use cross-schema foreign keys for lifecycle consistency. If a service moves to another database, replace its cross-database references with versioned events, tombstones and reconciliation before cutover. No distributed transaction is needed on a recommendation read.

The outbox is written in the same transaction as the source revision. A relay leases events with SKIP LOCKED, publishes with event ID, and acknowledges after durable delivery. Consumers commit projection and inbox together, check revision, and handle replay or deletion tombstones. Use bounded retry, quarantine on permanent failure, and observable lag. Use Redis for cache, quotas and optionally queue transport after measuring need. The durable outbox remains authoritative.

## Cost and component selection

| Deployment | Assumptions | Planning cost |
|---|---|---|
| Local development | Existing laptop, PostgreSQL and local inference | $0 incremental hosted spend; CPU and electricity still apply |
| Pilot | One 4–8 vCPU VM, 16 GB RAM, disk and external backups | $30–100/month budget, before tax and operational labor |
| Production | Separate database, search and worker capacity with replicas | Example budget model: 2 × $120 DB + 2 × $85 search + 2 × $45 workers + 2 × $25 API + $100 storage/traffic = $650/month. Replace assumptions with regional quotes and benchmarks. |

These are planning inputs. Use regional hosting and applicable data residency requirements when obtaining actual quotes. Compute cost/1,000 as attributed monthly infrastructure spend divided by billable workload requests, multiplied by 1,000. At 1 million recommendation requests and $650/month attributed spend the example is $0.65/1,000. Paid LLM spend is $0 in the default design. [Example infrastructure pricing](https://www.hetzner.com/cloud/).

Use PostgreSQL for transactions, pgvector for ANN and a separate Lucene-compatible BM25 projection once tested at the target size. Start with simple PostgreSQL full-text search in development. Keep embeddings CPU-first, normalize and deduplicate deterministic text with a model-versioned hash, and process unique inputs in batches. Evaluate ONNX int8 against float32. Model candidates:

| Model | License and scope | Evaluation role |
|---|---|---|
| [MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) | Apache 2.0, English, 384 dimensions | CPU baseline |
| [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) | MIT, multilingual, 384 dimensions | Leading multilingual candidate; use query/passage prefixes |
| [BGE-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) | MIT, English, 384 dimensions | English relevance challenger |

Measure warm and cold p50/p95 latency, RSS, batch throughput and bilingual retrieval metrics on the same CPU and labeled English/Hindi/Telugu/Tamil sets. Keep the simplest model meeting the per-language quality floor. No model is selected yet. Parse PDF/DOCX and user-supplied LinkedIn exports locally with deterministic layout/date/skill extraction, then optional lightweight NLP. Fetch authorized GitHub evidence through constrained provider APIs. Require candidates to confirm inferred facts. Do not fetch arbitrary URLs server-side in the default flow.

## Scoring and matching math

Readiness = 100 × sum(w_i × f_i) / sum(w_i) over observed, applicable dimensions. Feature values are bounded to [0,1]. Coverage = observed applicable weight / total applicable weight. Confidence = sum(w_i × evidence_reliability_i) / total applicable weight, with unknown features contributing zero confidence. Return null if observed weight is zero, and expose each raw value, applied weight, reliability, evidence reference and configuration version. No career-gap penalty. Combine overlapping verified experience intervals by union and compute role-relevant months separately. A skill mention establishes a claimed skill; proficiency requires attributable work, project or assessment evidence.

Readiness weights are skills 25, relevant work 20, projects 15, target-role alignment 15, domain 10, relevant credentials 5 and achievements 5. The suggested 5 points of profile completeness are shown separately as a data coverage indicator. For example, only skills (0.8) and work (0.6) yield 71.1 with 45/95 observed coverage. Suppress conclusions when confidence is insufficient. Role-family configs set applicable dimensions, experience caps and evidence rubrics.

Compatibility = 100 × sum(w_i × [0.5 + r_i × (f_i − 0.5)]) / sum(w_i) over all applicable dimensions. Unknowns have reliability r_i = 0 and contribute the neutral prior. Withhold the number below 45% coverage or 40% confidence. Qualified still requires at least 60% coverage, 50% confidence and passing mandatory checks. Compatibility weights are required skills 30, relevant experience 20, title/role 15, domain/projects 10, seniority 10, work and compensation preference fit 10, preferred skills 5. Preference fit computes the mean of known applicable location, work mode, salary and employment type features. Mandatory requirements produce PASS, UNKNOWN or FAIL from explicit evidence independently of score. Qualified requires all PASS and sufficient fit/coverage. Potential means a requirement or fit is unresolved. Stretch means all hard gates pass but weighted fit is below the target. Fail means not eligible and is suppressed from recommendations. Unknown evidence is worded as “not demonstrated”. Explanations derive from feature contributions and requirement outcomes, using candidate-correctable citations. Persist exact profile/job/model/config revisions.

Retrieve with structured filters, separate lexical BM25 and vector HNSW lists, and reciprocal rank fusion sum(1/(60 + rank)) over lists. Constrain the merged list to 500–1,000 unique jobs, batch-load selected features and rerank. Recheck publication, current revision and hard gates before serving. Use filtered ANN with iterative scans or segment indexes when selectivity requires it. [pgvector indexing and filtering](https://github.com/pgvector/pgvector).

## Scaling and evaluation

Size for 1M profiles, 10M listings, and a target 200 requests/s with burst testing. At 384 dimensions, 10M half-precision vectors have 7.68 GB of raw value payload before indexes, metadata, backups and replication. Measure actual bytes and filtered ANN recall before sizing memory. Use pooled connections, keyset cursors, tenant and principal rate limits, bounded candidate sets, and cache keys by profile revision, model, scoring version and catalog generation. Revalidate cached listings for closure and eligibility. Regenerate dirty inputs only, precompute active cohorts with a fixed budget, and bound outbox batches and retries. Archive closed listings and age interactions by event time with partition maintenance once production volume warrants it.

Initial SLO targets are p95 <250 ms warm and <750 ms cold at 200 requests/s, 99.9% successful valid requests, and p95 <5 minutes from ingestion to searchable update. Record CPU, peak RSS, index size, freshness lag, throughput and cost. Require a full 10M-job/1M-profile mixed read/write soak and a backup/restore test before claiming capacity. Evaluate Precision@10, Recall@50, NDCG@10, MRR and eligible coverage against assessor labels. Use temporal and employer splits and report per-language quality. Capture impressions and position, clicks, saves, applications, invitations, rejections and explicit quality. Treat missing outcomes as unknown. Compare logistic regression, gradient boosting and LambdaMART against the weighted baseline with position-aware evaluation and a controlled trial on qualified applications and satisfaction.

## Privacy and operational policy

Require purpose-specific consent for imports, encrypted upload storage and transport, short-lived artifact access, coarse location, least privilege and pseudonymized analytics. Proposed policies are 7 days for raw resumes, 30 days for recommendation snapshots and 90 days for identifiable interaction events, subject to policy and legal review. Erasure removes DB rows and emits tombstones before purge, deletes object/projection/cache data, and is reapplied after restores. Keep unstructured PII out of events and explanations. Exclude protected characteristics and prestige signals from extraction and ranking. Audit feature proxies and subgroup errors without inferring sensitive attributes. Validate jurisdiction-specific controls and effective dates before production. [India DPDP Rules Gazette](https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf).

## Delivery sequence

1. Foundation: schema, migration, version constraints, data ownership, contracts, database tests and a baseline benchmark.
2. Candidate intelligence: sandboxed parsers, source provenance, edits and consent. Compare skill and date extraction on labeled multilingual fixtures.
3. Job ingestion: employer-scoped idempotency, normalization and search projection. Test duplicate races and ingest/close throughput.
4. Readiness: role-family configuration and evidence-aware scoring. Test missing information, overlap and deterministic outputs.
5. Hybrid search: lexical and vector projections, model bake-off and bounded reranking. Measure Recall@50 and cold/warm latency.
6. Recommendations: snapshots, cursors and template explanations. Verify eligibility, feature attribution and revision/cache consistency.
7. Feedback: audited exposure and outcome events, offline ranker and controlled evaluation.
8. Scale: representative generators, mixed load and soak, cost/1,000, failover and recovery drills.
9. Release: OIDC, authorization, per-service DB roles, retention jobs, monitoring and staged deployment. Each phase ships API docs, tests and benchmark results before promotion.
