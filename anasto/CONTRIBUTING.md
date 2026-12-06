# Contributing

Anasto welcomes contributions. This file is the single source for Anasto's
contribution policy and for the
[Contributing](https://anasto.io/contributing.html) page on the documentation
site.

The inherited [Trino contribution process](https://trino.io/development/process.html)
and repository [`.github/CONTRIBUTING.md`](https://github.com/anasto-io/anasto/blob/main/.github/CONTRIBUTING.md)
remain useful for upstream conventions, and the inherited
[`.github/DEVELOPMENT.md`](https://github.com/anasto-io/anasto/blob/main/.github/DEVELOPMENT.md)
describes upstream Trino development. They are not a substitute for the Anasto
requirements below.

## Pull requests

Open pull requests as **Draft** while work or validation is in progress. Mark a
pull request **Ready for review** only when the change is genuinely ready and
all required tests have passed.

Before a change can be considered, provide reproducible evidence that the full
required end-to-end (E2E) test suite completed successfully against the exact
commit at the pull request head. Link the run and its results in the pull
request, including the tested commit and enough details to reproduce the run.

Report skipped, unavailable, or missing tests explicitly. They are not passes
and do not demonstrate full completion. A result from another commit does not
establish validation of the pull request head.

Contributors may run the inherited tests independently, including from a local
environment or their own fork, using contributor-funded, non-production
resources and credentials. Anasto does not yet provide a documented shared
runner or setup for doing so. Any such run must still complete the full required
suite and provide the same exact-head evidence; this does not create an
exception to the evidence requirement.

Protected Anasto credentials are for trusted release runs only. Never put
credentials in chat or Git, and do not expose them to fork pull requests.
Contributors running tests must use their own non-production resources and
credentials.

## Testing evidence

> **Incomplete.** The authoritative Anasto E2E suite, its scope, and its pass
> criteria are not documented yet. This section records the evidence a pull
> request must carry; it does not define the suite. Until the suite is defined,
> do not treat an inherited or partial workload as a qualifying full run.

### Authoritative suite and scope

Not yet documented. Do not infer the required suite from upstream Trino jobs or
from the Maven workloads in this repository. Upstream test guidance in
[`.github/DEVELOPMENT.md`](https://github.com/anasto-io/anasto/blob/main/.github/DEVELOPMENT.md)
describes Trino development and is context only.

### Setup and reproducible commands

Exact setup for the authoritative suite is not documented yet. Record enough
environment detail for someone else to repeat the run: operating system, JDK
version, image digests, and the full commands used.

Prove that the build under test came from the exact pull request head, starting
from a clean checkout:

```sh
git rev-parse HEAD        # must equal the pull request head commit
git status --short        # must be empty; a dirty tree is not exact-head evidence
```

If you test a container image, record the image ID and, when the image was
pushed to a registry, its manifest digest. The tag and revision label are
metadata, not standalone proof.

```sh
# Set IMAGE to the repository:tag or digest you actually tested.
IMAGE=registry.example.com/anasto:pr-123
docker image inspect "$IMAGE" --format '{{ .Id }}'
docker image inspect "$IMAGE" \
  --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}'
docker buildx imagetools inspect "$IMAGE"   # registry manifest digest, if pushed
```

`docker image inspect` reports a local image/config ID, which is not necessarily
the registry manifest digest. If the `org.opencontainers.image.revision` label
is present, check that it equals the pull request head. Also link the build log
or artifact record that ties that exact image to a clean checkout of the pull
request head.

### Evidence format and cloud runner

Include the following in the pull request description or a linked artifact:

```text
Tested commit:      <full 40-character SHA>
Suite and scope:    <what ran; the authoritative suite is not defined yet>
Environment:        <OS, JDK, image digest>
Commands run:       <exact commands>
Result link:        <run URL or retained logs>
Skipped or missing: <explicit list, or "none">
```

A shared Anasto cloud runner is planned but not available, as noted under
**Pull requests**. Do not assume a start date. Until a shared runner exists,
evidence must come from contributor-funded, non-production resources and
credentials.

The inherited [hosted 484 Maven workflow](https://github.com/anasto-io/anasto/blob/main/.github/workflows/hosted-484-maven.yml)
is context only: it runs an upstream Maven workload pinned to a fixed 484
candidate commit, so it is neither the Anasto E2E suite nor exact-head evidence
for a pull request.

## Upstream references

The Trino CLA applies when contributing to Trino upstream, not when contributing
to Anasto. See the linked [Trino process](https://trino.io/development/process.html)
for upstream contribution details.
