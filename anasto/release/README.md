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

### Legacy UI behavior in 484

`/ui/` is the preview UI and `/ui/legacy/` is the legacy UI. `WebUiConfig`
defaults `web-ui.legacy.enabled` to `false`, so legacy resources are not
available by default. They become available when `web-ui.legacy.enabled=true`,
or when the deprecated `web-ui.preview.enabled` is set to `false`; use
`web-ui.legacy.enabled=true` explicitly. When legacy is available,
`/ui/legacy` redirects to `/ui/legacy/`, and files are served from
`/ui/legacy/{path}`.

The Web UI also requires authentication. When `web-ui.authentication.type` is
unset, Trino derives it from `http-server.authentication.type`. The default
`insecure` server authentication uses the form login, so an unauthenticated
request for `/ui/legacy/query.html` is redirected to `/ui/legacy/login.html`
with `303` before the legacy resource is reached. If authentication is
satisfied but the legacy UI is disabled, the resource returns `404`.

For a disposable branding check, use the supported fixed-user authenticator.
It is only appropriate for an isolated localhost test container; it gives every
Web UI visitor the same identity:

```properties
web-ui.legacy.enabled=true
web-ui.authentication.type=fixed
web-ui.user=anasto-smoke
```

### Default container check

Run the final image with its inherited configuration and verify the current UI
and metadata. The readiness and query loops are bounded so a failed start does
not hang the job:

```bash
set -euo pipefail

wait_for_http() {
  local url=$1
  for _ in $(seq 1 120); do
    if curl -fsS --max-time 2 "$url" >/dev/null; then
      return 0
    fi
    sleep 1
  done
  echo "Timed out waiting for ${url}" >&2
  return 1
}

wait_for_query() {
  local name=$1
  for _ in $(seq 1 90); do
    if docker exec "$name" trino --execute "SELECT 1" 2>/dev/null | grep -Fq '1'; then
      return 0
    fi
    sleep 2
  done
  echo "Timed out waiting for a query on ${name}" >&2
  docker logs "$name" >&2 || true
  return 1
}

docker run -d --name anasto-release-test \
  --platform linux/amd64 \
  -p 127.0.0.1:18080:8080 \
  anasto/trino:484-0.1.0-amd64

wait_for_http http://127.0.0.1:18080/v1/info
wait_for_query anasto-release-test

curl -fsS http://127.0.0.1:18080/ui/ | grep -q '<title>Anasto</title>'

# Default configuration: legacy is disabled and the default Web UI login
# redirects an unauthenticated legacy request. This is a 303, not a 200.
default_legacy_status=$(curl -sS --max-time 20 -o /dev/null \
  -w '%{http_code}' http://127.0.0.1:18080/ui/legacy/query.html)
test "${default_legacy_status}" = "303"

docker image inspect --format '{{.Os}}/{{.Architecture}}' \
  anasto/trino:484-0.1.0-amd64
docker image inspect --format '{{json .Config.Labels}}' \
  anasto/trino:484-0.1.0-amd64 | jq .

docker rm -f anasto-release-test
```

The current UI title must contain `Anasto`, and the label output must show
`io.anasto.platform` as `linux/amd64`. The default container does not return
`200` for `/ui/legacy/query.html`; do not assert `200` against the default
configuration.

### Explicit legacy branding check

Keep the shell from the previous check so the helper functions remain
available. Create a disposable copy of the inherited configuration, enable the
legacy UI, and use fixed-user authentication so the legacy page is not
redirected to the login form. Bind only to localhost, and make the temporary
directory traversable by the image's `trino` user:

```bash
set -euo pipefail

legacy_etc="$(mktemp -d)"
chmod 755 "${legacy_etc}"
cp -R core/docker/default/etc/. "${legacy_etc}/"
cat >> "${legacy_etc}/config.properties" <<'EOF'

web-ui.legacy.enabled=true
web-ui.authentication.type=fixed
web-ui.user=anasto-smoke
EOF

docker run -d --name anasto-legacy-test \
  --platform linux/amd64 \
  -p 127.0.0.1:18081:8080 \
  -v "${legacy_etc}:/etc/trino:ro" \
  anasto/trino:484-0.1.0-amd64

wait_for_http http://127.0.0.1:18081/v1/info
wait_for_query anasto-legacy-test

curl -fsS http://127.0.0.1:18081/ui/legacy/ | \
  grep -q '<title>Cluster Overview - Anasto</title>'
curl -fsS http://127.0.0.1:18081/ui/legacy/query.html | \
  grep -q '<title>Query Overview - Anasto</title>'

docker rm -f anasto-legacy-test
rm -rf "${legacy_etc}"
```

With `web-ui.legacy.enabled=true` and fixed-user authentication, the legacy
pages are expected to return `200`, and the title checks above enforce that.
This explicit legacy path was not executed in the packaging environment because
Docker is unavailable there. Run it in the native or hosted smoke job and do not
record the legacy check as passed until that run confirms `200`.

The 484 preview UI is a hash-router SPA; its pages are under `/ui/#/`, while the
server-rendered legacy query page is at `/ui/legacy/query.html`.

## 5. Assemble multi-arch later

This change does not push, tag, publish, or release anything. After both
per-platform images have passed the tests above and their per-platform manifests
have been published to the release registry, assemble the multi-arch index from
the tested digests. The release registry path is `ghcr.io/anasto-io/anasto`; the
`anasto/trino` tags used above are local test tags.

Publish the per-platform images as
`ghcr.io/anasto-io/anasto:484-0.1.0-amd64` and
`ghcr.io/anasto-io/anasto:484-0.1.0-arm64`, then set `AMD64_DIGEST` and
`ARM64_DIGEST` to the tested manifest digests and assemble:

```bash
docker buildx imagetools create \
  -t ghcr.io/anasto-io/anasto:484-0.1.0 \
  "ghcr.io/anasto-io/anasto@sha256:${AMD64_DIGEST}" \
  "ghcr.io/anasto-io/anasto@sha256:${ARM64_DIGEST}"

docker buildx imagetools inspect ghcr.io/anasto-io/anasto:484-0.1.0
```

Run this only as part of an approved release step. The checked-in wrapper stays
per-platform and metadata-only.

## Non-goals

- No release workflow, signing, SBOM generation, or publisher automation.
- No optional plugins or server variants beyond the inherited full server.
- No secrets, credentials, or environment-specific configuration in the image.
- No changes to runtime files, `core/docker`, or source outside this directory.
