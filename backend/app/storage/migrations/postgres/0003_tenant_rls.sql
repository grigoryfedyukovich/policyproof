-- PolicyProof checkpoint 0.10: defense-in-depth tenant isolation.
-- Application requests set policyproof.tenant_id transaction-locally. Privileged
-- maintenance tasks set policyproof.bypass_rls=on explicitly.

CREATE OR REPLACE FUNCTION policyproof_bypass_rls()
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
AS $$
    SELECT COALESCE(current_setting('policyproof.bypass_rls', true), '') = 'on'
$$;

CREATE OR REPLACE FUNCTION policyproof_current_tenant()
RETURNS TEXT
LANGUAGE SQL
STABLE
AS $$
    SELECT NULLIF(current_setting('policyproof.tenant_id', true), '')
$$;

CREATE OR REPLACE FUNCTION policyproof_owns(resource_kind TEXT, resource_key TEXT)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT policyproof_bypass_rls()
        OR EXISTS (
            SELECT 1
            FROM resource_tenants rt
            WHERE rt.resource_type = resource_kind
              AND rt.resource_id = resource_key
              AND rt.tenant_id = policyproof_current_tenant()
        )
$$;

REVOKE ALL ON FUNCTION policyproof_owns(TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION policyproof_owns(TEXT, TEXT) TO PUBLIC;

ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON tenants;
CREATE POLICY tenant_isolation ON tenants
    USING (policyproof_bypass_rls() OR tenant_id = policyproof_current_tenant())
    WITH CHECK (policyproof_bypass_rls() OR tenant_id = policyproof_current_tenant());

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS user_isolation ON users;
CREATE POLICY user_isolation ON users
    USING (
        policyproof_bypass_rls()
        OR EXISTS (
            SELECT 1 FROM tenant_memberships tm
            WHERE tm.user_id = users.user_id
              AND tm.tenant_id = policyproof_current_tenant()
        )
    );

ALTER TABLE tenant_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_memberships FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS membership_isolation ON tenant_memberships;
CREATE POLICY membership_isolation ON tenant_memberships
    USING (policyproof_bypass_rls() OR tenant_id = policyproof_current_tenant())
    WITH CHECK (policyproof_bypass_rls() OR tenant_id = policyproof_current_tenant());

ALTER TABLE revoked_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE revoked_tokens FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS revoked_token_isolation ON revoked_tokens;
CREATE POLICY revoked_token_isolation ON revoked_tokens
    USING (policyproof_bypass_rls() OR tenant_id = policyproof_current_tenant())
    WITH CHECK (policyproof_bypass_rls() OR tenant_id = policyproof_current_tenant());

ALTER TABLE resource_tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE resource_tenants FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS resource_tenant_isolation ON resource_tenants;
CREATE POLICY resource_tenant_isolation ON resource_tenants
    USING (policyproof_bypass_rls() OR tenant_id = policyproof_current_tenant())
    WITH CHECK (policyproof_bypass_rls() OR tenant_id = policyproof_current_tenant());

DO $$
DECLARE
    item RECORD;
BEGIN
    FOR item IN
        SELECT * FROM (VALUES
            ('documents', 'DOCUMENT', 'document_id'),
            ('policy_models', 'POLICY_MODEL', 'model_id'),
            ('policy_versions', 'POLICY_VERSION', 'version_id'),
            ('translation_runs', 'TRANSLATION_RUN', 'run_id'),
            ('policy_builds', 'POLICY_BUILD', 'build_id'),
            ('verifications', 'VERIFICATION', 'verification_id'),
            ('answer_refinements', 'REFINEMENT', 'refinement_id'),
            ('policy_test_suites', 'POLICY_TEST_SUITE', 'suite_id'),
            ('annotation_projects', 'ANNOTATION_PROJECT', 'project_id')
        ) AS resources(table_name, resource_type, id_column)
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', item.table_name);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', item.table_name);
        EXECUTE format('DROP POLICY IF EXISTS tenant_resource_isolation ON %I', item.table_name);
        EXECUTE format(
            'CREATE POLICY tenant_resource_isolation ON %I USING (policyproof_owns(%L, %I)) WITH CHECK (policyproof_owns(%L, %I))',
            item.table_name, item.resource_type, item.id_column, item.resource_type, item.id_column
        );
    END LOOP;
END $$;

