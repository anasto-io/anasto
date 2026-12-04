# Changelog

Anasto versions combine the Trino baseline with an Anasto version:
`<Trino baseline>-<Anasto version>`. The first planned release is `484-0.0.0`,
based on Trino 484.

## Unreleased: 484-0.0.0

The `484-0.0.0` release has not been published. No release date is set, and no
artifacts, packages, or container images are available yet. For the upstream
changes included in this baseline, see the
[Trino 484 release notes](https://trino.io/docs/484/release/release-484.html).

### Anasto changes

- Brand the Web UI for Anasto, including the current and legacy web interfaces,
  login and OAuth pages, favicon, and wordmark.
- Add Anasto full-server OCI packaging. The packaging wraps the full-server
  image built from the Trino 484 baseline with Anasto OCI metadata and leaves
  the runtime binaries, launcher, and default configuration unchanged. The
  change adds packaging files only and does not add a publishing workflow.

### Test-only changes

- Backport upstream Trino commit
  [`7ad2ede`](https://github.com/trinodb/trino/commit/7ad2ede0841ecb5d112505e23844a2224f306b53)
  to pin the session start in `TestAtLocal`. This prevents DST-dependent
  failures in `testTime` and `testTimeWithTimeZone`. The backport changes tests
  only.
- Pin the Exasol test image to `exasol/docker-db:2025.1.17` in the connector
  and product-test harnesses. This changes test infrastructure only and does
  not change Exasol connector runtime behavior.
