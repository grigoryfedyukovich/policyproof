# Checkpoint 0.9 architecture

```text
Content-addressed benchmark package + source corpus
                     |
                     v
           AnnotationProject (tenant-bound)
        DRAFT -> ACTIVE -> FROZEN -> SEALED
                     |
          balanced blind assignment
                     |
          +----------+-----------+
          |                      |
     Annotator A              Annotator B
          |                      |
          +------ independent labels ------+
                     |
            consensus or adjudication
                     |
        content-addressed human export
                     |
        repeated provider certification
                     |
          baseline/candidate drift gate
                     |
          operator release attestation
```

## Trust boundaries

- Case assignment never returns gold labels, earlier annotations, or adjudication outcomes.
- The authenticated principal must match the annotation or adjudication identity.
- Project state transitions are optimistic and audited.
- Export recomputes all file hashes and resolution status.
- Certification comparison operates on immutable certification artifacts.
- Attestation signatures cover every release-relevant field.

## Persistence

SQLite and PostgreSQL store:

- annotation projects;
- imported project cases;
- assignments;
- case annotations;
- adjudications;
- tenant ownership and audit events.

PostgreSQL migration loading is additive and ordered, enabling `0002_annotation_projects.sql` after the existing schema.
