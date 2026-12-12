BEGIN;
DO $$
DECLARE
    candidate uuid;
    another_candidate uuid;
    employer uuid := gen_random_uuid();
    job uuid;
    source uuid;
    snapshot uuid;
    skill bigint;
    configuration bigint;
    interaction uuid := gen_random_uuid();
BEGIN
    INSERT INTO profile.candidates(subject_id) VALUES ('test:one') RETURNING id INTO candidate;
    INSERT INTO profile.candidates(subject_id) VALUES ('test:two') RETURNING id INTO another_candidate;
    INSERT INTO profile.evidence_sources(candidate_id,source_type)
        VALUES (candidate,'manual') RETURNING id INTO source;
    INSERT INTO catalog.skills(slug,display_name) VALUES ('python','Python') RETURNING id INTO skill;
    INSERT INTO profile.candidate_skills VALUES (candidate,skill,source,'demonstrated',2);
    BEGIN
        INSERT INTO profile.candidate_skills VALUES (another_candidate,skill,source,'claimed',NULL);
        RAISE EXCEPTION 'cross-candidate evidence accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        UPDATE profile.candidate_skills SET evidence_level='claimed' WHERE candidate_id=candidate;
        RAISE EXCEPTION 'claimed skill accepted as proficiency';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO profile.evidence_sources(candidate_id,source_type) VALUES (candidate,'pdf');
        RAISE EXCEPTION 'import without consent accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    INSERT INTO catalog.jobs(employer_id,dedupe_key,title,role_family,description,status)
        VALUES (employer,'job-1','Backend engineer','engineering','Build APIs','open') RETURNING id INTO job;
    BEGIN
        INSERT INTO catalog.jobs(employer_id,dedupe_key,title,role_family,description,status)
            VALUES (employer,'job-1','Backend engineer','engineering','Build APIs','open');
        RAISE EXCEPTION 'duplicate job accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    IF NOT EXISTS (SELECT FROM catalog.jobs WHERE id=job AND search_document @@ to_tsquery('simple','backend')) THEN
        RAISE EXCEPTION 'document generation failed';
    END IF;
    INSERT INTO matching.embedding_models VALUES ('test-model','fixture',384);
    INSERT INTO matching.job_embeddings
        VALUES (job,'test-model',1,decode(repeat('aa',32),'hex'),array_fill(1::real, ARRAY[384])::halfvec);
    SELECT id INTO STRICT configuration FROM matching.scoring_configurations
        WHERE role_family='default' AND score_kind='compatibility' AND version=1;
    INSERT INTO matching.recommendations(candidate_id,candidate_revision,job_id,job_revision,
        config_id,model_key,compatibility,coverage,confidence,eligibility)
        VALUES (candidate,1,job,1,configuration,'test-model',84,0.9,0.8,'qualified')
        RETURNING id INTO snapshot;
    INSERT INTO matching.recommendation_explanations VALUES (snapshot,'[]','[]','[]','[]');
    INSERT INTO feedback.user_interactions(event_id,candidate_id,job_id,recommendation_id,kind,occurred_at,impression_position)
        VALUES (interaction,candidate,job,snapshot,'impression',now(),1);
    DELETE FROM matching.recommendations WHERE id=snapshot;
    IF NOT EXISTS (SELECT FROM feedback.user_interactions
        WHERE event_id=interaction AND recommendation_id IS NULL) THEN
        RAISE EXCEPTION 'snapshot expiry detached or removed feedback incorrectly';
    END IF;
    DELETE FROM profile.candidates WHERE id=candidate;
    IF EXISTS (SELECT FROM profile.candidate_skills WHERE candidate_id=candidate)
        OR EXISTS (SELECT FROM feedback.user_interactions WHERE candidate_id=candidate)
        OR EXISTS (SELECT FROM profile.evidence_sources WHERE candidate_id=candidate) THEN
        RAISE EXCEPTION 'candidate erasure left dependent data';
    END IF;
END
$$;
ROLLBACK;
