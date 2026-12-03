# Anasto documentation

The root `docs/` directory is Trino's upstream Maven documentation tree. Keep it unchanged for
Anasto documentation work; it is not published on the Anasto site.

Anasto documentation sources live in [`docs/`](docs/). Document Anasto-specific deviations there
and link to the matching version of the [upstream Trino documentation](https://trino.io/docs/485/)
for unchanged reference material.

The [Anasto documentation workflow](../.github/workflows/anasto-docs.yml) runs strict Sphinx
builds from `anasto/docs/` and publishes the generated HTML to GitHub Pages at anasto.io, only
from trusted pushes to `main`.

For upstream repository conventions, see the [root `AGENTS.md`](../AGENTS.md).
