"""What is said of the Mitigator's work: the reads it acts on, the action it
chose, took or was refused, whether the service recovered, and what was undone.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import assert_never

from core import to_iso
from core.stored import known
from evidence_contract import PodPlacement, RecordedPlacement, flag_state_name
from incident_events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    AwaitingRecovery,
    CandidateSelected,
    ChangeUndone,
    FlagChangesRetrieved,
    IncidentEvent,
    MitigationResumed,
    PlacementRecorded,
    PlatformUnavailable,
    RecoveryChecked,
    VerdictReached,
)
from mitigation_contract import (
    WHAT_IS_TRUE_OF,
    ActionType,
    SaidBeside,
    Verdict,
    an_action_not_said,
    an_action_said,
    to_the_card,
    what_is_recommended_doing,
    what_the_action_does,
    which_audience,
    which_ceiling,
    which_revisions,
    whose_open_change,
    why_it_was_refused,
)
from wording import as_a_sentence_opens, said_as_a_list

from narration.candidates import a_candidate_cause, for_its_candidate
from narration.clauses import MOVING_ON_TO, READABLE_AGAIN, STILL_AT_THE_LEVEL, WAITING_TO_SEE
from narration.clock import a_minute, a_moment_with_its_day, a_window
from narration.lines import Said
from narration.voices import ARGUS, INVESTIGATOR, MITIGATION

# This context's events, by which `narrating` hands one here.
MitigationEvent = (
    FlagChangesRetrieved
    | PlacementRecorded
    | ActionTaken
    | AwaitingRecovery
    | RecoveryChecked
    | VerdictReached
    | CandidateSelected
    | ActionRefused
    | ActionRecommended
    | MitigationResumed
    | ChangeUndone
    | PlatformUnavailable
)


def said_of_mitigation(event: MitigationEvent) -> Said:
    """What is said of one event of this context, and by whom."""
    match event:
        case FlagChangesRetrieved():
            return _said_of_flag_changes_retrieved(event)
        case PlacementRecorded():
            return _said_of_placement_recorded(event)
        case ActionTaken():
            return _said_of_action_taken(event)
        case AwaitingRecovery():
            return _said_of_awaiting_recovery(event)
        case RecoveryChecked():
            return _said_of_recovery_checked(event)
        case VerdictReached():
            return _said_of_verdict_reached(event)
        case CandidateSelected():
            return _said_of_candidate_selected(event)
        case ActionRefused():
            return _said_of_action_refused(event)
        case ActionRecommended():
            return _said_of_action_recommended(event)
        case MitigationResumed():
            return _said_of_mitigation_resumed(event)
        case ChangeUndone():
            return _said_of_change_undone(event)
        case PlatformUnavailable():
            return _said_of_platform_unavailable(event)
        case _:
            assert_never(event)


def _said_of_flag_changes_retrieved(event: FlagChangesRetrieved) -> Said:
    # The walk's own read, made every round before any agent is called
    # in to act on it.
    # Over the window it was read, and by whom: "none changed lately"
    # has no span, and the read leaves Argus's own toggles out. An
    # event whose window nobody recorded says "recent" rather than a span
    # made up for it.
    who = ARGUS
    read = len(event.changes)
    changes = f"flag change{'s' if read != 1 else ''}"
    opened, closed = known(event.window_start), known(event.window_end)
    text = (
        f"Read the flag provider's history - {read} {changes} by anyone but Argus, "
        f"{a_window(opened, closed, beside=to_iso(event.at))}"
        if opened is not None and closed is not None
        else f"Read the flag provider's history - {read} recent {changes}"
    )

    return Said(who=who, text=text)


def _said_of_placement_recorded(event: PlacementRecorded) -> Said:
    who = INVESTIGATOR
    emphasis, text = _where_the_replicas_ran(event.placement)

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_action_taken(event: ActionTaken) -> Said:
    moved_from = moved_to = ""
    who = MITIGATION
    emphasis = event.subject or ""
    text = _an_action_taken(event)
    if event.enabled is not None:
        moved_from = flag_state_name(enabled=not event.enabled)
        moved_to = flag_state_name(enabled=event.enabled)

    return Said(who=who, text=text, emphasis=emphasis, moved_from=moved_from, moved_to=moved_to)


def _said_of_awaiting_recovery(event: AwaitingRecovery) -> Said:
    who = MITIGATION
    # A blind spot's wait as what it waits for: no level was read while
    # its minutes were missing, so none is left to be still at.
    waiting_for = (READABLE_AGAIN if event.until_read_again
                   else STILL_AT_THE_LEVEL)
    text = (
        f"{WAITING_TO_SEE}{waiting_for}, "
        f"from {a_minute(event.from_minute)} - "
        f"up to {int(event.seconds_allowed)}s"
    )

    return Said(who=who, text=text)


def _said_of_recovery_checked(event: RecoveryChecked) -> Said:
    who = MITIGATION
    # Without the minute the look is judged *from* - `event.minute`.
    # That one is in the future when the look happens, since it is the
    # minute being waited for, and a line stamped 19:21 that talks about
    # 19:22 reads as a page that cannot tell the time. The line above it
    # already says what is being waited for and for how long.
    #
    # The minute the service came back at is the opposite case on every
    # count, which is why it is said. It is in the past, it is the one
    # thing here a reader cannot work out from the lines around it, and
    # where it precedes the action it is the only place a reader can see
    # that the service recovered before Argus touched it.
    text = f"Looked at the service - {_what_the_look_settled(event)}"

    return Said(who=who, text=text)


def _said_of_verdict_reached(event: VerdictReached) -> Said:
    who = MITIGATION
    # Red or green, and in capitals: this is the sentence the whole
    # mitigation was for, and a reader scanning a screen from across a
    # room should be able to find it without reading the line.
    emphasis = event.outcome.upper()
    text = f"Judged the action {emphasis}"
    # Nothing was judged: a person ended the incident while the service
    # was watched, and a verdict in capitals would read as one reached.
    if event.outcome is Verdict.STOPPED:
        emphasis = ("Stopped before judging the action" if event.performed
                    else "Stopped before taking the action")
        text = f"{emphasis} - a person ended the incident"
    # Nothing was done either: the attempt ended before its write, so
    # no line above announced it, and "judged" would claim a test.
    # Why, in the tier's words, where a tier said: the only reason
    # this line has for an explanation passed over untested.
    elif not event.performed:
        why = (f": {event.not_performed_because}"
               if event.not_performed_because else "")
        text = (f"{_what_was_reached_for_and_not_done(event)}"
                f"{for_its_candidate(known(event.candidate_number))} - {emphasis}{why}")
    # Done, and never read: every look at the service went unanswered,
    # or somebody overtook the change before it was watched.
    elif not event.judged:
        text = f"Could not judge the action - {emphasis}"
    # Refuted, and the change put back or left as found: in the undo's
    # own words, the cleanup line's, since nothing else live says it.
    # Not an escalated undo's, whose words the move line beside it
    # already says.
    elif put_back := what_its_undo_did(event):
        text = f"Judged the action {emphasis} - {put_back}"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_candidate_selected(event: CandidateSelected) -> Said:
    who = ARGUS
    # The number rather than the summary, as every line acting for the
    # candidate names it. The summary is the Investigator's claims, and
    # said on Argus's own line they read as what happened; they stay in
    # the candidate's row, which the number leads to. The number is the
    # candidate's from when it was formed, so a list added to since
    # does not move it.
    number = known(event.candidate_number)
    text = (f"{MOVING_ON_TO}{a_candidate_cause(number)}"
            if number is not None else
            f"{MOVING_ON_TO}the next candidate cause")

    return Said(who=who, text=text)


def _said_of_action_refused(event: ActionRefused) -> Said:
    who = ARGUS
    # The reason, for the same reason a refused message marks its
    # refusal: the two are different findings, and which of them
    # happened is the only part a person can act on.
    emphasis = why_it_was_refused(event.refusal)
    number = known(event.candidate_number)
    text = (f"Refused to act on {a_candidate_cause(number)} - {emphasis}"
            if number is not None else
            f"Refused to act - {emphasis}")

    return Said(who=who, text=text + _what_is_said_beside(event), emphasis=emphasis)


def _what_is_said_beside(refused: ActionRefused) -> str:
    """What the line says after the refusal's sentence, which has no event to say it from."""
    beside = WHAT_IS_TRUE_OF[refused.refusal].beside
    match beside:
        case SaidBeside.NOTHING:
            return ""
        case SaidBeside.WHOM_TO_ASK:
            # The one line that says the failure is another company's says why no
            # change to this code follows - and whom to ask, where the register says
            # whose. Nothing else on the page or in the thread says either.
            return (f" - ask {refused.dependency.owner} to restore "
                    f"{refused.dependency.name}, and no code fix is looked for"
                    if refused.dependency is not None else
                    " - no code fix is looked for")
        case SaidBeside.WHOSE_OPEN_CHANGE:
            return whose_open_change(refused.open_in, refused.incident_id)
        case SaidBeside.WHICH_REVISIONS:
            return which_revisions(refused.deployed_again)
        case SaidBeside.BOTH_SETTINGS:
            return which_audience(refused.audience)
        case SaidBeside.THE_CEILING:
            return which_ceiling(refused.autoscaler_ceiling)
        case _:
            assert_never(beside)


