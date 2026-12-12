BEGIN;
CREATE EXTENSION vector;
CREATE SCHEMA profile;
CREATE SCHEMA catalog;
CREATE SCHEMA matching;
CREATE SCHEMA feedback;
CREATE SCHEMA platform;

CREATE TABLE profile.candidates (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id text UNIQUE NOT NULL,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    target_role text,
    locations text[] NOT NULL DEFAULT '{}',
    work_modes text[] NOT NULL DEFAULT '{}',
    employment_types text[] NOT NULL DEFAULT '{}',
    salary_floor_minor bigint CHECK (salary_floor_minor >= 0),
    salary_currency text CHECK (salary_currency ~ '^[A-Z]{3}$'),
    CHECK ((salary_floor_minor IS NULL) = (salary_currency IS NULL)),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE profile.consents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    purpose text NOT NULL,
    notice_version text NOT NULL,
    granted_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz CHECK (revoked_at >= granted_at),
    UNIQUE (candidate_id, id)
);
CREATE UNIQUE INDEX one_active_consent ON profile.consents(candidate_id, purpose)
    WHERE revoked_at IS NULL;
CREATE TABLE profile.evidence_sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    consent_id uuid,
    source_type text NOT NULL CHECK (source_type IN ('manual','pdf','docx','linkedin_export','github','portfolio')),
    artifact_key text,
    expires_at timestamptz,
    CHECK (source_type = 'manual' OR consent_id IS NOT NULL),
    CHECK (artifact_key IS NULL OR expires_at IS NOT NULL),
    FOREIGN KEY (candidate_id, consent_id) REFERENCES profile.consents(candidate_id, id),
    UNIQUE (candidate_id, id)
);
CREATE INDEX evidence_expiry ON profile.evidence_sources(expires_at) WHERE artifact_key IS NOT NULL;

CREATE TABLE catalog.skills (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slug text NOT NULL UNIQUE,
    display_name text NOT NULL
);
CREATE TABLE catalog.skill_aliases (
    locale text NOT NULL,
    normalized_alias text NOT NULL,
    skill_id bigint NOT NULL REFERENCES catalog.skills,
    PRIMARY KEY (locale, normalized_alias, skill_id)
);
CREATE TABLE profile.candidate_skills (
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    skill_id bigint NOT NULL REFERENCES catalog.skills,
    source_id uuid NOT NULL,
    evidence_level text NOT NULL CHECK (evidence_level IN ('claimed','demonstrated','verified')),
    proficiency smallint CHECK (proficiency BETWEEN 1 AND 5 AND evidence_level <> 'claimed'),
    PRIMARY KEY (candidate_id, skill_id, source_id),
    FOREIGN KEY (candidate_id, source_id) REFERENCES profile.evidence_sources(candidate_id, id) ON DELETE CASCADE
);
CREATE TABLE profile.candidate_experience (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    source_id uuid NOT NULL,
    title text NOT NULL,
    role_family text,
    seniority text,
    domain text,
    start_month date,
    end_month date,
    description text,
    CHECK (start_month IS NULL OR extract(day FROM start_month) = 1),
    CHECK (end_month IS NULL OR extract(day FROM end_month) = 1),
    CHECK (end_month IS NULL OR start_month IS NULL OR end_month >= start_month),
    FOREIGN KEY (candidate_id, source_id) REFERENCES profile.evidence_sources(candidate_id, id) ON DELETE CASCADE
);
CREATE TABLE profile.candidate_projects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    source_id uuid NOT NULL,
    title text NOT NULL,
    domain text,
    description text,
    FOREIGN KEY (candidate_id, source_id) REFERENCES profile.evidence_sources(candidate_id, id) ON DELETE CASCADE
);
CREATE TABLE profile.candidate_education (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    source_id uuid NOT NULL,
    qualification text NOT NULL,
    field text,
    kind text NOT NULL CHECK (kind IN ('education','certificate','license')),
    FOREIGN KEY (candidate_id, source_id) REFERENCES profile.evidence_sources(candidate_id, id) ON DELETE CASCADE
);
CREATE TABLE profile.candidate_achievements (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    source_id uuid NOT NULL,
    statement text NOT NULL,
    FOREIGN KEY (candidate_id, source_id) REFERENCES profile.evidence_sources(candidate_id, id) ON DELETE CASCADE
);
CREATE INDEX experience_source ON profile.candidate_experience(candidate_id, source_id);
CREATE INDEX projects_source ON profile.candidate_projects(candidate_id, source_id);
CREATE INDEX education_source ON profile.candidate_education(candidate_id, source_id);
CREATE INDEX achievements_source ON profile.candidate_achievements(candidate_id, source_id);
CREATE INDEX skills_source ON profile.candidate_skills(candidate_id, source_id);

