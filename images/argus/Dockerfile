# syntax=docker/dockerfile:1

# One image per Argus process, all from this file: `PROCESS` names the process
# (`web`, `webhooks`, `worker`, `read_mcp`, `write_mcp`, `deliverer`, `indexer`,
# `relay`, `intent_reader`, `schema`), and the image installs that process's extra of
# `argus-apps` and nothing else - spec §20.1: installing a process installs what
# it runs. Built from the repository root, which is the context every
# `compose/` service names.

ARG PYTHON_VERSION=3.14
ARG UV_VERSION=0.12.5

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:${PYTHON_VERSION}-slim AS build
ARG PROCESS
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# The process's third-party dependencies first, resolved from the lock alone,
# so a change to Argus's own code rebuilds only the layer below. The uv cache is
# shared by every image this file builds.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    test -n "$PROCESS" \
    && uv sync --frozen --no-dev --no-install-workspace --package argus-apps --extra "$PROCESS"

# Then Argus's own packages, installed as wheels rather than linked to the
# source, so the image runs without the source beside it.
COPY modules/ modules/
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-editable --package argus-apps --extra "$PROCESS"

FROM python:${PYTHON_VERSION}-slim
ARG PROCESS
RUN useradd --create-home --uid 10001 argus
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    ARGUS_PROCESS=${PROCESS} \
    ARGUS_CLOCK_EPOCH_FILE=/clock-epoch/epoch \
    FASTEMBED_CACHE_PATH=/opt/fastembed
COPY --from=build /app/.venv /app/.venv
# The working directory is the process's own to write in (its `.telemetry/`
# run files); the environment under it stays root's.
RUN install --directory --owner=argus /opt/fastembed \
    && chown argus /app
USER argus
WORKDIR /app

# The embedding models, for a process that embeds; nothing, for one that does
# not. After the install, so a code change does not download them again.
RUN --mount=type=bind,source=images/argus/bake_the_embedding_models.py,target=/tmp/bake.py \
    python /tmp/bake.py

# The harness scripts a compose service runs from this image - the janitor's
# cleanup among them.
COPY --chown=argus scripts/ scripts/

# Exports the simulated clock's epoch where the free demo shares one, then runs
# the process `PROCESS` named.
COPY --chmod=755 images/argus/entrypoint.sh /usr/local/bin/argus-entrypoint
ENTRYPOINT ["argus-entrypoint"]

# What a compose healthcheck asks a listening process with, and the compose
# demos' janitor, run from the write tier's image.
COPY images/argus/answers.py images/argus/janitor.sh /usr/local/lib/argus/
