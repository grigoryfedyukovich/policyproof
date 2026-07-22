# Repository History Reconstruction

## Goal

Create a concise, exact, tagged Git history from checkpoint archives.

## Procedure

1. Verify every archive checksum.
2. Extract each archive into a read-only staging directory.
3. Exclude only caches and generated interpreter artifacts.
4. Use one commit per checkpoint unless the user asks for finer granularity.
5. Synchronize the whole checkpoint tree with deletion enabled.
6. Commit exact additions, modifications, and deletions.
7. Add annotated tags.
8. Generate a source manifest and exact file-change CSV.
9. Run `git gc`.
10. Report working-tree and `.git` sizes separately.
11. Do not add a remote or push automatically.

## Large data

Keep generators and manifests in Git. Use LFS, release assets, or object storage for large shards when repository policy requires it.
