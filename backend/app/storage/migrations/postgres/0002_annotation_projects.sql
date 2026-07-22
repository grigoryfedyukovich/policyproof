CREATE TABLE IF NOT EXISTS annotation_projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    benchmark_root TEXT NOT NULL,
    corpus_root TEXT NOT NULL,
    benchmark_manifest_sha256 TEXT NOT NULL,
    source_corpus_manifest_sha256 TEXT NOT NULL,
    required_annotations_per_case INTEGER NOT NULL,
    status TEXT NOT NULL,
    case_count INTEGER NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS annotation_project_cases (
    project_id TEXT NOT NULL REFERENCES annotation_projects(project_id) ON DELETE CASCADE,
    case_id TEXT NOT NULL,
    source_case_id TEXT NOT NULL,
    split TEXT NOT NULL,
    domain_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (project_id, case_id)
);
CREATE INDEX IF NOT EXISTS idx_annotation_cases_project_split
    ON annotation_project_cases(project_id, split, domain_id, case_id);

CREATE TABLE IF NOT EXISTS annotation_assignments (
    assignment_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES annotation_projects(project_id) ON DELETE CASCADE,
    case_id TEXT NOT NULL,
    annotator_id TEXT NOT NULL,
    status TEXT NOT NULL,
    assigned_at TEXT NOT NULL,
    completed_at TEXT NULL,
    UNIQUE(project_id, case_id, annotator_id),
    FOREIGN KEY(project_id, case_id) REFERENCES annotation_project_cases(project_id, case_id)
        ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_annotation_assignments_project_status
    ON annotation_assignments(project_id, status, annotator_id, case_id);

CREATE TABLE IF NOT EXISTS benchmark_case_annotations (
    annotation_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES annotation_projects(project_id) ON DELETE CASCADE,
    assignment_id TEXT NOT NULL UNIQUE REFERENCES annotation_assignments(assignment_id)
        ON DELETE CASCADE,
    case_id TEXT NOT NULL,
    annotator_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, case_id, annotator_id)
);
CREATE INDEX IF NOT EXISTS idx_case_annotations_project_case
    ON benchmark_case_annotations(project_id, case_id, created_at);

CREATE TABLE IF NOT EXISTS benchmark_case_adjudications (
    adjudication_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES annotation_projects(project_id) ON DELETE CASCADE,
    case_id TEXT NOT NULL,
    adjudicator_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, case_id)
);
CREATE INDEX IF NOT EXISTS idx_case_adjudications_project_case
    ON benchmark_case_adjudications(project_id, case_id);