CREATE TABLE catalog.jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    employer_id uuid NOT NULL,
    dedupe_key text NOT NULL,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    title text NOT NULL,
    role_family text NOT NULL,
    domain text,
    seniority text,
    description text NOT NULL,
    location_code text,
    work_mode text CHECK (work_mode IN ('remote','hybrid','onsite')),
    employment_type text,
    salary_min_minor bigint CHECK (salary_min_minor >= 0),
    salary_max_minor bigint CHECK (salary_max_minor >= salary_min_minor),
    currency text CHECK (currency ~ '^[A-Z]{3}$'),
    CHECK (salary_max_minor IS NULL OR salary_min_minor IS NOT NULL),
    CHECK ((salary_min_minor IS NULL) = (currency IS NULL)),
    status text NOT NULL CHECK (status IN ('draft','open','closed')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    search_document tsvector GENERATED ALWAYS AS
        (setweight(to_tsvector('simple'::regconfig, title), 'A') ||
         setweight(to_tsvector('simple'::regconfig, description), 'B')) STORED,
    UNIQUE (employer_id, dedupe_key)
);
CREATE INDEX open_job_filter ON catalog.jobs(role_family, work_mode, location_code, updated_at DESC, id) WHERE status='open';
CREATE INDEX open_job_search ON catalog.jobs USING gin(search_document) WHERE status='open';
CREATE TABLE catalog.job_requirements (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id uuid NOT NULL REFERENCES catalog.jobs ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('license','credential','experience','location','work_authorization')),
    mandatory boolean NOT NULL,
    criterion jsonb NOT NULL CHECK (jsonb_typeof(criterion)='object')
);
CREATE INDEX requirements_job ON catalog.job_requirements(job_id);
CREATE TABLE catalog.job_skills (
    job_id uuid NOT NULL REFERENCES catalog.jobs ON DELETE CASCADE,
    skill_id bigint NOT NULL REFERENCES catalog.skills,
    priority text NOT NULL CHECK (priority IN ('mandatory','required','preferred')),
    PRIMARY KEY (job_id, skill_id)
);

CREATE TABLE matching.embedding_models (
    model_key text PRIMARY KEY,
    artifact_revision text NOT NULL,
    dimensions smallint NOT NULL CHECK (dimensions=384)
);
CREATE TABLE matching.candidate_embeddings (
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    model_key text NOT NULL REFERENCES matching.embedding_models,
    source_revision bigint NOT NULL CHECK (source_revision > 0),
    content_hash bytea NOT NULL CHECK (octet_length(content_hash)=32),
    embedding halfvec(384) NOT NULL,
    PRIMARY KEY (candidate_id, model_key)
);
CREATE TABLE matching.job_embeddings (
    job_id uuid NOT NULL REFERENCES catalog.jobs ON DELETE CASCADE,
    model_key text NOT NULL REFERENCES matching.embedding_models,
    source_revision bigint NOT NULL CHECK (source_revision > 0),
    content_hash bytea NOT NULL CHECK (octet_length(content_hash)=32),
    embedding halfvec(384) NOT NULL,
    PRIMARY KEY (job_id, model_key)
);
-- Create model-specific partial HNSW indexes after the model bake-off.
CREATE INDEX job_embedding_model ON matching.job_embeddings(model_key);

CREATE TABLE matching.scoring_configurations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    role_family text NOT NULL,
    score_kind text NOT NULL CHECK (score_kind IN ('readiness','compatibility')),
    version integer NOT NULL CHECK (version > 0),
    weights jsonb NOT NULL CHECK (jsonb_typeof(weights)='object'),
    UNIQUE (role_family, score_kind, version)
);
INSERT INTO matching.scoring_configurations(role_family,score_kind,version,weights) VALUES
    ('default','readiness',1,'{"skills":25,"experience":20,"projects":15,"role":15,"domain":10,"credentials":5,"achievements":5}'),
    ('default','compatibility',1,'{"required_skills":30,"experience":20,"role":15,"domain_projects":10,"seniority":10,"preferences":10,"preferred_skills":5}');