def _said_of_action_recommended(event: ActionRecommended) -> Said:
    who = ARGUS
    # The subject rather than the kind, because the kind is not
    # something anybody can go and do: "revert a feature flag" is a
    # category, and the flag's name is the instruction.
    emphasis = event.subject or ""
    # The gerund the demotion line, the tried-and-filed line and the
    # recall share, rather than another spelling of the same action.
    # This is one more place the same fact is said - Argus would have
    # done this - and a reader matching them should not have to read
    # two tenses.
    text = (
        f"Left for a person to do - "
        f"{what_is_recommended_doing(event.action_type, emphasis, event.autoscaler_ceiling)}"
        f"{for_its_candidate(known(event.candidate_number))}"
    )

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_mitigation_resumed(event: MitigationResumed) -> Said:
    who = ARGUS
    emphasis = str(event.outcome).upper()
    text = (
        f"Picked the incident back up and read the verdict already "
        f"recorded for this candidate: {emphasis}"
    )

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_change_undone(event: ChangeUndone) -> Said:
    who = ARGUS
    # The subject, as an action marks it: the restore and the change
    # it reverses are the same subject a page apart, and a reader
    # matching them up should not have to read two spellings.
    emphasis = event.subject
    # What became of it is the answer's own detail, verb and all: only
    # the kind of change knows which verb fits - a flag was put back ON,
    # a write that failed could not be put back, one half done was only
    # partly put back. A heading of this line's own in front of it said
    # the outcome twice, and over a failed write said "could not be read".
    text = f"{emphasis} {event.detail}"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_platform_unavailable(event: PlatformUnavailable) -> Said:
    who = ARGUS
    # The platform is set apart rather than the actions, because it is
    # the half somebody has to go and look at: the actions are what it
    # cost this incident, and the platform is what is broken.
    emphasis = event.platform
    # Said from what the event carries rather than from the mapping that
    # holds it today. An incident read months later has to say what went
    # away then - and a line generated from the current mapping would
    # quietly re-describe an old incident every time a mitigation is
    # added.
    #
    # Named one by one rather than counted. "Four actions" tells a reader
    # how much was lost and not what, and what is the half that says
    # whether the thing they are holding could have been acted on at all.
    text = (
        f"Could not reach {emphasis} - "
        f"{_and_then_some(event.actions_unavailable)} unavailable"
    )

    return Said(who=who, text=text, emphasis=emphasis)


