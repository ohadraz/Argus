"""What is said of the incident's own course: its alert taken in, another rule's
joining it and what became of that, an agent called in, its status moved, a step of
the walk run again.
"""

from __future__ import annotations

from typing import Final, assert_never

from conversation_contract import Report
from core import to_iso
from core.models import IncidentStatus
from core.stored import known
from incident_events import (
    Actor,
    AgentInvoked,
    AlertAcknowledged,
    AlertJoined,
    JoinedAlertOutcome,
    JoinedAlertSettled,
    NobodyHasStarted,
    StatusChanged,
    StepRunAgain,
)
from mitigation_contract import an_incident_said_short

from narration.clock import a_moment
from narration.lines import Said
from narration.voices import ARGUS, CODEFIX, COMMUNICATOR, INVESTIGATOR, MITIGATION, POSTMORTEM

_AGENTS: Final = {
    Actor.ORCHESTRATOR: ARGUS,
    Actor.INVESTIGATOR: INVESTIGATOR,
    Actor.MITIGATION: MITIGATION,
    Actor.CODEFIX: CODEFIX,
    Actor.COMMUNICATOR: COMMUNICATOR,
    Actor.POSTMORTEM: POSTMORTEM
}

# Where a person's report reached Argus when it came through Argus's own page,
# said as the place a reader would go to find whoever made it. A platform's
# report is said by the platform's own name, which its adapter gave the report.
_ARGUS_UI: Final = "the Argus UI"

# This context's events, by which `narrating` hands one here.
LifecycleEvent = (
    AlertAcknowledged
    | NobodyHasStarted
    | AlertJoined
    | JoinedAlertSettled
    | AgentInvoked
    | StatusChanged
    | StepRunAgain
)


def said_of_lifecycle(event: LifecycleEvent) -> Said:
    """What is said of one event of this context, and by whom."""
    match event:
        case AlertAcknowledged():
            return _said_of_alert_acknowledged(event)
        case NobodyHasStarted():
            return _said_of_nobody_has_started(event)
        case AlertJoined():
            return _said_of_alert_joined(event)
        case JoinedAlertSettled():
            return _said_of_joined_alert_settled(event)
        case AgentInvoked():
            return _said_of_agent_invoked(event)
        case StatusChanged() if (reported := known(event.reported)) is not None:
            return _said_of_status_changed_on_a_report(event, reported)
        case StatusChanged():
            return _said_of_status_changed(event)
        case StepRunAgain():
            return _said_of_step_run_again(event)
        case _:
            assert_never(event)


def _said_of_alert_acknowledged(event: AlertAcknowledged) -> Said:
    who = ARGUS
    text = f"Received {event.alert.alert_name} on {event.alert.service}"

    return Said(who=who, text=text)


def _said_of_nobody_has_started(event: NobodyHasStarted) -> Said:
    who = ARGUS
    # Why it may be waiting is not said: from here a worker busy with another incident
    # and one that is down look the same.
    emphasis = "Nobody has started"
    text = (f"{emphasis} on this incident yet - it has waited for a worker since "
            f"{a_moment(to_iso(event.since))}")

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_alert_joined(event: AlertJoined) -> Said:
    who = ARGUS
    emphasis = event.alert.alert_name
    text = (f"{emphasis} fires on {event.alert.service} too, by another rule - taken as "
            f"part of this incident")

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_joined_alert_settled(event: JoinedAlertSettled) -> Said:
    who = ARGUS
    # By its rule where its alert cannot be read, which is all that is known of it then.
    emphasis = event.alert_name if event.alert_name is not None else f"rule {event.rule}"

    return Said(who=who, text=_what_became_of(emphasis, event), emphasis=emphasis)


def _what_became_of(named: str, event: JoinedAlertSettled) -> str:
    """What became of an alert that had joined, said of it by the name given."""
    taken_up = ("nothing takes it up" if event.taken_up_by is None else
                f"incident {an_incident_said_short(event.taken_up_by)} takes it up")
    why = f" - {event.because}" if event.because else ""

    match event.became:
        case JoinedAlertOutcome.STOPPED:
            return f"{named} has stopped firing, so it ends with this incident"
        case JoinedAlertOutcome.STILL_FIRING:
            return f"{named} still fires now that this incident is over, so {taken_up}"
        case JoinedAlertOutcome.COULD_NOT_BE_ASKED:
            return (f"{named} may still fire: its rule could not be asked{why} - "
                    f"so {taken_up}")
        case JoinedAlertOutcome.FIRED_SINCE_IT_WAS_ASKED:
            return f"{named} fired as this incident was being closed, so {taken_up}"
        case JoinedAlertOutcome.LEFT_WITH_THE_PERSON:
            return f"{named} is left with whoever has this incident in hand"
        case JoinedAlertOutcome.COULD_NOT_BE_READ:
            return f"{named} fired too and was not followed up: its alert could not be read{why}"
        case _:
            assert_never(event.became)


def _said_of_agent_invoked(event: AgentInvoked) -> Said:
    who = ARGUS
    text = f"Called in the {_an_agent(event.agent)}"

    return Said(who=who, text=text)


def _said_of_status_changed_on_a_report(event: StatusChanged, reported: Report) -> Said:
    # The one move Argus did not make, so said in the name of the person
    # who made it. Their note stands where Argus's reason would: it is
    # the only account of why there is.
    who = reported.by
    emphasis = str(event.to_status).upper()
    text = (f"Moved the incident to {emphasis} from "
            f"{where_a_report_came_from(reported)}"
            f"{f' - {reported.note}' if reported.note else ''}")

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_status_changed(event: StatusChanged) -> Said:
    who = ARGUS
    emphasis = str(event.to_status).upper()
    text = f"Moved the incident to {emphasis}{_why_it_moved(event)}"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_step_run_again(event: StepRunAgain) -> Said:
    who = ARGUS
    # Said for whoever already heard the interrupted step: a channel
    # carried its lines, and some of the lines after this one say the
    # same again. Only those are replaced, since what an attempt did, saw
    # and reached stands and is not said again. The step as the walk names
    # it, in words rather than as an identifier.
    emphasis = event.step.replace("_", " ")
    text = (
        f"Running the {emphasis} step again - it was interrupted, and "
        f"anything said again below replaces what was said before"
    )

    return Said(who=who, text=text, emphasis=emphasis)


def _why_it_moved(event: StatusChanged) -> str:
    """The reason a status change carries, said as a clause.

    Mitigation is the one move worth explaining in the view's own words: the
    detail on that transition is the candidate's summary, and "moved to
    mitigating - <a paragraph about a flag>" reads as though the paragraph were
    the reason for moving rather than the thing being acted on.

    "A candidate" and not which: the move is made once a round, as the walk
    first reaches for one, and the walk passes over a candidate it has no
    action for without moving again - so a move naming the leading candidate
    named one nobody acted on. The action's own line says which it was for.
    """
    if event.to_status is IncidentStatus.MITIGATING:
        return " to act on a candidate"

    return f" - {event.detail}" if event.detail else ""


def where_a_report_came_from(report: Report) -> str:
    """Where a person's report reached Argus, said as the place a reader would
    go to find whoever made it: Argus's own page, or the platform by its own
    name.

    Public because the postmortem page says it too, beside the document, and
    two spellings of one door are two things a reader has to recognise as the
    same.
    """
    if report.platform is None:
        return _ARGUS_UI

    return report.platform


def _an_agent(agent: Actor) -> str:
    """One of Argus's sub-agents, named as a reader would name it."""
    return _AGENTS[agent]
