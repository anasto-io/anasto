# Anasto contributor guide

## Before work

- Read both this file and the [root `AGENTS.md`](../AGENTS.md) before starting Anasto work.
- Verify the repository root, current ref, and exact paths before editing.
- Use repository-relative paths: Anasto docs are in `anasto/docs/`; top-level `docs/` is
  Trino's upstream Maven documentation tree. Keep top-level `docs/` unchanged; it is not
  published on the Anasto site.
- If this guide is absent at a historical baseline, inspect the verified `origin/main` copy
  with `git show origin/main:anasto/AGENTS.md` without switching baselines. If it is absent
  there too, report that it is missing.

## Scoped guides

- Work under `anasto/docs/` also follows [`docs/AGENTS.md`](docs/AGENTS.md).

## Anasto documentation

Write Anasto-specific content and deviations in `anasto/docs/`. For unchanged reference material,
link to the [upstream Trino documentation](https://trino.io/docs/) and select the version matching
the upstream baseline (currently 484).

For documentation changes, verify that the diff leaves top-level `docs/` untouched, then run
the strict Sphinx build from the repository root:

```sh
sphinx-build -W --keep-going -b html anasto/docs _site
```

The [Anasto documentation workflow](../.github/workflows/anasto-docs.yml) runs this strict build
on pull requests, pushes to `main`, and manual dispatches. It publishes generated HTML through
GitHub Pages at anasto.io only for trusted runs on `main`.