def what_its_undo_did(event: IncidentEvent) -> str:
    """What the undo of an action judged refuted did, as the verdict's line says
    it after the verdict - or nothing, where the line says no such undo."""
    if (isinstance(event, VerdictReached) and event.outcome is Verdict.REFUTED
            and event.performed and event.judged and event.undone_detail
            and (subject := known(event.subject))):
        return f"{subject} {event.undone_detail}"

    return ""


def _what_the_look_settled(event: RecoveryChecked) -> str:
    """What one look during a verification wait came to.

    Three answers rather than two, because a recovery that can be dated and one
    that cannot are different findings. The wait reaches its verdict on a window
    whose departure need not have persisted, so a look can find the service back
    and have nothing to date that by - and a line inventing a minute there would
    be stating as measured the one thing nothing measured.

    Said as what the look judged - off the incident's own level - and not as the
    service back to normal, which is a different question and is not asked here:
    a fix landing mid-minute leaves that minute off the incident's level and still
    outside the range the service keeps when nothing is wrong.

    A look with no minute since the change to judge says that rather than a
    level: nothing was measured, so neither answer is.

    Nor a level where the look found a blind spot's minutes published again:
    no level was read while they were missing, so none was left, and what came
    back is the metrics themselves.

    Nor the incident's level where more requests fail than before the change: the
    incident may be over, and this is what came in its place.
    """
    if event.saw_no_minute:
        return "no new minute read yet"

    if event.read_again:
        return ("its metrics could be read again" if event.recovered_minute is None
                else f"its metrics could be read again from {a_minute(event.recovered_minute)}")

    if event.fails_more:
        return "more of its requests are failing than before the change"

    if not event.recovered:
        return "still at the incident's level"

    if event.recovered_minute is None:
        return "no longer at the incident's level"

    return f"no longer at the incident's level since {a_minute(event.recovered_minute)}"


