CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    raw_sha256 TEXT NOT NULL,
    normalized_sha256 TEXT NOT NULL,
    normalized_text TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_spans (
    span_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    UNIQUE(document_id, ordinal)
);
CREATE TABLE IF NOT EXISTS document_structures (
    document_id TEXT PRIMARY KEY REFERENCES documents(document_id) ON DELETE CASCADE,
    parser_version TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_models (
    model_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_versions (
    version_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL REFERENCES policy_models(model_id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    status TEXT NOT NULL,
    semantic_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    parent_version_id TEXT NULL REFERENCES policy_versions(version_id),
    actor TEXT NOT NULL,
    note TEXT NULL,
    created_at TEXT NOT NULL,
    published_at TEXT NULL,
    UNIQUE(model_id, version_number)
);
CREATE INDEX IF NOT EXISTS idx_policy_versions_model_status
    ON policy_versions(model_id, status, version_number DESC);
CREATE TABLE IF NOT EXISTS translation_runs (
    run_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    policy_semantic_hash TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    request_json TEXT NOT NULL,
    response_json TEXT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_builds (
    build_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    base_version_id TEXT NULL REFERENCES policy_versions(version_id),
    status TEXT NOT NULL,
    actor TEXT NOT NULL,
    composition_json TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_build_span_jobs (
    job_id TEXT PRIMARY KEY,
    build_id TEXT NOT NULL REFERENCES policy_builds(build_id) ON DELETE CASCADE,
    span_id TEXT NOT NULL REFERENCES source_spans(span_id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    status TEXT NOT NULL,
    raw_output TEXT NULL,
    proposal_json TEXT NULL,
    diagnostics_json TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    lease_owner TEXT NULL,
    lease_expires_at TEXT NULL,
    last_error TEXT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(build_id, span_id)
);
CREATE INDEX IF NOT EXISTS idx_build_span_jobs_build
    ON policy_build_span_jobs(build_id, ordinal);
CREATE TABLE IF NOT EXISTS verifications (
    verification_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    policy_semantic_hash TEXT NOT NULL,
    module_json TEXT NOT NULL,
    claim_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS verification_bundles (
    bundle_id TEXT PRIMARY KEY,
    verification_id TEXT UNIQUE NOT NULL REFERENCES verifications(verification_id)
        ON DELETE CASCADE,
    bundle_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS answer_refinements (
    refinement_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    policy_semantic_hash TEXT NOT NULL,
    question TEXT NOT NULL,
    initial_answer TEXT NOT NULL,
    result_json TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_answer_refinements_model
    ON answer_refinements(model_id, created_at DESC);
CREATE TABLE IF NOT EXISTS policy_review_decisions (
    decision_id TEXT PRIMARY KEY,
    version_id TEXT NOT NULL REFERENCES policy_versions(version_id) ON DELETE CASCADE,
    target_kind TEXT NOT NULL,
    target_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    rationale TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_review_decisions_version_target
    ON policy_review_decisions(version_id, target_kind, target_id, created_at DESC);
CREATE TABLE IF NOT EXISTS policy_test_suites (
    suite_id TEXT PRIMARY KEY,
    version_id TEXT NOT NULL REFERENCES policy_versions(version_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    mandatory INTEGER NOT NULL,
    status TEXT NOT NULL,
    cases_json TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_test_suite_runs (
    run_id TEXT PRIMARY KEY,
    suite_id TEXT NOT NULL REFERENCES policy_test_suites(suite_id) ON DELETE CASCADE,
    version_id TEXT NOT NULL REFERENCES policy_versions(version_id) ON DELETE CASCADE,
    results_json TEXT NOT NULL,
    passed INTEGER NOT NULL,
    runner TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_test_runs_suite_created
    ON policy_test_suite_runs(suite_id, created_at DESC);
CREATE TABLE IF NOT EXISTS tenants (
    tenant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    email TEXT NULL,
    display_name TEXT NULL,
    disabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tenant_memberships (
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    roles_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, user_id)
);
CREATE TABLE IF NOT EXISTS revoked_tokens (
    token_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    expires_at BIGINT NOT NULL,
    revoked_at TEXT NOT NULL,
    actor TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expiry ON revoked_tokens(expires_at);

CREATE TABLE IF NOT EXISTS resource_tenants (
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (resource_type, resource_id)
);
CREATE INDEX IF NOT EXISTS idx_resource_tenants_tenant
    ON resource_tenants(tenant_id, resource_type, resource_id);
CREATE TABLE IF NOT EXISTS symbol_embeddings (
    model_id TEXT NOT NULL,
    policy_semantic_hash TEXT NOT NULL,
    symbol_id TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    vector_json TEXT NOT NULL,
    text_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (model_id, policy_semantic_hash, symbol_id, embedding_model)
);
CREATE TABLE IF NOT EXISTS audit_events (
    sequence BIGSERIAL PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL,
    occurred_at TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    aggregate_type TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    previous_hash TEXT NULL,
    event_hash TEXT NOT NULL
);

INSERT INTO schema_migrations (version, applied_at)
VALUES ('0001_initial', CURRENT_TIMESTAMP::text)
ON CONFLICT (version) DO NOTHING;
