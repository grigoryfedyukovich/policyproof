# Repository-local agent skills

PolicyProof stores reusable agent workflows below `.agents/skills`.

## Checkpointed neurosymbolic engineering

Path:

```text
.agents/skills/checkpointed-neurosymbolic-engineering/
```

The skill documents the recurring engineering process used by the project:

- checkpoint scoping and vertical-slice delivery;
- deterministic validation and evidence packaging;
- code-review remediation with regression tests;
- synthetic corpus and benchmark governance;
- external specification maintenance;
- exact tagged-history reconstruction from checkpoint archives.

`SKILL.md` is the entry point. Supporting task guides and templates are kept in sibling directories and listed by `manifest.txt`. The skill is intentionally repository-local so it evolves alongside the architecture and release process it describes.