def _and_then_some(action_types: Sequence[ActionType]) -> str:
    """The actions a platform carries, said as a list a person reads.

    Each named through `what_the_action_does`, so a line about a platform that
    went down says an action the same way the line demoting a candidate does. A
    reader matching the two should not have to read two spellings.

    The subject is the platform's own word rather than a service or a flag,
    because there is no subject: nothing was attempted, and what is being said is
    which *kinds* of thing could not be done. "Restarting anything" is the honest
    reading of a restart nobody could address.
    """
    said = said_as_a_list([
        what_the_action_does(action_type, "anything")
        for action_type in action_types
    ])

    return f"{said} {'was' if len(action_types) == 1 else 'were'}"


def _what_was_reached_for_and_not_done(event: VerdictReached) -> str:
    """The action an attempt that ended before its write was for, said as not
    done - or that an action was not taken, where nobody recorded which."""
    action_type: ActionType | None = known(event.action_type)
    subject = known(event.subject)
    if action_type is None:
        return "Did not take the action"

    return f"{an_action_not_said(action_type)}{f' {subject}' if subject else ''}"


def _an_action_taken(event: ActionTaken) -> str:
    """What was done to the service.

    The direction is not in the sentence: it is rendered as the same struck-out
    transition the flag table shows, because a change said the same way
    wherever it appears is one fact rather than two descriptions of one.

    Whose dependency the subject is, where it is one. A restart addressed
    somewhere other than the service that alerted names a service appearing
    nowhere else in the incident, and a reader's only other way to find out why
    Argus was allowed to touch it is to go and read the register themselves.
    """
    said = an_action_said(event.action_type)
    subject = f" {event.subject}" if event.subject else ""
    # Only where the action went somewhere the incident was not about. Said of
    # every action the clause would distinguish nothing, and the line a
    # responder reads under pressure would carry a sentence explaining the
    # unremarkable.
    whose = f", a dependency of {event.a_dependency_of}" if event.a_dependency_of else ""
    # The card a pin held the pods to. The subject says only that they were
    # held somewhere, and which card is what a reader checks against the
    # placement line above.
    card = to_the_card(event.accelerator)

    return f"{said}{subject}{card}{whose}{for_its_candidate(known(event.candidate_number))}" \
           f"{', moved ' if event.enabled is not None else ''}"


