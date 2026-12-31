"""Work on an incident, done inside the trace its alert arrived in.

An incident keeps the trace context its alert came with (`start_incident`).
Whatever is done to it afterwards continues that context: each walk, each
unwind, a withdrawal. That is what makes an incident one trace from the alert
onwards, however many processes and hours it spans.

While the work runs, the incident's id is in the baggage too. Every log record
written inside the work is stamped from there, and every tool call it makes
carries it into the server that answers.
"""

from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from types import MappingProxyType
from typing import Final

from core.telemetry import ARGUS_INCIDENT_ID, ERROR_TYPE
from opentelemetry import baggage, context, propagate, trace
from opentelemetry.context import Context
from opentelemetry.trace import Span, SpanKind, Status, StatusCode, Tracer

# The instrumentation scope this work's spans are reported under.
_SCOPE: Final = __name__

# What an incident started outside any trace keeps: nothing, and nothing a
# caller could add to by holding on to the default.
NO_TRACE_CONTEXT: Final[Mapping[str, str]] = MappingProxyType({})


def a_trace_of_its_own(span: str, tracer: Tracer | None = None) -> dict[str, str]:
    """What an incident keeps so that its trace is its own, beginning in a span named
    `span`, though it is opened inside another incident's: one incident is one trace.

    Nothing of the current context goes with it, the baggage naming the other incident
    least of all. Empty where the process has no telemetry. `tracer` defaults to the
    process's own."""
    opening = tracer if tracer is not None else trace.get_tracer(_SCOPE)
    kept: dict[str, str] = {}

    with opening.start_as_current_span(span, context=Context()) as begun:
        propagate.inject(kept, context=trace.set_span_in_context(begun, Context()))

    return kept


@contextmanager
def inside_the_incidents_trace(incident_id: str,
                               trace_context: Mapping[str, str],
                               span: str,
                               kind: SpanKind = SpanKind.INTERNAL,
                               tracer: Tracer | None = None) -> Generator[Span]:
    """A span for some work on the incident, continuing the trace it keeps.

    `trace_context` is what the incident kept, as the propagator wrote it. An
    empty one - an incident started outside any trace - gives the work a
    trace of its own. The incident's id is in the baggage until the work ends,
    and gone after it.

    Work that raises is said on the span, as the class of what went wrong, and
    raised on: telemetry decides nothing about how a failure is handled.

    `tracer` defaults to the process's own, looked up when the work starts.
    """
    continued = propagate.extract(dict(trace_context))
    named = context.attach(baggage.set_baggage(ARGUS_INCIDENT_ID, incident_id, continued))
    working = tracer if tracer is not None else trace.get_tracer(_SCOPE)

    try:
        with working.start_as_current_span(
            span,
            kind=kind,
            attributes={ARGUS_INCIDENT_ID: incident_id},
            set_status_on_exception=False
        ) as current:
            try:
                yield current
            except Exception as error:
                current.set_attribute(ERROR_TYPE, type(error).__name__)
                current.set_status(Status(StatusCode.ERROR, str(error)))
                raise
    finally:
        context.detach(named)
