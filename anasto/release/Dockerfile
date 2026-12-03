# syntax=docker/dockerfile:1
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Metadata-only wrapper for the Anasto full server. The base image is produced
# by core/docker/build.sh from locally built trino-server and trino-cli
# artifacts. This file adds labels only: it does not copy or change runtime
# files, configuration, defaults, NOTICE, or binaries.
#
# Build one platform at a time, for example:
#
#   docker build --platform linux/amd64 \
#     --build-arg BASE_IMAGE=anasto/trino:484-amd64 \
#     --build-arg ANASTO_REVISION="$(git rev-parse HEAD)" \
#     -f anasto/release/Dockerfile \
#     -t anasto/trino:484-0.1.0-amd64 \
#     anasto/release

ARG BASE_IMAGE=anasto/trino:484-amd64
FROM ${BASE_IMAGE}

ARG BASE_IMAGE
ARG TARGETOS
ARG TARGETARCH
ARG ANASTO_REVISION=unknown
ARG BASE_DIGEST=unknown

LABEL org.opencontainers.image.title="Anasto" \
      org.opencontainers.image.description="Anasto full server for coordinator and worker roles, upstream-compatible with Trino 484" \
      org.opencontainers.image.version="484-0.1.0" \
      org.opencontainers.image.source="https://github.com/anasto-io/anasto" \
      org.opencontainers.image.revision="${ANASTO_REVISION}" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.base.name="${BASE_IMAGE}" \
      org.opencontainers.image.base.digest="${BASE_DIGEST}" \
      io.anasto.variant="full-server" \
      io.anasto.roles="coordinator,worker" \
      io.anasto.platform="${TARGETOS}/${TARGETARCH}" \
      io.anasto.trino.version="484" \
      io.anasto.trino.commit="e2d50bb733e193607c44be84ad80ce2430ba1d01"
