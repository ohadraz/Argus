# syntax=docker/dockerfile:1

# The free compose demo's stand-ins: the model's three doubles, the repository
# double, and the driver that loads a recording for each scenario the shop's
# console stages (`scripts/replay_the_stack.py`) - one image for all five, since
# they share one network namespace and one workspace, as they do on the host
# under `nox -s stack_replay`. Built from the repository root.
#
# The whole workspace, its dev group included, installed editable: a double
# finds its committed recordings and fixture beside its own source
# (`anthropic_double.recordings.RECORDINGS_DIR`, `github_double`'s `fixture/`),
# and the driver imports `tests.e2e.framework` from the repository root. Plus
# `socat`, which forwards to its service each `localhost` port the driver
# addresses that nothing in the namespace serves, and `git`, which the
# repository double diffs two versions of a file with - without it, every
# comparison that names a changed file answers 500.

ARG PYTHON_VERSION=3.14
ARG UV_VERSION=0.12.5

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:${PYTHON_VERSION}-slim
COPY --from=uv /uv /bin/uv
RUN apt-get update \
    && apt-get install --yes --no-install-recommends socat git \
    && rm -rf /var/lib/apt/lists/*
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 10001 argus \
    && install --directory --owner=argus /app
USER argus
WORKDIR /app

# In one step after the source rather than dependencies first: resolving the
# workspace's dependencies needs every member's `pyproject.toml`, which sits in
# the source, so a split layer would be rebuilt by every change anyway. The uv
# cache keeps the rebuild to linking.
COPY --chown=argus . .
RUN --mount=type=cache,target=/home/argus/.cache/uv,uid=10001 \
    uv sync --frozen --all-packages

# What the clock reads: the epoch the free demo's `epoch` one-shot wrote, the
# same entrypoint every Argus image starts from.
ENV ARGUS_CLOCK_EPOCH_FILE=/clock-epoch/epoch
COPY --chmod=755 images/argus/entrypoint.sh /usr/local/bin/argus-entrypoint
ENTRYPOINT ["argus-entrypoint"]
