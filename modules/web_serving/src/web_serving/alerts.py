"""Where a sender delivers an alert, at the addresses both applications hear one at.

One router for the two of them, so that an alert is taken in the one way whichever it
reached. What differs is whom each is handed as its sender, which its root decides.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from contextlib import nullcontext
from typing import Annotated, Final

from alert_source import AlertSource, AlertUnreadable, AlertUnverified, OnlyResolved
from core.models import Alert
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from incident_record import events_into_connection, start_incident
from opentelemetry import propagate
from opentelemetry.context import Context
from opentelemetry.trace import Span, SpanKind, Tracer
from postgres import Connections
from pydantic import BaseModel, ConfigDict

from web_serving.serving import TheBody, Tracing, UsingConnections, refuse_a_second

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


class Answered(BaseModel):
    """What a delivery is answered with: the incident of the first alert in it, and
    those of all of them, in the order the delivery names them and each once, since
    two rules failing on one service are one incident. The first on its own because
    it is what a sender of one alert reads."""

    model_config = ConfigDict(frozen=True)

    incident_id: str | None
    incident_ids: list[str]


@alert_router.post("/webhooks/alerts", status_code=202)
def receive_alert(request: Request,
                  body: TheBody,
                  sources: UsingAlertSources,
                  connections: UsingConnections,
                  tracer: Tracing) -> Answered:
    """Where a sender configured with no name delivers an alert: heard as the one
    sender there is, since no second is. Everything it does is
    `receive_alert_from`'s.

    `404` where this deployment hears alerts from nobody."""
    sender = next(iter(sources.values()), None)

    if sender is None:
        raise HTTPException(status_code=404, detail="no alert source is configured")

    return _a_delivery(body, request, sender, connections, tracer)


@alert_router.post("/webhooks/alerts/{source}", status_code=202)
def receive_alert_from(source: str,
                       request: Request,
                       body: TheBody,
                       sources: UsingAlertSources,
                       connections: UsingConnections,
                       tracer: Tracing) -> Answered:
    """Where the sender named `source` delivers an alert - one route per sender,
    so each delivery is read by the adapter that knows its shape.

    `404` for a name this deployment hears from nobody by."""
    sender = sources.get(source)

    if sender is None:
        raise HTTPException(status_code=404, detail=f"no alert source is named {source}")

    return _a_delivery(body, request, sender, connections, tracer)


def _a_delivery(body: bytes,
                request: Request,
                sender: AlertSource,
                connections: Connections,
                tracer: Tracer) -> Answered:
    """The Web Application's only incident-domain entrypoint (spec §7.9): the sender's
    adapter reads the delivery into an `Alert` domain object for each rule failing on
    each service it is about, then the incident record's intake is handed each - never
    the raw payload - and writes its incident with its walk queued for a worker, or has
    it join one going on.

    Answers as soon as the incidents exist, with their ids. The walk belongs to a
    worker: an investigation run here would hold this connection open for its
    whole length, and a caller that gave up would leave it running with nobody
    to answer.

    An alert that cannot be taken in keeps no other from being. The first
    failure is raised once each was tried, so the sender is answered a failure
    and sends the delivery again: an incident it opened the first time is then
    joined by its own firing or its rule, and the rest are opened.

    A webhook saying only that rules stopped firing opens nothing, and is
    answered with no incident. One its sender did not sign is refused with a
    `401`, where the sender is one that signs, and one that cannot be read with
    a `422`.

    Received inside a span of its own, which is where the first incident's trace
    begins: the incident keeps the span's context, and every walk of it
    continues from there. One incident is one trace, so each further one is taken
    in inside such a span, and a trace, of its own."""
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
            return Answered(incident_id=None, incident_ids=[])

        incident_ids: list[str] = []
        failures: list[tuple[Alert, Exception]] = []

        for alert in delivered:
            received_in = nullcontext(span) if alert is delivered[0] else \
                tracer.start_as_current_span(RECEIVE_ALERT_SPAN, context=Context(),
                                             kind=SpanKind.SERVER)

            try:
                with received_in as its_own:
                    incident_ids.append(_taken_in(alert, its_own, connections))
            except Exception as failure:
                failures.append((alert, failure))

        if failures:
            (_, the_first), *others = failures

            # The first is logged by whatever serves the application, as any
            # failure raised here is.
            for alert, another in others:
                logger.error("alert could not be taken in", exc_info=another,
                             extra={"service": alert.service})

            raise the_first

        return Answered(incident_id=incident_ids[0],
                        incident_ids=list(dict.fromkeys(incident_ids)))


def _taken_in(alert: Alert, received_in: Span, connections: Connections) -> str:
    """The incident `alert` opened or joined, named on the span it was received
    in - the current one, whose context a new incident keeps."""
    context: dict[str, str] = {}
    propagate.inject(context)
    incident_id = start_incident(alert, connections, events_into_connection,
                                 trace_context=context)
    received_in.set_attribute(ARGUS_INCIDENT_ID, incident_id)

    return incident_id