CREATE TABLE matching.recommendations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    candidate_revision bigint NOT NULL CHECK (candidate_revision > 0),
    job_id uuid NOT NULL REFERENCES catalog.jobs ON DELETE CASCADE,
    job_revision bigint NOT NULL CHECK (job_revision > 0),
    config_id bigint NOT NULL REFERENCES matching.scoring_configurations,
    model_key text NOT NULL REFERENCES matching.embedding_models,
    compatibility numeric(5,2) CHECK (compatibility BETWEEN 0 AND 100),
    coverage numeric(4,3) NOT NULL CHECK (coverage BETWEEN 0 AND 1),
    confidence numeric(4,3) NOT NULL CHECK (confidence BETWEEN 0 AND coverage),
    eligibility text NOT NULL CHECK (eligibility IN ('qualified','potential','stretch','not_eligible')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '30 days',
    CHECK (expires_at > created_at),
    UNIQUE(candidate_id,job_id,id),
    UNIQUE(candidate_id,job_id,candidate_revision,job_revision,config_id,model_key)
);
CREATE INDEX recommendations_page ON matching.recommendations(candidate_id,candidate_revision,compatibility DESC NULLS LAST,id);
CREATE INDEX recommendations_job ON matching.recommendations(job_id);
CREATE INDEX recommendations_expiry ON matching.recommendations(expires_at);
CREATE TABLE matching.recommendation_explanations (
    recommendation_id uuid PRIMARY KEY REFERENCES matching.recommendations ON DELETE CASCADE,
    features jsonb NOT NULL CHECK (jsonb_typeof(features)='array'),
    mandatory_checks jsonb NOT NULL CHECK (jsonb_typeof(mandatory_checks)='array'),
    positives jsonb NOT NULL CHECK (jsonb_typeof(positives)='array'),
    gaps jsonb NOT NULL CHECK (jsonb_typeof(gaps)='array')
);
CREATE TABLE feedback.user_interactions (
    event_id uuid PRIMARY KEY,
    candidate_id uuid NOT NULL REFERENCES profile.candidates ON DELETE CASCADE,
    recommendation_id uuid,
    job_id uuid NOT NULL REFERENCES catalog.jobs ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('impression','click','save','application','interview_invitation','rejection','quality')),
    impression_position integer CHECK (impression_position > 0),
    quality smallint CHECK (quality BETWEEN 1 AND 5),
    occurred_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((kind = 'impression') = (impression_position IS NOT NULL)),
    CHECK ((kind = 'quality') = (quality IS NOT NULL)),
    FOREIGN KEY (candidate_id,job_id,recommendation_id) REFERENCES matching.recommendations(candidate_id,job_id,id)
        ON DELETE SET NULL (recommendation_id)
);
CREATE INDEX interactions_time ON feedback.user_interactions(occurred_at);
CREATE INDEX interactions_candidate ON feedback.user_interactions(candidate_id,occurred_at DESC);
CREATE INDEX interactions_job ON feedback.user_interactions(job_id);
CREATE INDEX interactions_snapshot ON feedback.user_interactions(candidate_id,job_id,recommendation_id)
    WHERE recommendation_id IS NOT NULL;

CREATE TABLE platform.outbox (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_type text NOT NULL,
    aggregate_type text NOT NULL,
    aggregate_id uuid NOT NULL,
    aggregate_revision bigint NOT NULL CHECK (aggregate_revision > 0),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    ready_at timestamptz NOT NULL DEFAULT now(),
    lease_token uuid,
    leased_until timestamptz,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    delivered_at timestamptz,
    failed_at timestamptz,
    CHECK ((lease_token IS NULL) = (leased_until IS NULL)),
    CHECK (delivered_at IS NULL OR failed_at IS NULL),
    UNIQUE (aggregate_type,aggregate_id,aggregate_revision,event_type)
);
CREATE INDEX outbox_ready ON platform.outbox(ready_at,id) WHERE delivered_at IS NULL AND failed_at IS NULL;
CREATE TABLE platform.consumer_inbox (
    consumer text NOT NULL,
    event_id uuid NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer,event_id)
);
COMMIT;
