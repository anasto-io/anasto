# Anasto documentation agent guide

This directory is Anasto's downstream Sphinx site. Read
[`../../AGENTS.md`](../../AGENTS.md) and [`../AGENTS.md`](../AGENTS.md) first;
this file adds only `anasto/docs/` rules. The inherited top-level `docs/` tree
is upstream Trino documentation: do not edit it unless asked.

## Content

- Document behavior that differs from Trino. For shared behavior, link to the
  verified upstream baseline (currently Trino 484) instead of copying it.
- Treat compatibility with Trino as a goal, not a guarantee. Distinguish
  unpublished, planned, and released or tested work; never present a planned
  release as shipped.
- Keep pages reader-first and factual: state what is known, mark what is not
  yet known, and do not invent links, versions, or timelines.

## Sources

- [`../CHANGELOG.md`](../CHANGELOG.md) is the single source for changelog
  content; [`../CONTRIBUTING.md`](../CONTRIBUTING.md) is the single source for
  contribution policy. Include them instead of duplicating prose.
- Exact-head E2E claims need reproducible evidence. Keep testing stubs marked
  incomplete until the work is verified. Never put secrets in docs or builds.

## Build

Use the pinned `requirements.txt` and build strictly:

```sh
sphinx-build -W --keep-going -b html anasto/docs <output>
```

Inspect rendered navigation, anchors, and links when relevant. Do not commit
built output or publish without authorization; review-only means no edits.
