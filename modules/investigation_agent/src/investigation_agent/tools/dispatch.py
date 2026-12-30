"""What happens when the model calls one of the tools it was offered.

One call in, one result out, the routing between them, and a record of what
has been read. Every channel's own behaviour - its window, its default, its
ceiling - stays with the channel; what lives here is which name reaches which
channel, what happens to a name that reaches none, and what the investigation
has to show for itself afterwards.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Sequence
from datetime import datetime
from typing import NamedTuple

from agent_runtime import ToolCall, ToolResult, served_by_name
from evidence_contract import DeploymentChanges, EvidenceWindows
from incident_events import Narrator, ResultWithheld, RetrievalUnanswered
from investigation_contract import MinutesSinceTheOnset, Reading, RetrievalChannel

from investigation_agent.budget import InvestigationSettings
from investigation_agent.onset import what_is_known_since
from investigation_agent.retrieval import (
    ChangeFetcher,
    DependencyFetcher,
    DeploymentDiffFetcher,
    LogFetcher,
    MetricsFetcher,
    RolloutFetcher,
)
from investigation_agent.tools.answer import ANSWER_TOOL
from investigation_agent.tools.changes import CHANGES_TOOL, read_changes
from investigation_agent.tools.dependencies import DEPENDENCIES_TOOL, read_dependencies
from investigation_agent.tools.deployments import (
    DEPLOYMENT_DIFF_TOOL,
    read_what_a_deployment_changed,
)
from investigation_agent.tools.logs import LOGS_TOOL, read_logs
from investigation_agent.tools.metrics import METRICS_TOOL, read_metrics
from investigation_agent.tools.results import Served, could_not_serve
from investigation_agent.tools.rollouts import ROLLOUT_TOOL, read_the_rollout

logger = logging.getLogger(__name__)


class Dispatcher:
    """One tool call in, one tool result out.

    It holds the three facts a window is anchored on - the service, the onset
    the loop measured, and the moment the alert fired - so that a model naming
    no window still gets the right one rather than the retrieval source's own
    idea of a default.

    `having_read` is what the investigation read before the model's first
    turn - in practice the metrics, which the loop reads itself to locate the
    onset. Told here so that the record of what was read is one record, and so
    that a model asking for the same fixed span again is refused like any other
    repeat: those minutes are already in front of it, in the opening message.

    It also remembers what it has served, which does two jobs. A window asked
    for twice is refused rather than read again: the model already has those
    lines, and serving them costs a retrieval and a turn's worth of tokens to
    tell it nothing. And what was read is what a later round is shown, so that
    a round bought by a refutation does not pay again for the same evidence.

    The memory is per investigation, not per incident. A later round is told
    what an earlier one read in its opening message, but is free to read it
    again - the evidence is not in *its* transcript, and re-reading is how it
    gets there.

    Nothing here is defaulted. Each fetcher is a channel asked over a connection
    somebody opened, so a default would be this class deciding where a
    deployment's servers are. A fact about the incident left out would be
    another read than the one meant, and a narrator left out a read nobody hears
    of.

    `final_answer` never arrives here. It is the loop's exit and produces no
    evidence, so a call to it that reached this far would be a mistake in the
    loop rather than in the model - and it is reported as a call this cannot
    serve, like any other name that is not a channel.
    """

    def __init__(self,
                 service: str,
                 onset: datetime,
                 alert_time: datetime | None,
                 settings: InvestigationSettings,
                 fetch_metrics: MetricsFetcher,
                 fetch_logs: LogFetcher,
                 fetch_change_events: ChangeFetcher,
                 fetch_dependencies: DependencyFetcher,
                 fetch_what_a_deployment_changed: DeploymentDiffFetcher,
                 fetch_rollout: RolloutFetcher,
                 *,
                 windows: EvidenceWindows,
                 # What is known of the minutes from the onset on, until a
                 # metrics read that is sent says.
                 minutes_since_the_onset: MinutesSinceTheOnset,
                 # The minute that answer is about, and a later read is asked
                 # about too: the one the alert states, where it states one.
                 asked_since: datetime,
                 # The rule that paged, whose series a metrics read carries
                 # beside the five. `None` for an alert naming no rule, which is
                 # read for the five alone.
                 rule: str | None,
                 narrator: Narrator,
                 having_read: Sequence[Reading]) -> None:
        self._service = service
        self._onset = onset
        self._settings = settings
        self._windows = windows
        self._alert_time = alert_time
        self._rule = rule
        self._minutes_since_the_onset = minutes_since_the_onset
        self._asked_since = asked_since
        self._narrator = narrator
        self._fetch_metrics = fetch_metrics
        self._fetch_logs = fetch_logs
        self._fetch_change_events = fetch_change_events
        self._fetch_dependencies = fetch_dependencies
        self._fetch_what_a_deployment_changed = fetch_what_a_deployment_changed
        self._fetch_rollout = fetch_rollout
        self._readings: list[Reading] = list(having_read)
        self._deployment_changes: dict[str, DeploymentChanges] = {}
        self._held: list[_Held] = []

    @property
    def deployment_changes(self) -> dict[str, DeploymentChanges]:
        """What each deployment this investigation looked into changed, by its
        revision - the first answer about each, since a deployment asked about
        twice changed one thing.

        Kept for the walk, which answers a candidate blaming a file by the
        deploy whose diff names it. A copy, for the reason `readings` is one.
        """
        return dict(self._deployment_changes)

    @property
    def minutes_since_the_onset(self) -> MinutesSinceTheOnset:
        """What is known of the minutes from the onset on, by the last read of the
        metrics that answered.

        Held here because a later read arrives here and the change window asks it
        here, so the window and the findings cannot disagree.
        """
        return self._minutes_since_the_onset

    @property
    def channels_unread(self) -> list[RetrievalChannel]:
        """The channels this investigation never asked about.

        Derived from what was served rather than tracked separately: a channel
        is unread exactly when nothing it produced is in the record, and two
        accounts of the same fact would eventually disagree.
        """
        read = {reading.channel for reading in self._readings}

        return [channel for channel in RetrievalChannel if channel not in read]

    @property
    def readings(self) -> list[Reading]:
        """What this investigation has read, in the order it read it.

        A copy, because it is a record: something reading it later must not be
        able to edit what happened, and this list is still being appended to.
        """
        return list(self._readings)

    def hold(self, call: ToolCall) -> ToolResult:
        """Serves one call the model made, labelled with the call it answers -
        with its account held until `settle` says whether the model is shown it.

        A name that is not a channel comes back as a failed result rather than
        as an exception: a model that invented a tool has misunderstood
        something the correction is cheap for - but only if it is told, and
        silently ignoring the call would leave it waiting on a result that
        never comes.

        A reading is exactly the evidence that a channel was actually read: a
        tool name that is no channel, a window that ends before it starts, a
        window already read, all come back without one.

        A channel that would not answer is said here, at the one point every
        call passes through, rather than at each channel that could discover it:
        a failed call is a gap in the evidence that a person reading the
        incident has to be able to see. What is said is only that the channel
        did not answer - the loop goes on, because the model has been told and
        may read something else instead.

        The reading is kept at once rather than at `settle`, so a second call in
        the same turn for the same window is refused as a repeat; one withheld
        is forgotten again there, since the model never saw it.
        """
        narrator, release = self._narrator.holding()
        answer = self._serve(call, narrator)

        if answer.unanswered is not None:
            logger.warning("channel did not answer", exc_info=answer.unanswered.failure, extra={
                "what_was_asked": answer.unanswered.what_was_asked,
                "because": answer.unanswered.because
            })
            narrator.say(
                RetrievalUnanswered,
                incident_id=narrator.incident_id,
                what_was_asked=answer.unanswered.what_was_asked,
                because=answer.unanswered.because
            )

        if answer.reading is not None:
            self._readings.append(answer.reading)

        self._held.append(_Held(call, answer, release))

        return answer.result

    def settle(self, withheld: Collection[str]) -> None:
        """Says what each call held since the last settling did, now that it is
        known which the model is shown.

        A call sent keeps what it would always have kept: its account
        published, its reading and any deployment it read - and a metrics read
        answers what an unanswered first one could not. A call in `withheld`
        keeps none of them - every reader of a read's account takes its lines as
        what the model saw - and leaves one line saying its answer was not
        shown, so the read is neither lost nor taken as read.
        """
        for held in self._held:
            if held.call.id in withheld:
                if held.answer.reading is not None:
                    self._readings.remove(held.answer.reading)

                logger.warning("tool result withheld", extra={"tool": held.call.name})
                self._narrator.say(ResultWithheld, incident_id=self._narrator.incident_id,
                                   what_was_asked=held.call.name)

                continue

            held.release()

            if held.answer.deployment_read is not None:
                self._deployment_changes.setdefault(held.answer.deployment_read.revision,
                                                    held.answer.deployment_read.changes)

            if held.answer.minutes_read is not None:
                self._minutes_since_the_onset = what_is_known_since(
                    self._asked_since, held.answer.minutes_read
                )

        self._held.clear()

    def _serve(self, call: ToolCall, narrator: Narrator) -> Served:
        return served_by_name(call, {
            METRICS_TOOL: lambda call: read_metrics(
                call, self._service, self._alert_time, self._rule, self._fetch_metrics,
                self._readings, narrator
            ),
            LOGS_TOOL: lambda call: read_logs(
                call, self._service, self._onset, self._alert_time, self._fetch_logs,
                self._readings, narrator, self._settings, self._windows
            ),
            CHANGES_TOOL: lambda call: read_changes(
                call, self._service, self._onset, self._alert_time,
                minutes_since_the_onset=self._minutes_since_the_onset,
                fetch_change_events=self._fetch_change_events,
                already_read=self._readings, narrator=narrator, windows=self._windows
            ),
            DEPENDENCIES_TOOL: lambda call: read_dependencies(
                call, self._service, self._fetch_dependencies, narrator
            ),
            DEPLOYMENT_DIFF_TOOL: lambda call: read_what_a_deployment_changed(
                call, self._service, self._fetch_what_a_deployment_changed, narrator
            ),
            ROLLOUT_TOOL: lambda call: read_the_rollout(
                call, self._service, self._fetch_rollout, narrator
            )
        }, unknown=_no_such_channel)


class _Held(NamedTuple):
    """One call served and not yet settled: the call, what it produced, and
    what publishes the account it gave."""

    call: ToolCall
    answer: Served
    release: Callable[[], None]


def _no_such_channel(call: ToolCall) -> Served:
    """A call to a tool that is no channel, answered with the ones there are."""
    logger.warning("unknown tool called", extra={"tool": call.name})

    return could_not_serve(
        call,
        f"there is no tool called {call.name!r}. The tools available are "
        f"{METRICS_TOOL}, {LOGS_TOOL}, {CHANGES_TOOL}, "
        f"{DEPENDENCIES_TOOL}, {DEPLOYMENT_DIFF_TOOL}, {ROLLOUT_TOOL} and "
        f"{ANSWER_TOOL}."
    )
