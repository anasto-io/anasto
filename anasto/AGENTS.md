# Anasto contributor guide

- Read the [root guide](../AGENTS.md). Verify the repository root, ref, and target paths before
  editing; use repository-relative paths.
- If this guide is missing at a historical baseline, read the verified `origin/main` copy with
  `git show origin/main:anasto/AGENTS.md` without switching baselines. Report if absent there too.
- Follow [`CONTRIBUTING.md`](CONTRIBUTING.md) for PR readiness and test evidence. Full E2E
  is not required until Anasto has successfully forked all Trino 484 code and tests.
  Other required checks and reviews still apply. After that milestone, require full E2E
  evidence on the exact PR head; smoke tests do not replace it.
- Follow [`docs/AGENTS.md`](docs/AGENTS.md) under `anasto/docs/`. Upstream `docs/` is not
  published on the Anasto site; leave it unchanged unless an upstream docs edit is explicitly requested.

## Working with subagents

The primary agent owns architecture, scopes delegated work, and is the sole editor of
applicable `AGENTS.md` files. It delegates all other edits, builds, and tests. Subagents
report what they verified on the exact revision and flag gaps. The primary agent reviews
the evidence before advancing.

## Branches and pull requests

Work from a local checkout and keep local `main` up to date with `origin/main`.
Keep related changes on one working branch and prefer one cohesive PR over a series
of small PRs. Push the working branch to `origin` regularly so its progress is
available for review. Follow the repository's checks and approval requirements when
landing on `main`.

## Upstream upgrades

When Trino publishes a new release, rebase Anasto's downstream changes onto that release.
Keep this rebase in mind when designing and reviewing changes: prefer a small fork delta
and focused patches that can be replayed and tested independently on the next Trino release.
Prepare the rebase on a working branch; rewriting shared history requires explicit
maintainer approval.

Before advancing Trino, consult `anasto/maintenance/upstream-upgrade-checklist.md`; create it
if missing and update it when recurring checks change. Use the
[`vendor/trino` mirror](../.github/workflows/anasto-mirror-upstream.yml), not Anasto `main`, as
upstream input. Pin the upstream tag and commit, review downstream patches, and record decisions
and test evidence in the upgrade PR.

## Releases

Only a human maintainer may tag, create, and publish an Anasto software release, manually and
after reviewing the evidence. Agents may prepare and test candidates and draft notes, but
must not automate release creation. Candidate CI and documentation deployments are separate.
