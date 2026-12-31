# Public release workflow

This repository is the publishable source of record. It has its own Git object
database and must never fetch, merge, or attach a development repository as a
remote.

## Initial publication

1. Create the repository from a reviewed archive of tracked files only.
2. Do not copy a source `.git` directory, refs, tags, ignored files, build
   output, runtime configuration, or local data.
3. Stage the complete public tree and run the repository privacy gate against
   the index.
4. Create one root commit named `Initial public release`.
5. Verify that the repository has one commit, one root, no merges, no tags, no
   extra refs, and no unreachable objects before adding a remote.
6. Create an empty remote repository. Do not ask the hosting service to generate
   a README, license, or ignore file.

## Promoting later work

1. Record the last exported development revision in a private ledger outside
   this repository.
2. Select only the files and behaviour intended for the next public batch.
3. Export a patch or copy the selected file contents; never use `cherry-pick`,
   `merge`, bundles, or object transfer from a non-public repository.
4. Review the resulting working-tree diff inside this repository. Resolve
   differences against the public documentation and dependency policy here.
5. Run the full privacy, documentation, dependency, Python, web, and browser
   gates.
6. Commit one cohesive public batch. Use squash or rebase for review branches so
   `main` remains linear; do not force-push `main`.
7. Build release artifacts only from the accepted public commit.

The public gate deliberately rejects contributor-tool state, internal handoff
documents, environment files, runtime configuration, private review evidence,
old screenshots, personal data formats, and generated reports. Adding a new
screenshot or fixture requires an explicit policy review and synthetic source
data.

## Required history checks

```bash
git rev-list --all --count
git rev-list --max-parents=0 --all
git rev-list --count --merges --all
git tag --list
git for-each-ref
git fsck --full
python scripts/check_repo_privacy.py --history HEAD
```

For the initial publication, the expected commit count is one, the root count is
one, the merge count is zero, and the only branch ref is `refs/heads/main`.
