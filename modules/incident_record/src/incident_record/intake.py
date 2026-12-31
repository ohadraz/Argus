"""How an incident starts - and nothing about how one is walked.

Here rather than in `orchestrator` so that the process receiving alerts cannot
invoke the graph even by accident. `orchestrator.entrypoint` builds the
compiled graph at import time's first call and pulls the whole of langgraph in
with it; anything importing it can run an incident, and a web process that can
run an incident eventually does.

The split is therefore the point rather than tidiness, and it is a package
boundary rather than a convention: `web_serving` depends on this package and
not on `orchestrator`, so langgraph is never installed in either web process at all.
What walks is the worker's, in its own process.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

import psycopg
from core import utc_now
from core.models import ALERT_FIRING, Alert, IncidentStatus
from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import AlertJoined
from postgres import Connections, UnitOfWork, unit_of_work
from postgres.driver import driver_of

from incident_record.publishing import (
    PublisherFor,
    acknowledge_alert,
    events_into_connection,
    publish_beside,
)
from incident_record.repository import incidents, joined_alerts, references, runs
from incident_record.tracing import NO_TRACE_CONTEXT, a_trace_of_its_own

logger = logging.getLogger(__name__)

# Puts one incident's walk in line, on the connection it is handed, inside its
# transaction, and returns the run's id.
type Enqueue = Callable[[psycopg.Connection, str], str]


# What the span is called that an incident's trace begins in, where the alert that opens
# it was not just received but had joined another incident.
_TAKEN_UP_SPAN: Final = "take up a joined alert"


@dataclass(frozen=True)
class _TakenIn:
    """The incident an alert went to, and the line saying why that one."""

    incident_id: str
    said: str
    because: Mapping[str, object]


def start_incident(alert: Alert,
                   connections: Connections,
                   publisher_for: PublisherFor,
                   trace_context: Mapping[str, str] = NO_TRACE_CONTEXT,
                   enqueue: Enqueue = runs.enqueue) -> str:
    """The incident record's intake (spec §7.1): creates the `Incident` row
    and puts its walk in line for the Orchestrator's worker - or, where an
    incident is there that the alert belongs to, answers with that one - called
    by `web_serving` (§7.9) with a normalized `Alert` domain object - never a
    vendor's raw payload.

    It belongs, in this order, to the open incident of its rule; to the one that
    holds its firing; to the one that keeps an earlier alert of its rule, ended or
    not; and to the newest open one on its service, whichever rule opened that. The
    last two keep the alert with the incident, to be settled with its run
    (`incident_record.joined_alerts`): one fault is often seen by several rules, and
    is investigated once. An alert naming no rule joins neither way, since nothing
    could be asked, at the end, whether it still fires.

    None joins an incident that has not ended and has no run left. Its run failed and its
    escalation could not be written, so nobody is on it, and an alert that joined it would
    be told to nobody.

    Returns as soon as the incident exists. An investigation that ran inside
    the request would hold the caller's connection - and one worker of a web
    server - for its whole length, and would be abandoned mid-walk the moment
    that connection timed out.

    Both collaborators are given rather than reached for: what a web process
    holds - a pool, a subscriber writing into it - is that process's to decide,
    and a function that helped itself to either would be one no caller could
    stand in for.

    `trace_context` is the trace the alert arrived in, kept with a new
    incident so that every walk of it continues that trace. An alert joining
    an incident keeps nothing: the incident's trace is the first alert's.

    One transaction, from the look for an incident already there to the walk
    put in line. An incident written without its walk would be one nobody
    walks and, never ending, one its rule joins for good, silencing the rule.
    And one delivery for a service at a time (`incidents.take_in_alone`): a
    delivery deciding while another is still writing would find nothing, and
    open a second incident for one fault. `enqueue` is the walk's half of that
    write, a seam so a failure inside it can be brought about on purpose.

    An alert that names no firing is taken in and warned of: its reminders cannot be
    told from new alerts, so one sent after the incident has ended opens another.

    Its lines name the incident themselves, under the key a walk's lines are
    stamped with: nothing is walking it yet, so there is no baggage to stamp
    them from. They are said once the write has committed, so none speaks of
    an incident that was rolled back.
    """
    with unit_of_work(connections) as work:
        conn = driver_of(work)
        incidents.take_in_alone(conn, alert.service)

        taken_in = (_by_its_rule(conn, alert)
                    or _by_its_firing(conn, alert)
                    or _in_place_of_the_one_kept(conn, alert)
                    or _beside_another_rules(work, alert, publisher_for)
                    or _in_one_of_its_own(work, alert, publisher_for, trace_context, enqueue))

    incident_id = taken_in.incident_id
    logger.info(taken_in.said, extra={ARGUS_INCIDENT_ID: incident_id, **taken_in.because})

    if not the_firings_of(alert):
        logger.warning("alert names no firing, so a reminder of it can open another incident",
                       extra={ARGUS_INCIDENT_ID: incident_id, "service": alert.service,
                              "rule": alert.rule})

    return incident_id


def take_up(work: UnitOfWork,
            alert: Alert,
            no_longer_with: str,
            *,
            publisher_for: PublisherFor = events_into_connection,
            enqueue: Enqueue = runs.enqueue) -> str:
    """Has an alert that had joined an incident, `no_longer_with` it now that one is
    settled, go on with another, and answers which: the open incident of its rule, the
    newest open one on its service, or one of its own.

    Not by its firing, as an alert that arrives is: nothing says of an incident holding it
    that the alarm still going was expected there. Of two alerts whose rules still fire,
    the first opens an incident and the second joins that one.

    An incident opened here has a trace of its own, and nothing of the settled one's.

    On the caller's unit of work, which holds intake for the service off, and which the
    caller commits: an incident is there exactly when the alert it was opened for is
    written down as settled.
    """
    taken_in = (_by_its_rule(driver_of(work), alert)
                or _beside_another_rules(work, alert, publisher_for, besides=no_longer_with)
                or _in_one_of_its_own(work, alert, publisher_for,
                                      a_trace_of_its_own(_TAKEN_UP_SPAN), enqueue))

    return taken_in.incident_id


def the_firings_of(alert: Alert) -> list[str]:
    """Every firing `alert` says it is about, as its sender names each."""
    return [reference.value for reference in alert.references if reference.kind == ALERT_FIRING]


def _by_its_rule(conn: psycopg.Connection, alert: Alert) -> _TakenIn | None:
    """Into the open incident its rule opened: a rule that fired again for a service while
    its incident there is still going on is that incident, not a second one. An alert
    naming no rule has nothing to be joined by."""
    if alert.rule is None:
        return None

    already_open = incidents.get_open_by_rule_and_service(conn, alert.rule, alert.service)

    if already_open is None:
        return None

    return _as_the_incidents_own(conn, str(already_open.id), alert,
                                 "alert joined open incident", {"rule": alert.rule})


def _by_its_firing(conn: psycopg.Connection, alert: Alert) -> _TakenIn | None:
    """Into the incident that holds its firing: that is the monitor reminding Argus of an
    alert it was told about, and is that incident however it ended - the alarm still going
    is what an escalation, a recommendation, a disproof or a person's ending each predicts.
    Except a mitigation: Argus said the symptom stopped, and an alarm still going is the
    world contradicting that, which is an incident to walk. And except one that has not
    ended and that nobody is on. The newest is asked and no older one in its place: it is
    the latest word about the firing."""
    firings = the_firings_of(alert)

    if not firings:
        return None

    belongs_to = incidents.get_newest_by_names_and_service(conn, ALERT_FIRING, firings,
                                                           alert.service)

    if belongs_to is None or belongs_to.status == IncidentStatus.MITIGATED:
        return None

    if not (belongs_to.status.is_terminal()
            or incidents.is_at_work_on(conn, str(belongs_to.id))):
        return None

    return _as_the_incidents_own(conn, str(belongs_to.id), alert,
                                 "alert joined the incident of its firing",
                                 {"status": belongs_to.status})


def _as_the_incidents_own(conn: psycopg.Connection,
                          incident_id: str,
                          alert: Alert,
                          said: str,
                          because: Mapping[str, object]) -> _TakenIn:
    """Taken in as the very alert the incident is about, so its names are the incident's
    too: a rule firing again can come from a new alert group, which the monitor pages for
    under a key of its own, and a reminder can carry firings the first notification did
    not."""
    references.add(conn, incident_id, alert.references)

    return _TakenIn(incident_id, said, because)


def _in_place_of_the_one_kept(conn: psycopg.Connection, alert: Alert) -> _TakenIn | None:
    """In place of the alert of its rule that joined an incident and is not settled.

    Whether that incident has ended or not: what becomes of the rule's alert is decided as
    the incident's run settles, which a code fix and a write-up come before. Opened at once
    instead, one fault would be two incidents the moment the first of its rules stopped.
    Nothing is said of it, since what is said is that the rule joined."""
    if alert.rule is None:
        return None

    kept = joined_alerts.get_unsettled_by_rule_and_service(conn, alert.rule, alert.service)

    if kept is None:
        return None

    joined_alerts.replace(conn, kept.id, alert, at=utc_now())
    incidents.raise_urgency(conn, kept.incident_id, alert.urgency)

    return _TakenIn(kept.incident_id, "alert took the place of the one its rule had joined with",
                    {"rule": alert.rule})


def _beside_another_rules(work: UnitOfWork,
                          alert: Alert,
                          publisher_for: PublisherFor,
                          *,
                          besides: str | None = None) -> _TakenIn | None:
    """Kept with the newest open incident on its service, which another rule opened, and
    said on that incident's account. Never one that is `besides`.

    Its names stay on the alert and are not given to the incident. The page of another rule
    has a key of its own, and a person who resolves that page says nothing of the fault
    this incident is about, which may still be going on."""
    conn = driver_of(work)

    if alert.rule is None:
        return None

    going_on = incidents.get_open_by_service(conn, alert.service, besides=besides)

    if going_on is None:
        return None

    incident_id = str(going_on.id)
    joined_at = utc_now()
    joined_alerts.keep(conn, incident_id, alert, at=joined_at)
    incidents.raise_urgency(conn, incident_id, alert.urgency)
    publish_beside(work, AlertJoined(incident_id=incident_id, alert=alert, at=joined_at),
                   publisher_for(work))

    return _TakenIn(incident_id, "alert of another rule joined open incident",
                    {"rule": alert.rule})


def _in_one_of_its_own(work: UnitOfWork,
                       alert: Alert,
                       publisher_for: PublisherFor,
                       trace_context: Mapping[str, str],
                       enqueue: Enqueue) -> _TakenIn:
    """Into an incident opened for it, with its walk in line.

    One instant for the row and the sentence opening its account, taken once the wait for
    any other delivery is over. Published from here because by the time a node runs the
    alert has already been received; published before the commit because an incident whose
    account begins nowhere is the failure `publish_beside` exists to prevent."""
    conn = driver_of(work)
    opened_at = utc_now()
    incident_id = incidents.create(conn, alert, trace_context, at=opened_at)
    references.add(conn, incident_id, alert.references)
    acknowledge_alert(work, incident_id, alert, publisher_for, at=opened_at)
    enqueue(conn, incident_id)

    return _TakenIn(incident_id, "incident opened",
                    {"service": alert.service, "rule": alert.rule})
