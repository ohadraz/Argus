# syntax=docker/dockerfile:1

# The paid compose demo's preflight: `scripts/refuse_an_unpushed_shop.py`, which
# needs a Python, a git, and the certificates to ask GitHub over HTTPS - and
# nothing of Argus's. The checkout it checks is mounted at run time.

ARG PYTHON_VERSION=3.14

FROM python:${PYTHON_VERSION}-slim
RUN apt-get update \
    && apt-get install --yes --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY scripts/refuse_an_unpushed_shop.py /usr/local/lib/argus/refuse_an_unpushed_shop.py
ENTRYPOINT ["python", "/usr/local/lib/argus/refuse_an_unpushed_shop.py"]