ALTER TABLE source_spans ENABLE ROW LEVEL SECURITY;
ALTER TABLE source_spans FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS source_span_isolation ON source_spans;
CREATE POLICY source_span_isolation ON source_spans
    USING (policyproof_owns('DOCUMENT', document_id))
    WITH CHECK (policyproof_owns('DOCUMENT', document_id));

ALTER TABLE document_structures ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_structures FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS document_structure_isolation ON document_structures;
CREATE POLICY document_structure_isolation ON document_structures
    USING (policyproof_owns('DOCUMENT', document_id))
    WITH CHECK (policyproof_owns('DOCUMENT', document_id));

ALTER TABLE policy_build_span_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE policy_build_span_jobs FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS span_job_isolation ON policy_build_span_jobs;
CREATE POLICY span_job_isolation ON policy_build_span_jobs
    USING (policyproof_owns('POLICY_BUILD', build_id))
    WITH CHECK (policyproof_owns('POLICY_BUILD', build_id));

ALTER TABLE verification_bundles ENABLE ROW LEVEL SECURITY;
ALTER TABLE verification_bundles FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS verification_bundle_isolation ON verification_bundles;
CREATE POLICY verification_bundle_isolation ON verification_bundles
    USING (policyproof_owns('VERIFICATION', verification_id))
    WITH CHECK (policyproof_owns('VERIFICATION', verification_id));

ALTER TABLE policy_review_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE policy_review_decisions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS review_isolation ON policy_review_decisions;
CREATE POLICY review_isolation ON policy_review_decisions
    USING (policyproof_owns('POLICY_VERSION', version_id))
    WITH CHECK (policyproof_owns('POLICY_VERSION', version_id));

ALTER TABLE policy_test_suite_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE policy_test_suite_runs FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS test_run_isolation ON policy_test_suite_runs;
CREATE POLICY test_run_isolation ON policy_test_suite_runs
    USING (policyproof_owns('POLICY_TEST_SUITE', suite_id))
    WITH CHECK (policyproof_owns('POLICY_TEST_SUITE', suite_id));

ALTER TABLE symbol_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE symbol_embeddings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS symbol_embedding_isolation ON symbol_embeddings;
CREATE POLICY symbol_embedding_isolation ON symbol_embeddings
    USING (policyproof_owns('POLICY_MODEL', model_id))
    WITH CHECK (policyproof_owns('POLICY_MODEL', model_id));

ALTER TABLE annotation_project_cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE annotation_project_cases FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS annotation_case_isolation ON annotation_project_cases;
CREATE POLICY annotation_case_isolation ON annotation_project_cases
    USING (policyproof_owns('ANNOTATION_PROJECT', project_id))
    WITH CHECK (policyproof_owns('ANNOTATION_PROJECT', project_id));

ALTER TABLE annotation_assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE annotation_assignments FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS annotation_assignment_isolation ON annotation_assignments;
CREATE POLICY annotation_assignment_isolation ON annotation_assignments
    USING (policyproof_owns('ANNOTATION_PROJECT', project_id))
    WITH CHECK (policyproof_owns('ANNOTATION_PROJECT', project_id));

ALTER TABLE benchmark_case_annotations ENABLE ROW LEVEL SECURITY;
ALTER TABLE benchmark_case_annotations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS case_annotation_isolation ON benchmark_case_annotations;
CREATE POLICY case_annotation_isolation ON benchmark_case_annotations
    USING (policyproof_owns('ANNOTATION_PROJECT', project_id))
    WITH CHECK (policyproof_owns('ANNOTATION_PROJECT', project_id));

ALTER TABLE benchmark_case_adjudications ENABLE ROW LEVEL SECURITY;
ALTER TABLE benchmark_case_adjudications FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS case_adjudication_isolation ON benchmark_case_adjudications;
CREATE POLICY case_adjudication_isolation ON benchmark_case_adjudications
    USING (policyproof_owns('ANNOTATION_PROJECT', project_id))
    WITH CHECK (policyproof_owns('ANNOTATION_PROJECT', project_id));

ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS audit_event_isolation ON audit_events;
CREATE POLICY audit_event_isolation ON audit_events
    USING (
        policyproof_bypass_rls()
        OR (aggregate_type = 'TENANT' AND aggregate_id = policyproof_current_tenant())
        OR policyproof_owns(aggregate_type, aggregate_id)
    );

INSERT INTO schema_migrations (version, applied_at)
VALUES ('0003_tenant_rls', CURRENT_TIMESTAMP::text)
ON CONFLICT (version) DO NOTHING;
