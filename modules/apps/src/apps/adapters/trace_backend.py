"""Where this deployment's traces go, beside every process's own files and the
general backend.

The general backend is no choice of vendor: it is the kernel's
`TelemetrySettings`, which each root hands `telemetry` itself.
"""

from __future__ import annotations

from telemetry import Destination
from telemetry.langfuse import LangfuseSettings as TraceBackendSettings
from telemetry.langfuse import to_langfuse

__all__ = [
    "TraceBackendSettings",
    "to_the_trace_backend"
]


def to_the_trace_backend(settings: TraceBackendSettings) -> list[Destination]:
    """The trace backend `settings` name, and nowhere where they name none."""
    return to_langfuse(settings)