def _where_the_replicas_ran(placement: RecordedPlacement) -> tuple[str, str]:
    """Every pod and the card it ran on, and the pods started at the onset set
    apart as the part worth marking.

    The pods started at the onset are gathered at the end rather than flagged
    where they fall, so the marked part is one stretch of the sentence however
    many of them there are. Where none was, the onset goes unmentioned: a clause
    naming nobody would read as a finding about it. A pod placed well after the
    onset is said as that, and unmarked: a week after it is not at it.

    A placement of no pods is said as that. It is the platform answering, which
    is a different thing from a platform that would not, and said as an empty
    list the line ends on a dash and reads as one that lost what followed it.

    Several pods all on one card, every one serving long before the onset, are
    said as how many and which card: listed pod by pod the line is a paragraph
    telling nothing apart, and every destination carries it. So are several on
    one card all started together well after the onset, with when: the same
    card and the same moment said once for each was the same paragraph. The
    moment sits beside "started" and the onset after it: "started after the
    onset at" a moment reads as when the onset was.

    Recorded against the alarm's minute, where nothing dated the incident, the
    minute is said as that and never as the onset: a pod placed then was placed
    as the alarm went off, and said as started at the onset it reads as
    the cause.
    """
    if not placement.pods:
        return "", "Recorded where the service's replicas run - the platform reported no pods"

    the_minute = "the alarm" if placement.against_the_alarm else "the onset"
    cards = {pod.accelerator for pod in placement.pods}
    card = next(iter(cards))
    how_many = len(placement.pods)
    on_one_card = how_many > 1 and len(cards) == 1 and card is not None
    if on_one_card and not placement.started_at_the_onset():
        return "", f"Recorded where the {how_many} replicas run - all on {card}"

    after = placement.started_after_the_onset()
    if (on_one_card and len(after) == how_many
            and len({pod.started_at for pod in placement.pods}) == 1):
        return "", (f"Recorded where the {how_many} replicas run - all on {card}, "
                    f"started at "
                    f"{a_moment_with_its_day(to_iso(placement.pods[0].started_at))}, "
                    f"after {the_minute}")

    before = ", ".join(_a_pod_said(pod) for pod in placement.started_before_the_onset())
    at_the_onset = ", ".join(_a_pod_said(pod) for pod in placement.started_at_the_onset()
                             if pod not in after)
    # Each with when it came up, because "after the onset" alone reads as any
    # time after it - a pod placed a week later was taken for the rollout
    # that began the incident. With its day whichever day that is: the line
    # is dated by when it was recorded, and a time alone in it reads as that
    # day's.
    since = ", ".join(f"{_a_pod_said(pod)} at {a_moment_with_its_day(to_iso(pod.started_at))}"
                      for pod in after)

    clauses = (before,
               f"started at {the_minute}: {at_the_onset}" if at_the_onset else "",
               f"started after {the_minute}: {since}" if since else "")
    first, *rest = [told for told in clauses if told]

    return at_the_onset, (f"Recorded where the service's replicas run - {first}"
                          + "".join(f". {as_a_sentence_opens(told)}" for told in rest))


def _a_pod_said(pod: PodPlacement) -> str:
    # What the platform reported, said as that. A blank where the card goes
    # cannot be told from a line that lost it, and a pod with no card is the
    # one thing that stops a pin.
    if pod.accelerator is None:
        return f"{pod.pod}, with no accelerator reported"

    return f"{pod.pod} on {pod.accelerator}"
