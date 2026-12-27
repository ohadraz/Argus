"""Where a sender delivers an alert, at the addresses both applications hear one at.

One router for the two of them, so that an alert is taken in the one way whichever it
reached. What differs is whom each is handed as its sender, which its root decides.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Annotated, Final

from alert_source import AlertSource, AlertUnreadable, AlertUnverified, OnlyResolved
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from incident_record import events_into_connection, start_incident
from opentelemetry import propagate
from opentelemetry.trace import SpanKind, Tracer
from postgres import Connections

from web_app.serving import TheBody, Tracing, UsingConnections, refuse_a_second

logger = logging.getLogger(__name__)

# The one request that is a span here: the one an incident's trace begins in. A
# person ending the response is a span too, made by the incident record inside the
# incident's own trace. Every other route renders a page, and the dashboard
# polls, so a span for each would be noise nobody reads.
RECEIVE_ALERT_SPAN: Final = "receive alert"

# An application that includes it does so before any other router of webhooks. The
# order is what decides every address two routes fit: `/webhooks/alerts/events` is a
# sender of alerts named `events` and a chat platform named `alerts` alike, and
# the first route declared answers it. The sender of alerts is the one heard.
alert_router = APIRouter()


def alert_sources_of(request: Request) -> Mapping[str, AlertSource]:
    """The sender of alerts this application hears, by the name its route
    carries, and none where it hears none.

    A dependency for the reason what the push webhook watches is one: the route says in
    its signature what it reads from, and a test stands a sender in without
    anybody's payload.
    """
    sources: Mapping[str, AlertSource] = request.app.state.alert_sources

    return sources


def hear_alerts_from(app: FastAPI, alert_sources: Mapping[str, AlertSource]) -> None:
    """Has `app` hear the sender in `alert_sources`, by the name it is keyed under -
    or hear none, where it is empty.

    One at most: every rule's id is looked up on one alerting platform, so an alert
    from a second would be walked against rules that platform has never heard of.
    More than one is a `ValueError`.
    """
    refuse_a_second("sender of alerts", alert_sources,
                    "the rules, and whether each still fires, are read from one alerting "
                    "platform")

    app.state.alert_sources = alert_sources
    app.include_router(alert_router)


type UsingAlertSources = Annotated[Mapping[str, AlertSource], Depends(alert_sources_of)]


@alert_router.post("/webhooks/alerts", status_code=202)
def receive_alert(request: Request,
                  body: TheBody,
                  sources: UsingAlertSources,
                  connections: UsingConnections,
                  tracer: Tracing) -> dict[str, str | None]:
    """Where a sender configured with no name delivers an alert: heard as the one
    sender there is, since no second is. Everything it does is
    `receive_alert_from`'s.

    `404` where this deployment hears alerts from nobody."""
    sender = next(iter(sources.values()), None)

    if sender is None:
        raise HTTPException(status_code=404, detail="no alert source is configured")

    return _an_alert(body, request, sender, connections, tracer)


@alert_router.post("/webhooks/alerts/{source}", status_code=202)
def receive_alert_from(source: str,
                       request: Request,
                       body: TheBody,
                       sources: UsingAlertSources,
                       connections: UsingConnections,
                       tracer: Tracing) -> dict[str, str | None]:
    """Where the sender named `source` delivers an alert - one route per sender,
    so each delivery is read by the adapter that knows its shape.

    `404` for a name this deployment hears from nobody by."""
    sender = sources.get(source)

    if sender is None:
        raise HTTPException(status_code=404, detail=f"no alert source is named {source}")

    return _an_alert(body, request, sender, connections, tracer)


def _an_alert(body: bytes,
              request: Request,
              sender: AlertSource,
              connections: Connections,
              tracer: Tracer) -> dict[str, str | None]:
    """`web_app`'s only incident-domain entrypoint (spec §7.9): the sender's
    adapter reads the delivery into an `Alert` domain object, then the
    incident record's intake is handed that object - never the raw payload -
    and writes the incident with its walk queued for a worker.

    Answers as soon as the incident exists, with its id. The walk belongs to a
    worker: an investigation run here would hold this connection open for its
    whole length, and a caller that gave up would leave it running with nobody
    to answer.

    A webhook saying only that rules stopped firing opens nothing, and is
    answered with no incident. One its sender did not sign is refused with a
    `401`, where the sender is one that signs, and one that cannot be read with
    a `422`.

    Received inside a span of its own, which is where the incident's trace
    begins: the incident keeps the span's context, and every walk of it
    continues from there."""
    with tracer.start_as_current_span(RECEIVE_ALERT_SPAN, kind=SpanKind.SERVER) as span:
        try:
            delivered = sender.parse_delivery(body, request.headers)
        except AlertUnverified as refused:
            raise HTTPException(status_code=401, detail=str(refused)) from refused
        except AlertUnreadable as unreadable:
            # The sender's input rather than a fault here, so refused rather
            # than failed: a sender sends a failure again, and a payload that
            # could not be read once reads no better the next time.
            logger.warning("alert payload rejected", exc_info=True)
            raise HTTPException(
                status_code=422, detail=f"the alert could not be read: {unreadable}"
            ) from unreadable

        if isinstance(delivered, OnlyResolved):
            return {"incident_id": None}

        received_in: dict[str, str] = {}
        propagate.inject(received_in)
        incident_id = start_incident(delivered, connections, events_into_connection,
                                     trace_context=received_in)
        span.set_attribute(ARGUS_INCIDENT_ID, incident_id)

        return {"incident_id": incident_id}
