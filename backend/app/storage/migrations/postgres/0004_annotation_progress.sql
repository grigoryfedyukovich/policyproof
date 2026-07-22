ALTER TABLE benchmark_case_annotations
    ADD COLUMN IF NOT EXISTS disposition TEXT NULL;
ALTER TABLE benchmark_case_annotations
    ADD COLUMN IF NOT EXISTS label_fingerprint TEXT NULL;
ALTER TABLE benchmark_case_adjudications
    ADD COLUMN IF NOT EXISTS disposition TEXT NULL;

CREATE INDEX IF NOT EXISTS idx_case_annotations_project_resolution
    ON benchmark_case_annotations(project_id, case_id, disposition, label_fingerprint);

INSERT INTO schema_migrations (version, applied_at)
VALUES ('0004_annotation_progress', CURRENT_TIMESTAMP::text)
ON CONFLICT (version) DO NOTHING;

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
