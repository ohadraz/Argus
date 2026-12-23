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
from typing import NamedTuple

from agent_runtime import ToolCall, ToolResult, served_by_name
from core.replay import CallType, Replay
from evidence_contract import DeploymentChanges, EvidenceWindows
from incident_events import Narrator, ResultWithheld, RetrievalUnanswered, nobody
from investigation_contract import Reading, RetrievalChannel

from investigation_agent.budget import InvestigationSettings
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

    The fetchers are named, never defaulted. Each one is a channel asked over a
    connection somebody opened, so a default here would be this class deciding
    where a deployment's servers are - and a test that forgot to name one would
    reach the real read tier rather than failing.

    `replay` is where a served retrieval leaves its receipt (spec §4 principle
    6), and defaults to one that reaches nobody, exactly as the narrator beside
    it does. Kept here rather than in each channel because this is the one place
    every call passes through: three channels each keeping their own receipt
    would be three chances to forget, and a fourth added later would arrive
    silent.

    `final_answer` never arrives here. It is the loop's exit and produces no
    evidence, so a call to it that reached this far would be a mistake in the
    loop rather than in the model - and it is reported as a call this cannot
    serve, like any other name that is not a channel.
    """

    def __init__(self,
                 service: str,
                 onset: str,
                 alert_time: str | None,
                 settings: InvestigationSettings,
                 fetch_metrics: MetricsFetcher,
                 fetch_logs: LogFetcher,
                 fetch_change_events: ChangeFetcher,
                 fetch_dependencies: DependencyFetcher,
                 fetch_what_a_deployment_changed: DeploymentDiffFetcher,
                 fetch_rollout: RolloutFetcher,
                 # Whether any reading covers the minutes from the onset on.
                 # Defaulted to the covered case so that every construction which
                 # does not say otherwise keeps the window it had.
                 *,
                 windows: EvidenceWindows,
                 readings_cover_the_incident: bool = True,
                 # The rule that paged, whose series a metrics read carries
                 # beside the five. `None` for an alert naming no rule, which is
                 # read for the five alone.
                 rule: str | None = None,
                 narrator: Narrator | None = None,
                 replay: Replay | None = None,
                 having_read: Sequence[Reading] = ()) -> None:
        self._service = service
        self._onset = onset
        self._settings = settings
        self._windows = windows
        self._alert_time = alert_time
        self._rule = rule
        self._readings_cover_the_incident = readings_cover_the_incident
        self._narrator = narrator if narrator is not None else Narrator("", nobody)
        self._replay = replay if replay is not None else Replay("")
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

        A receipt is kept for what was served and for nothing else, and kept
        here, whether or not the model is shown the answer: it records a call
        Argus made (spec §4 principle 6), and a read withheld was still made. A
        reading is exactly the evidence that a channel was actually read - a
        tool name that is no channel, a window that ends before it starts, a
        window already read, all come back without one - and a row for those
        would be a receipt for a call nobody made, in a table something later
        counts retrievals in.

        A channel that would not answer is said here, at the one point every
        call passes through, rather than at each channel that could discover it.
        Which is a different question from the receipt above: a failed call is
        not a retrieval and gets no row, and it is still a gap in the evidence
        that a person reading the incident has to be able to see. What is said
        is only that the channel did not answer - the loop goes on, because the
        model has been told and may read something else instead.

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
            self._record(call, answer.reading, answer.result)

        self._held.append(_Held(call, answer, release))

        return answer.result

    def settle(self, withheld: Collection[str]) -> None:
        """Says what each call held since the last settling did, now that it is
        known which the model is shown.

        A call sent keeps what it would always have kept: its account
        published, its reading and any deployment it read. A call in `withheld`
        keeps none of them - every reader of a read's account takes its lines as
        what the model saw - and leaves one line saying its answer was not
        shown, so the read is neither lost nor taken as read. Its receipt stays,
        written as it was served (`hold`).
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

        self._held.clear()

    def _record(self,
                call: ToolCall,
                reading: Reading,
                result: ToolResult) -> None:
        """Writes down one retrieval.

        The window recorded is the one that was read, not the one that was
        asked for. They differ whenever a default was supplied or a ceiling
        applied, and an entry naming the arguments alone stands in for a call
        that was never made. What the model asked for is kept beside it, since
        the gap between the two is the whole account of what a channel did with
        a request.

        The reading is taken as an argument rather than read back off the
        result, because it is what says the call was served at all - a
        signature that could be handed a retrieval which never happened would
        need a guard here, and the caller has already made that decision.
        """
        self._replay.record(
            call_type=CallType.MCP,
            target=call.name,
            request={
                "arguments": dict(call.arguments),
                "window_start": reading.window_start,
                "window_end": reading.window_end
            },
            response={"content": result.content}
        )

    def _serve(self, call: ToolCall, narrator: Narrator) -> Served:
        return served_by_name(call, {
            METRICS_TOOL: lambda call: read_metrics(
                call, self._alert_time, self._rule, self._fetch_metrics, self._readings,
                narrator
            ),
            LOGS_TOOL: lambda call: read_logs(
                call, self._onset, self._alert_time, self._fetch_logs,
                self._readings, narrator, self._settings, self._windows
            ),
            CHANGES_TOOL: lambda call: read_changes(
                call, self._service, self._onset, self._alert_time,
                readings_cover_the_incident=self._readings_cover_the_incident,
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
