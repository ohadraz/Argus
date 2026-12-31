"""What becomes of the alerts of other rules that joined an incident, once its run settles.

One fault is often seen by several rules, so an alert of another rule on a service with an
incident going on is kept with that incident rather than opening one of its own
(`incident_record.intake`). It may still have been another fault. So as the run settles
each rule is asked whether it still fires - by the process that walks, which can reach the
rules - and here is what its answer comes to: the alert of a rule that stopped goes with
the incident, and any other is taken up by an incident that goes on.

Settled in the transaction that settles the run, so a worker that dies before it leaves all
of it to the next claim, and nothing is opened twice. And with intake for the service held
off from the first of it (`hold_intake_off`): an alert that arrives while this is decided
waits, and then finds what was decided.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

import psycopg
from core import utc_now
from core.models import ALERT_FIRING, Alert
from core.stored import NewerShape, Unreadable
from incident_events import JoinedAlertOutcome, JoinedAlertSettled
from postgres import UnitOfWork
from postgres.driver import driver_of

from incident_record.incident import JoinedAlert
from incident_record.intake import take_up, the_firings_of
from incident_record.publishing import PublisherFor, events_into_connection, publish_beside
from incident_record.repository import incidents, joined_alerts, references

# What takes an alert up, given it and the incident it is no longer kept with, and answers
# with the incident that goes on with it.
type TakeUp = Callable[[UnitOfWork, Alert, str], str]


@dataclass(frozen=True)
class RuleAnswer:
    """What asking the rule of one joined alert came to: `because` is why it could not be
    asked, and none for the other two."""

    asked_of: JoinedAlert
    became: Literal[JoinedAlertOutcome.STOPPED, JoinedAlertOutcome.STILL_FIRING,
                    JoinedAlertOutcome.COULD_NOT_BE_ASKED]
    because: str | None = None

    def covers(self, now_kept: JoinedAlert) -> bool:
        """Whether what was asked is about the alert kept for the rule now.

        It is where no other has taken its place, and where the one that has only reminds
        of firings that were asked about. One that names no firing cannot be told for a
        reminder, so it is taken for a new one."""
        if now_kept.received_at == self.asked_of.received_at:
            return True

        now_firing = _the_firings_kept(now_kept)

        return bool(now_firing) and now_firing <= _the_firings_kept(self.asked_of)


def left_with_the_person(conn: psycopg.Connection, incident_id: str) -> bool:
    """Whether the alerts that joined the incident are left with a person, their rules not
    asked and nothing opened for them.

    Where the incident is withdrawn: whoever withdrew it has the failure in hand, and wants
    Argus off it. The one place that is decided, for the asking and for the settling."""
    return incidents.is_withdrawn(conn, incident_id)


def to_ask_after(conn: psycopg.Connection, incident_id: str) -> list[JoinedAlert]:
    """The alerts that joined the incident and whose rules are to be asked before its run
    settles, in the order they joined."""
    if left_with_the_person(conn, incident_id):
        return []

    return joined_alerts.get_unsettled_by_incident(conn, incident_id)


def settle(work: UnitOfWork,
           incident_id: str,
           answers: Sequence[RuleAnswer],
           *,
           unasked_because: str | None = None,
           a_newer_argus_may_come: bool,
           publisher_for: PublisherFor = events_into_connection,
           take_up: TakeUp = take_up) -> list[JoinedAlertSettled]:
    """Settles every alert that joined the incident and is not settled, says each on the
    incident's account, and answers what was said, in the order they joined.

    `answers` is what their rules said, and `unasked_because` why none was asked, where
    the asking itself failed. An alert no answer covers came after the asking, and is taken
    up: what was asked says nothing of it.

    Raises `NewerShape`, having settled none, for an alert a newer Argus wrote where
    `a_newer_argus_may_come` for the run. Otherwise it is settled as one nobody can read:
    said on the account, and taken up by nothing, since there is nothing to open it from.

    On the caller's unit of work, which holds intake for the service off, and which the
    caller commits.
    """
    conn = driver_of(work)
    with_the_person = left_with_the_person(conn, incident_id)
    answered = {answer.asked_of.rule: answer for answer in answers}
    settled = []

    for kept in joined_alerts.get_unsettled_by_incident(conn, incident_id):
        if isinstance(kept.alert, Unreadable):
            if kept.alert.newer and a_newer_argus_may_come:
                raise NewerShape(f"an alert of rule [{kept.rule}] that joined the incident: "
                                 f"{kept.alert.why}")

            said = JoinedAlertSettled(incident_id=incident_id, rule=kept.rule, alert_name=None,
                                      became=JoinedAlertOutcome.COULD_NOT_BE_READ,
                                      because=kept.alert.why)
        elif with_the_person:
            # Its firings, so that a reminder of one joins the withdrawn incident as the
            # first rule's do. Not the key it pages under, which stays off the incident
            # for the reason intake gives.
            references.add(conn, incident_id, [reference for reference in kept.alert.references
                                               if reference.kind == ALERT_FIRING])
            said = _said_of(incident_id, kept, kept.alert,
                            JoinedAlertOutcome.LEFT_WITH_THE_PERSON)
        else:
            said = _by_what_its_rule_said(work, incident_id, kept, kept.alert,
                                          answered.get(kept.rule), unasked_because, take_up)

        joined_alerts.settle(conn, kept.id, at=utc_now(), taken_up_by=said.taken_up_by)
        publish_beside(work, said, publisher_for(work))
        settled.append(said)

    return settled


def _by_what_its_rule_said(work: UnitOfWork,
                           incident_id: str,
                           kept: JoinedAlert,
                           alert: Alert,
                           answer: RuleAnswer | None,
                           unasked_because: str | None,
                           take_up: TakeUp) -> JoinedAlertSettled:
    """What becomes of an alert that can be read, taken up unless its rule stopped."""
    if unasked_because is not None:
        became: JoinedAlertOutcome = JoinedAlertOutcome.COULD_NOT_BE_ASKED
        because = unasked_because
    elif answer is None or not answer.covers(kept):
        became, because = JoinedAlertOutcome.FIRED_SINCE_IT_WAS_ASKED, None
    else:
        became, because = answer.became, answer.because

    return _said_of(
        incident_id, kept, alert, became, because=because,
        taken_up_by=(None if became is JoinedAlertOutcome.STOPPED
                     else take_up(work, alert, incident_id))
    )


def _said_of(incident_id: str,
             kept: JoinedAlert,
             alert: Alert,
             became: JoinedAlertOutcome,
             *,
             because: str | None = None,
             taken_up_by: str | None = None) -> JoinedAlertSettled:
    return JoinedAlertSettled(incident_id=incident_id, rule=kept.rule,
                              alert_name=alert.alert_name, became=became, because=because,
                              taken_up_by=taken_up_by)


def _the_firings_kept(kept: JoinedAlert) -> frozenset[str]:
    """Every firing the alert kept names, and none where it cannot be read."""
    if isinstance(kept.alert, Unreadable):
        return frozenset()

    return frozenset(the_firings_of(kept.alert))
