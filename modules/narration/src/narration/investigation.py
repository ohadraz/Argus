"""What is said of the Investigator's work: what it asked to read, what came
back, where it placed the onset, and what it formed or ruled out from them.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, assert_never

from core import to_iso
from evidence_contract import (
    RULE_READING_FIELD,
    THE_MEMORY,
    THE_MEMORY_WENT_UNREAD,
    DeploymentComparison,
    RolloutAccount,
    RolloutStanding,
)
from incident_events import (
    AlarmDisproven,
    AnchoredOnTheAlarm,
    ChangesRetrieved,
    ChannelsUnread,
    DeploymentChangesRead,
    HypothesisFormed,
    LeadWeighed,
    LogsRetrieved,
    MetricsRetrieved,
    OnsetDetected,
    ResultWithheld,
    RetrievalRequested,
    RetrievalUnanswered,
    RolloutRead,
    ServiceRegisterRead,
)
from investigation_contract import RetrievalChannel
from wording import as_a_sentence_opens, said_as_a_list

from narration.candidates import how_many_candidates
from narration.clauses import NOTHING_MATCHED
from narration.clock import a_minute, a_moment, a_window
from narration.lines import Said
from narration.voices import ARGUS, INVESTIGATOR

# Each signal a window is judged on, by the heading of its column in the walk
# page's metrics table (`web_pages`'s `evidence.html`). The rule's series as a
# noun a sentence can end on, where the column heading drops the article.
_A_SIGNAL_AS_THE_TABLE_HEADS_IT: Final[dict[str, str]] = {
    "error_rate": "errors",
    "p50_ms": "p50",
    "p95_ms": "p95",
    "p99_ms": "p99",
    THE_MEMORY: "memory",
    RULE_READING_FIELD: "the alert rule's series"
}

# How a replica stands to the one replacing it, where the deployment made no
# difference between the two.
_DECLARED_ALIKE: Final = (
    "declared with the same images and settings, as in a restart or a move to another card"
)

# What each retrieval channel is, said so that somebody who has never read the
# spec knows what was asked for. "changes" in particular: it means deploys,
# releases and flag changes that landed on the service, not changes Argus made -
# the flag changes named as the flag provider's history they are read from,
# since Argus reads that history itself too, and a write-up shown the two under
# different names took them for two sources and blamed the shorter read.
_CHANNELS: Final = {
    RetrievalChannel.METRICS: "the service's per-minute metrics",
    RetrievalChannel.LOGS: "the service's log lines",
    RetrievalChannel.CHANGES: ("production change events - deploys and releases, and flag "
                               "changes from the flag provider's history")
}

# This context's events, by which `narrating` hands one here.
InvestigationEvent = (
    RetrievalRequested
    | MetricsRetrieved
    | LogsRetrieved
    | ChangesRetrieved
    | DeploymentChangesRead
    | RolloutRead
    | ServiceRegisterRead
    | ChannelsUnread
    | OnsetDetected
    | AnchoredOnTheAlarm
    | HypothesisFormed
    | AlarmDisproven
    | RetrievalUnanswered
    | ResultWithheld
    | LeadWeighed
)


def said_of_investigation(event: InvestigationEvent) -> Said:
    """What is said of one event of this context, and by whom."""
    match event:
        case RetrievalRequested():
            return _said_of_retrieval_requested(event)
        case MetricsRetrieved():
            return _said_of_metrics_retrieved(event)
        case LogsRetrieved():
            return _said_of_logs_retrieved(event)
        case ChangesRetrieved():
            return _said_of_changes_retrieved(event)
        case DeploymentChangesRead():
            return _said_of_deployment_changes_read(event)
        case RolloutRead():
            return _said_of_rollout_read(event)
        case ServiceRegisterRead():
            return _said_of_service_register_read(event)
        case ChannelsUnread():
            return _said_of_channels_unread(event)
        case OnsetDetected():
            return _said_of_onset_detected(event)
        case AnchoredOnTheAlarm():
            return _said_of_anchored_on_the_alarm(event)
        case HypothesisFormed():
            return _said_of_hypothesis_formed(event)
        case AlarmDisproven():
            return _said_of_alarm_disproven(event)
        case RetrievalUnanswered():
            return _said_of_retrieval_unanswered(event)
        case ResultWithheld():
            return _said_of_result_withheld(event)
        case LeadWeighed():
            return _said_of_lead_weighed(event)
        case _:
            assert_never(event)


def _said_of_retrieval_requested(event: RetrievalRequested) -> Said:
    who = INVESTIGATOR
    text = (
        f"Asked for {_CHANNELS[event.channel]}{_narrowed(event.containing)}, "
        f"{a_window(event.window_start, event.window_end, beside=to_iso(event.at))}"
    )

    return Said(who=who, text=text)


def _narrowed(containing: str | None) -> str:
    """The text a read was narrowed to, as a phrase to follow what it read -
    nothing for a whole read. Said wherever the read is: a timeline that says
    "read the logs" of a narrowed read says the logs held nothing else."""
    return f' containing "{containing}"' if containing is not None else ""


def _said_of_metrics_retrieved(event: MetricsRetrieved) -> Said:
    who = INVESTIGATOR
    # A count where the rows run on, and an absence where they stop. The
    # count is true either way and it describes the wrong thing in the
    # second case: every minute it counts is from before the incident, and
    # the incident is that there are none after. The end is the start
    # of the last minute read, so said as a minute that was read:
    # "stop at" it reads as though that minute were missing too. A read
    # that stopped with no end read no minute, and its count says so.
    text = (
        f"Read the service's metrics - they stop after the minute at "
        f"{a_minute(event.window_end, beside=to_iso(event.at))}, and nothing "
        f"covers the minutes since"
        if event.stopped_before_the_alert and event.window_end is not None else
        f"Read back {len(event.buckets)} minutes of metrics"
    )

    return Said(who=who, text=text)


def _said_of_logs_retrieved(event: LogsRetrieved) -> Said:
    who = INVESTIGATOR
    # One entry may run over several lines.
    read = sum(entry.text.count("\n") + 1 for entry in event.entries)
    text = f"Read back {read} log line{'s' if read != 1 else ''}{_narrowed(event.containing)}"

    return Said(who=who, text=text)


def _said_of_changes_retrieved(event: ChangesRetrieved) -> Said:
    who = INVESTIGATOR
    read = len(event.changes)
    text = f"Read back {read} production change{'s' if read != 1 else ''}"

    return Said(who=who, text=text)


def _said_of_deployment_changes_read(event: DeploymentChangesRead) -> Said:
    who = INVESTIGATOR
    text = _what_a_deployment_read_found(event)

    return Said(who=who, text=text)


def _said_of_rollout_read(event: RolloutRead) -> Said:
    who = INVESTIGATOR
    text = (f"Read how far the deployment had rolled out - "
            f"{_how_far_it_rolled_out(event.account, beside=to_iso(event.at))}")

    return Said(who=who, text=text)


def _said_of_service_register_read(event: ServiceRegisterRead) -> Said:
    who = INVESTIGATOR
    # Whose each dependency is, beside its name: a cause resting on one
    # rests on whose it is, which decided whether anything could be done.
    text = ("Read the service register - " + (
        "the service calls " + ", ".join(
            f"{dependency.name} ({dependency.ownership}, owned by {dependency.owner})"
            for dependency in event.dependencies)
        if event.dependencies else
        "it records nothing the service calls"))

    return Said(who=who, text=text)


def _said_of_channels_unread(event: ChannelsUnread) -> Said:
    who = INVESTIGATOR
    # Said out loud because the page cannot show it any other way: a
    # channel nobody asked for leaves exactly the same gap as one that
    # was read and had nothing in it, and a reader who cannot tell
    # them apart cannot tell an incomplete investigation from an
    # inconclusive one.
    unread = ", ".join(channel.value for channel in event.channels)
    text = (
        f"Did not read {unread}" if event.channels
        else "Read every channel available"
    )

    return Said(who=who, text=text)


def _said_of_onset_detected(event: OnsetDetected) -> Said:
    who = INVESTIGATOR
    # Beside the line's own moment: a fault found a week after it began
    # has an onset that, as a clock time alone, reads as this morning.
    text = (
        f"Placed the start of the incident at "
        f"{a_minute(event.onset, beside=to_iso(event.at))}"
    )

    return Said(who=who, text=text)


def _said_of_anchored_on_the_alarm(event: AnchoredOnTheAlarm) -> Said:
    who = INVESTIGATOR
    # Where it looked from and, in the same breath, that this is not
    # when it began: said as a start, it dated the incident from the
    # moment the alarm went off.
    text = (
        f"Looked from {a_minute(event.minute, beside=to_iso(event.at))}, the "
        f"minute the alarm fired in - nothing dates when the incident began"
    )

    return Said(who=who, text=text)


def _said_of_hypothesis_formed(event: HypothesisFormed) -> Said:
    who = INVESTIGATOR
    text = how_many_candidates(1)

    return Said(who=who, text=text)


def _said_of_alarm_disproven(event: AlarmDisproven) -> Said:
    who = ARGUS
    # The condition the rule reported, because that is the thing found
    # not to be there. Marking the service or the status instead would
    # leave a reader knowing Argus stopped and not what it ruled out -
    # and what they do next depends on which series the rule was about.
    emphasis = event.condition
    # The span and the count both, in the one line, for the reason the
    # event carries both: nothing later checks a disproof, so a reader
    # scanning the timeline is the last check there is. A window that
    # holds fewer minutes than its ends suggest is the one a disproof
    # should be doubted over, and that is invisible unless both are said.
    # Its ends as every other row says a minute, and its signals as the
    # metrics table beside it heads them.
    text = (
        f"{NOTHING_MATCHED} - "
        f"{emphasis} - in {_any_of(event.signals_judged)}, over "
        f"{event.minutes_judged} minute"
        f"{'' if event.minutes_judged == 1 else 's'} read between "
        f"{a_minute(event.earliest_minute, beside=event.latest_minute)} and "
        f"{a_minute(event.latest_minute, beside=event.earliest_minute)}. "
        f"The rule fired rather than the service failing"
    )

    # A disproof that does not name the memory was made over minutes that lack it, and
    # a list one signal shorter is nothing a reader would miss it from.
    if THE_MEMORY not in event.signals_judged:
        text = f"{text}. {as_a_sentence_opens(THE_MEMORY_WENT_UNREAD)}"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_retrieval_unanswered(event: RetrievalUnanswered) -> Said:
    who = ARGUS
    # Argus's voice for all three publishers, though one of them is a
    # mitigation waiting on the service and another is a tool the model
    # asked for. `PlatformUnavailable` is credited the same way and
    # for the same reason: the tier reported a call that failed, and what
    # is said here is the walk's conclusion about what it therefore does
    # not know.
    #
    # What was asked is set apart rather than the minute. The minute
    # places the gap and what was asked is the thing somebody has to go
    # and look at.
    emphasis = event.what_was_asked
    # The minute only where there is one, and said as the thing being
    # judged rather than as the moment of the read. A verification's
    # failed pass is about a minute in the near future - the one being
    # waited for - so "for" reads correctly and "at" would not.
    about = (
        "" if event.minute is None else f" for {a_minute(event.minute)}"
    )
    # The reason last, and only where there is one. It is the half a
    # reader acts on, and it goes after the minute so that neither reads
    # as qualifying the other.
    why = "" if event.because is None else f" - {event.because}"
    text = f"Could not read {emphasis}{about}{why}"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_result_withheld(event: ResultWithheld) -> Said:
    who = ARGUS
    # Argus's voice rather than the agent's: the agent asked and was answered,
    # and it is the run's room, kept by Argus, that would not take the answer.
    # The tool is set apart, as what was asked is where a read went unanswered.
    emphasis = event.what_was_asked
    text = (f"Did not show the agent what {emphasis} answered - it was too large "
            f"for the tokens the run had left")

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_lead_weighed(event: LeadWeighed) -> Said:
    who = INVESTIGATOR
    # The answer owed to whoever wrote it, in their own thread: what the
    # Investigator made of it, set apart, and why - a standing with no
    # reason is a verdict nobody can check.
    emphasis = event.standing.value
    text = f"Weighed the lead from the thread as {emphasis} - {event.reason}"

    return Said(who=who, text=text, emphasis=emphasis)


def _what_a_deployment_read_found(event: DeploymentChangesRead) -> str:
    """A read of what a deployment changed, said as what came back: a diff
    read, or the fact about the history that stood in for one - for where that
    deployment was compared with nothing, "read what it changed" would say its diff
    was read."""
    asked = f"Asked what the deployment of {event.revision} changed"

    match event.comparison:
        case DeploymentComparison.COMPARED:
            return f"Read what the deployment of {event.revision} changed"
        case DeploymentComparison.NOTHING_BEFORE_IT:
            return (f"{asked} - it is the earliest deployment of {event.service} the "
                    f"history holds, so there was nothing before it to compare it against")
        case DeploymentComparison.NOT_DEPLOYED:
            return f"{asked} - no deployment of {event.service} has that revision"
        case DeploymentComparison.NO_REPOSITORY:
            return (f"{asked} - Argus was given no repository for {event.service}, so "
                    f"there was nothing to compare")
        case DeploymentComparison.NO_COMMIT:
            return (f"{asked} - it and the revision deployed before it are not known as "
                    f"two commits of one repository Argus can read, so nothing was compared")
        case DeploymentComparison.SAME_REVISION:
            return (f"{asked} - it replaced a deployment of the same revision, so what it "
                    f"changed is {event.service}'s own settings on the deployment platform")


def _how_far_it_rolled_out(account: RolloutAccount, beside: str) -> str:
    """A rollout said from the read tier's value: how many replicas run which
    revision, and whether the update is paused - described, never judged,
    since a rollout part way through is the ordinary state of every deployment
    for a minute or two.

    A change the platform had yet to look at is said to be not known, with no
    count: each is of the deployment before it.

    A revision the history does not hold is said not to be named, rather than
    left out: a split said with one subject reads as no split at all.

    Replicas that are not available are said by how many, and never beside "all"."""
    progress = account.progress
    serving = progress.replicas_serving
    unavailable = progress.replicas_unavailable
    paused = "; its rolling update is paused" if progress.is_paused else ""
    not_available = (f"{unavailable} replica{' is' if unavailable == 1 else 's are'} "
                     f"not available" if unavailable else "")

    match progress.standing:
        case RolloutStanding.NOT_LOOKED_AT:
            return (f"the platform had not looked at the latest change to it, so how far that "
                    f"change has got is not known yet{paused}")
        case RolloutStanding.NOTHING_RUNNING:
            return (f"no replica is running, of a deployment sized for {progress.replicas_wanted}"
                    f"{f'; {not_available}' if not_available else ''}{paused}")
        case RolloutStanding.CONVERGED:
            every = "its 1 replica runs" if serving == 1 else f"all {serving} replicas run"
            if account.going_out is None:
                return f"{every} one revision, which the history does not name"

            return (f"{every} revision {account.going_out.reference}, "
                    f"deployed at {a_moment(to_iso(account.going_out.occurred_at), beside=beside)}")
        case RolloutStanding.NOT_ALL_AVAILABLE:
            if account.going_out is None:
                return (f"no replica runs an earlier revision, the history does not name the one "
                        f"they run, and {not_available}")

            return (f"no replica runs a revision before {account.going_out.reference}, deployed "
                    f"at {a_moment(to_iso(account.going_out.occurred_at), beside=beside)}, and "
                    f"{not_available}")
        case RolloutStanding.CONVERGING:
            return (f"{_the_split(account, beside)}"
                    f"{f'; {not_available}' if not_available else ''}{paused}")
        case _:
            assert_never(progress.standing)


def _the_split(account: RolloutAccount, beside: str) -> str:
    """How many replicas run the revision going out and how many the one before
    it, both named, with the size where the update runs more or fewer than it:
    the count serving alone reads as the fleet the rollout finishes with.

    Where the two are of one revision, what did change between them is said: one
    revision named twice reads as no split at all.

    Where every replica left is replaced by one alike, the two are not what the
    replicas are between, and the line is of the replacing."""
    behind = account.replicas_on_the_deployment_before

    if behind == 0:
        return _the_replacing(account, beside)

    progress = account.progress
    serving = progress.replicas_serving
    on_the_latest = serving - behind
    alike = account.replicas_replaced_alike
    going_out = (f"revision {account.going_out.reference}, deployed at "
                 f"{a_moment(to_iso(account.going_out.occurred_at), beside=beside)},"
                 if account.going_out is not None
                 else "a revision the history does not name")
    before_it = (f"revision {account.before_it.reference}" if account.before_it is not None
                 else "an earlier revision the history does not name")
    sized = (f", of a deployment sized for {progress.replicas_wanted}"
             if serving != progress.replicas_wanted else "")
    one_revision = ("; both deployments are of the same revision, and what changed between them "
                    "is the application's own settings on the deployment platform, which no "
                    "comparison of revisions can show"
                    if account.is_between_deployments_of_one_revision else "")
    replaced_alike = (f"; {alike} of those on the later deployment "
                      f"{'is' if alike == 1 else 'are'} still to be replaced, by "
                      f"{'one' if alike == 1 else 'ones'} {_DECLARED_ALIKE}" if alike else "")

    return (f"{on_the_latest} of {serving} replica{'' if serving == 1 else 's'} "
            f"run{'s' if on_the_latest == 1 else ''} {going_out} and {behind} "
            f"still run{'s' if behind == 1 else ''} {before_it}{sized}{one_revision}"
            f"{replaced_alike}")


def _the_replacing(account: RolloutAccount, beside: str) -> str:
    """How many replicas have been replaced so far, where each is by one alike, and
    the latest deployment - which is not said to be what they run: a setting the
    deployment names and does not hold may have changed since they read it."""
    progress = account.progress
    sized = (f", of a deployment sized for {progress.replicas_wanted},"
             if progress.replicas_serving != progress.replicas_wanted else "")
    latest = (f"; the latest deployment is of revision {account.going_out.reference}, deployed "
              f"at {a_moment(to_iso(account.going_out.occurred_at), beside=beside)}"
              if account.going_out is not None else "")

    return (f"{progress.replicas_updated} of {progress.replicas_serving} "
            f"replica{'' if progress.replicas_serving == 1 else 's'} "
            f"{'has' if progress.replicas_updated == 1 else 'have'} been replaced so far"
            f"{sized} by ones {_DECLARED_ALIKE}{latest}")


def _any_of(signals: Sequence[str]) -> str:
    """The signals a disproof was judged on, each by the heading of its column
    in the metrics table, said as a list a person reads.

    The table's word rather than the field's: the line and the table sit on one
    page, and `p95_ms` above a column headed `p95` is one signal said two ways.
    A signal the table has no column for is said as it arrived, as `clock` says
    a value that is not a time.
    """
    return said_as_a_list(
        [_A_SIGNAL_AS_THE_TABLE_HEADS_IT.get(signal, signal) for signal in signals],
        joined_by="or"
    )
