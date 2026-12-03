# Anasto OCI image packaging

This directory contains the downstream OCI metadata wrapper for the Anasto full
server. It targets the Trino 484 baseline and the Anasto version `484-0.1.0`.

The wrapper inherits the image produced by `core/docker/build.sh`. It adds OCI
labels only, so runtime configuration, `default/etc`, `NOTICE`, the launcher,
and all binaries come from the base image unchanged. Each image is built for one
explicit platform (`linux/amd64` or `linux/arm64`); there is no multi-platform
publisher in this change.

## Prerequisites

- A Linux `amd64` or `arm64` host, with Docker using BuildKit.
- JDK 25 (Temurin `25.0.4+7`, the baseline used by Trino 484) and the Maven
  wrapper in this repository.
- `jq`, which `core/docker/build.sh` requires.
- Network access for Maven, the JDK download performed by `build.sh`, and the
  base images used by `core/docker/Dockerfile`.

Build each architecture on a matching native host or CI runner. Do not rely on
QEMU for the base image build.

## 1. Build branded artifacts locally

From the repository root:

```bash
export JAVA_HOME=/path/to/jdk-25.0.4+7
./mvnw -B -T 4 -DskipTests -pl '!docs' install
```

`-pl '!docs'` skips the Sphinx documentation build, which is not part of the
server image and may need extra local tooling. Add `-Dair.check.skip-all=true`
only for a faster local iteration build; a release build should keep the checks
enabled.

This builds every module the full server needs and leaves the two inputs used by
`core/docker/build.sh`:

```text
core/trino-server/target/trino-server-484.tar.gz
client/trino-cli/target/trino-cli-484-executable.jar
```

Record their hashes for the release notes or SBOM:

```bash
sha256sum \
  core/trino-server/target/trino-server-484.tar.gz \
  client/trino-cli/target/trino-cli-484-executable.jar
```

Do not pass `-r 484` to `core/docker/build.sh`: that downloads unbranded release
artifacts instead of using the artifacts built from this tree.

## 2. Build the per-platform base image

Build and tag the full server image from the local artifacts, one architecture
at a time:

```bash
core/docker/build.sh -a amd64 -t anasto/trino -x
core/docker/build.sh -a arm64 -t anasto/trino -x
```

`-x` skips the inherited smoke test during the base image build; the final
wrapped image is tested below. The script tags the results:

```text
anasto/trino:484-amd64
anasto/trino:484-arm64
```

Run only the line for the platform being released on the current host.

## 3. Wrap the base image with Anasto metadata

Build the final image for the same platform:

```bash
docker build \
  --platform linux/amd64 \
  --build-arg BASE_IMAGE=anasto/trino:484-amd64 \
  --build-arg ANASTO_REVISION="$(git rev-parse HEAD)" \
  --build-arg BASE_DIGEST="${BASE_DIGEST:-unknown}" \
  -f anasto/release/Dockerfile \
  -t anasto/trino:484-0.1.0-amd64 \
  anasto/release
```

Repeat with `linux/arm64`, `anasto/trino:484-arm64`, and the `-arm64` tag.

`BASE_DIGEST` is optional. Set it to the published manifest digest when the base
image came from a registry; leave it as `unknown` for a local-only base image.
`ANASTO_REVISION` should be the candidate revision being released.

The labels written by the wrapper are:

| Label | Value |
| --- | --- |
| `org.opencontainers.image.title` | `Anasto` |
| `org.opencontainers.image.version` | `484-0.1.0` |
| `org.opencontainers.image.source` | `https://github.com/anasto-io/anasto` |
| `org.opencontainers.image.revision` | candidate revision from `ANASTO_REVISION` |
| `org.opencontainers.image.base.name` | base image reference |
| `org.opencontainers.image.base.digest` | base manifest digest, or `unknown` |
| `io.anasto.platform` | `TARGETOS/TARGETARCH` |
| `io.anasto.trino.version` | `484` |
| `io.anasto.trino.commit` | `e2d50bb733e193607c44be84ad80ce2430ba1d01` |

## 4. Test the exact final image

Run the inherited smoke test against the wrapped image, not the base image:

```bash
source core/docker/container-test.sh
test_container anasto/trino:484-0.1.0-amd64 linux/amd64
```

This validates `JAVA_HOME`, UTF-8 handling in `less`, container health, and a
`SELECT 'success'` query.

Then verify the branded UI, the query route, a query, and the metadata:

```bash
docker run -d --name anasto-release-test \
  --platform linux/amd64 \
  -p 8080:8080 \
  anasto/trino:484-0.1.0-amd64

until curl -fsS http://127.0.0.1:8080/v1/info >/dev/null; do sleep 1; done

curl -fsS http://127.0.0.1:8080/ui/ | grep -q '<title>Anasto</title>'
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/ui/legacy/query.html
docker exec anasto-release-test trino --execute "SELECT 1"

docker image inspect --format '{{.Os}}/{{.Architecture}}' \
  anasto/trino:484-0.1.0-amd64
docker image inspect --format '{{json .Config.Labels}}' \
  anasto/trino:484-0.1.0-amd64 | jq .

docker rm -f anasto-release-test
```

The legacy query page must return `200`, the page title must contain `Anasto`,
and the label output must show `io.anasto.platform` as `linux/amd64`. The 484
preview UI is a hash-router SPA; its pages are under `/ui/#/`, while the
server-rendered query page remains at `/ui/legacy/query.html`.

## 5. Assemble multi-arch later

This change does not push, tag, publish, or release anything. After both
per-platform images have passed the tests above and their per-platform manifests
have been published to the release registry, assemble the multi-arch index from
the tested digests:

```bash
docker buildx imagetools create \
  -t anasto/trino:484-0.1.0 \
  anasto/trino@sha256:<amd64-manifest-digest> \
  anasto/trino@sha256:<arm64-manifest-digest>

docker buildx imagetools inspect anasto/trino:484-0.1.0
```

Run this only as part of an approved release step. The checked-in wrapper stays
per-platform and metadata-only.

## Non-goals

- No release workflow, signing, SBOM generation, or publisher automation.
- No optional plugins or server variants beyond the inherited full server.
- No secrets, credentials, or environment-specific configuration in the image.
- No changes to runtime files, `core/docker`, or source outside this directory.
