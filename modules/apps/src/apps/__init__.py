"""Each Argus process's composition root, and where the vendors several of them
reach are chosen (spec §20.1).

A process starts here - `python -m apps.<process>` - and here alone is it
decided which vendor's adapter answers each port it reads through, and its
telemetry is started. A vendor that several processes reach is chosen once for
all of them, in `apps.adapters`; one that a single root builds, in that root.
Every library below is handed what it reads as a port and names no vendor, so
swapping one is an edit to its adapter and to the one place that chooses it - or
to the root of each tier, for the platforms Argus reads under one credential and
changes under another.

Nothing imports a root, and nothing outside this package imports an adapter or
the telemetry SDK: one import-linter contract holds both. Each process is one
extra of this package (`argus-apps[web]`, `[worker]`, ...), so installing a
process installs what it runs and nothing beside it - and `guard_layering`
holds each root to the workspace packages its own extra names. `apps.adapters`
is no process and has no extra: what a module there imports, every process that
reaches it installs.
"""

from __future__ import annotations

__all__: list[str] = []
