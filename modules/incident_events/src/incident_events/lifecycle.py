"""The incident's own course: its alert taken in, an agent handed it, its
status moved, a step of the walk run again.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

from typing import ClassVar, Final, Literal

from conversation_contract import Report
from core import Moment
from core.models import Alert, IncidentStatus

from incident_events.actor import Actor
from incident_events.event import Event

# Why an alarm was closed as disproven, said wherever the ending is - the move's
# own line (`StatusChanged`), the channel's announcement and the postmortem's
# head - in one set of words, so a reader matching them reads one finding rather
# than two.
THE_CLAIM_WAS_NOT_IN_THE_WINDOW: Final = "the alarm's own claim was not in the window"


class AlertAcknowledged(Event):
    """Argus has the alert and has looked at nothing yet - the first line of
    every incident's story.

    An event and not a status: the status machine (spec §10) says where an
    incident can go next, and acknowledging adds nowhere to go.
    """

    kind: Literal["alert-acknowledged"] = "alert-acknowledged"
    # What the alert said, which every rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    alert: Alert


class NobodyHasStarted(Event):
    """No worker has taken the incident up, a while after its alert was received.

    Told once for an incident, and by a process other than the worker's: the worker
    may be the one that is down. `since` is when the incident got in line.
    """

    # Its kind by name, for whoever asks the account whether it was told.
    KIND: ClassVar[Literal["nobody-has-started"]] = "nobody-has-started"
    kind: Literal["nobody-has-started"] = KIND
    # That nothing has been looked at yet, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    since: Moment


class AgentInvoked(Event):
    """The Orchestrator handed the incident to one of its sub-agents."""

    kind: Literal["agent-invoked"] = "agent-invoked"
    # Who was called in, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    agent: Actor


class StatusChanged(Event):
    """The incident moved, and what moved it said why.

    `reported` names the person whose report moved it, where a person's did -
    a withdrawal or a resolution - and is `None` for every move the walk made
    itself. On the change rather than in a table beside it, because the account
    is where a reader looks, and a second record of who ended the incident is a
    second one that can disagree with the first. A row written before anybody
    could be named reads back with `None`, which is what it was: Argus's own
    move, or one nobody recorded a name for.
    """

    kind: Literal["status-changed"] = "status-changed"
    # Where the incident went and on whose word, which may rule a cause out.
    MAY_RULE_OUT: ClassVar[bool] = True
    to_status: IncidentStatus
    detail: str | None = None
    reported: Report | None = None


class StepRunAgain(Event):
    """A step of the walk was interrupted, and is being run again.

    The record keeps one account of a step: what the step will say again is
    discarded as it runs again, and this opens what it says next. What an
    attempt did, saw and reached is not said again, so it stands above this
    line. A channel keeps everything it already carried, and without this it
    would carry the same thing twice with nothing saying why.

    Published wherever the interrupted step had written something, whether or
    not any of it was discarded: a kept attempt picked up again still says who
    was called in and that it is waiting. A step that never got as far as its
    first line has nothing to say twice.

    `step` is the step's name in the walk, as its trace names it.
    """

    kind: Literal["step-run-again"] = "step-run-again"
    # That a step is being run again, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    step: str
