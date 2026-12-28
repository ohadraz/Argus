"""One investigation: a conversation the model drives and the loop bounds.

Two things are deliberately not the model's. The onset is measured before its
first turn, and stated as a fact - a sampled anchor would make two
investigations of one incident incomparable and the eval suite a measurement
of noise. And the budget is arithmetic done between turns, never expressed to
the model, because a bound it could ask to extend is not a bound.

Everything else is the model's: which channel to read, over what window, in
what order, and when it has seen enough. The loop's job is to carry out what
it asks for, tell it what came back, and stop it when it has spent what it was
given.

The loop reads the metrics and the placement here; which minute it works from
is `onset.py`'s judgement, and what the model is told first is `opening.py`'s
message.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any, Final, NamedTuple, NoReturn

from agent_runtime import (
    RETRIEVED_TEXT_IS_DATA,
    AnswerTruncated,
    Ask,
    Bound,
    Budget,
    Conversations,
    CountsRejections,
    Ended,
    Exchange,
    ModelDidNotAnswer,
    ModelPolicy,
    ModelRefused,
    OutOfTime,
    ToolCall,
    ToolDefinition,
    ToolResult,
    Turn,
    converse_until,
    count_rejections,
    on_one_line,
    the_calls,
    told_next,
    within_room,
)
from anomaly import (
    AnomalyThresholds,
    could_hide_an_incident,
    has_a_reading_since,
)
from conversation_contract import (
    Leads,
    Standing,
    ThreadMessage,
    Weighing,
    labelled,
    not_yet_shown,
)
from core import parse_iso, said_in_its_words, to_iso
from core.models import Alert
from core.replay import CallType, Recorder, Replay
from core.still_wanted import StillWanted
from evidence_contract import EvidenceWindows, MetricBucket, RecordedPlacement
from incident_events import (
    ChannelsUnread,
    MetricsRetrieved,
    Narrator,
    PlacementRecorded,
    Publisher,
    RetrievalRequested,
    RetrievalUnanswered,
)
from investigation_contract import (
    EstablishedOnset,
    Evidence,
    FailureMode,
    Findings,
    HowTheMinuteIsKnown,
    Hypothesis,
    Reading,
    RetrievalChannel,
)
from mitigation_contract import Attempt
from pydantic import ValidationError

from investigation_agent.budget import InvestigationSettings, a_budget_for
from investigation_agent.candidates import say_formed, undetermined_hypothesis
from investigation_agent.onset import (
    a_flat_window_short_of_the_alarms_minute,
    the_onset_or_an_ending,
    the_window_opens_inside_the_incident,
    where_the_rows_stop,
)
from investigation_agent.opening import (
    HOW_A_LEAD_IS_TAKEN,
    OpeningMessage,
    a_lead_as_a_line,
    the_opening_message,
)
from investigation_agent.retrieval import (
    ChangeFetcher,
    DependencyFetcher,
    DeploymentDiffFetcher,
    LogFetcher,
    MetricsFetcher,
    PlacementFetcher,
    RolloutFetcher,
)
from investigation_agent.tools import (
    ANSWER_TOOL,
    HYPOTHESES_ARG,
    METRICS_TOOL,
    READ_TIER_HELD,
    Dispatcher,
    ReadTierTools,
    investigator_tools,
)
from investigation_agent.tools.weighing import (
    LEAD_ARG,
    REASON_ARG,
    STANDING_ARG,
    WEIGH_TOOL,
    weigh_lead_tool,
)

# What the model is told it is doing, in the one message Argus writes as prose.
# It lives with the loop rather than with the adapter because it describes this
# loop's job - what the tools are for and what ends the conversation - and an
# adapter that carried it would be describing a caller it does not have.
BRIEF: Final = f"""\
You are the Investigator in an autonomous incident-response system. One \
production incident is described below. Find what caused it.

You have six ways to read evidence and one way to finish. Ask for whatever \
you need, in whatever order, over whatever windows look worth reading - that \
judgement is the reason you are here rather than a fixed sequence of reads. \
When you have seen enough, call {ANSWER_TOOL}.

Three of the six answer about something other than a stretch of time, and are \
easy to leave unread for that reason. One says what this service calls and whose \
each of those is. One says what a deployment changed, and it is the answer \
to a question the rest of the evidence cannot settle: a deployment that shipped \
bad code and a deployment that shipped a broken configuration value arrive \
identically and are fixed differently, so where a deployment is your best \
explanation, read what was in it before naming which of the two it was. It takes \
the revision the change channel gave you.

The third says whether the deployment that landed actually finished arriving, \
and it settles a question the change channel cannot even raise. A deploy history \
records syncs that completed; a rollout that stopped part way is in none of \
them, and for as long as it is stopped the service is running two versions at \
once - which fails the requests that cross between them and leaves neither \
revision at fault. So where a deployment precedes the onset, read the rollout \
before you blame the revision it carried. A deployment that converged is an \
answer worth having too: it rules the split out and leaves the revision itself \
as the subject.

One of the series you already have separates two causes that are otherwise \
identical, and it is easy to read past because it is not a symptom. \
`cpu_limit_cores` is the capacity a minute was served with. Held at one value \
across the window, it is capacity the load outgrew; taking more than one value, \
it is a controller that will not settle - and at the bottom of every cycle those \
two agree on the alert, the latency, the traffic and the change channels alike. \
So before naming the load outgrowing a resource, or a resource consumed on its \
own, look at what that series did across the window.

Where the service's replicas run is in front of you too, read once at the \
onset, and it is the only record of a cause nothing deployed. A platform can \
move a replica onto another node with nothing changing in the deploy history, \
the diff or the flags - and where that node carries a different accelerator \
card, the replica can answer differently from the rest without failing or \
slowing: it decides differently. So where the service's answers changed with no \
deployment at the onset, look for a pod marked started at the onset on an \
accelerator the pods serving before it do not run on.

Judge only from the evidence you actually retrieved. Saying the cause is \
undetermined is a correct and expected answer, not a failure: every window is \
bounded, and a cause outside the one you read will not be in it. A \
confident-sounding guess is worse than an honest "I don't know", because a \
human reading it cannot tell the two apart.

`confidence` is your probability that the cause you named is the real one, \
given this evidence - a probability, so 0.0 to 1.0 inclusive and nothing \
outside it. Calibrate it against what the evidence does, not against how \
cautious you feel: 0.9 to 1.0 when something in the evidence records the cause \
directly, 0.7 to 0.9 when it strongly implies it and nothing else in view \
accounts for the symptoms, 0.5 to 0.7 when it is the best of several \
explanations the evidence permits, and below 0.5 you are guessing - prefer no \
cause at all. Being the only thing on offer is not being the best of several: \
a lone explanation nothing in the evidence supports belongs below 0.5, not in \
the middle of the range.

`subject` names the specific thing the cause is about, as one name with no \
spaces. A feature flag, a revision or a service this one depends on is copied \
verbatim, as the evidence spells it; a file by its path in the repository; a \
key nested in a configuration file by its full dotted path, `section.key`. \
Something acts on that name, so a description of the thing identifies nothing.

`from_state` and `to_state` are what that subject moved between, in the words \
the evidence uses - `off` and `on` for a feature flag, two versions for a \
deployment. Both or neither: a cause that is not a change from one state to \
another names no states at all. Do not leave them to be read back out of your \
summary - a sentence that merely uses the word "off" is not a transition, and \
whatever reads it cannot tell the difference.

`faulting_service` is different from all of those, and it is an address rather \
than a description: it names the service that will be acted on. Fill it in when \
the fault is in a service this one calls and the organisation owns - which is \
what `get_service_dependencies` tells you, and the only thing that tells you, \
since a host name is a spelling somebody chose. Name it exactly as the register \
does, because that is the name the platform knows it by. An answer of \
`internal-dependency-failure` naming no service is one nothing can act on; \
every other cause leaves this null, because the service at fault is the one \
that alerted.

Give every explanation the evidence supports, best first. The one you name \
first is tried first, and the rest are tried in turn if it does not help.

""" + RETRIEVED_TEXT_IS_DATA

# The read tier's name for the placement tool, which is what the replay log
# files the loop's own read under - the vocabulary a reader of the log counts
# reads by, whichever caller asked.
_PLACEMENTS_TOOL: Final = "get_placements"

# One instant, as the tools write one: a date and a time to the minute or finer,
# with its zone where one is given. What a cited `at` has to be to be kept.
_ONE_INSTANT: Final = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?"
)

# Pydantic's name for an error a validator raised as a `ValueError`, and the key
# of its context the raised error is held under - the validator's own sentence.
_PYDANTIC_VALUE_ERROR: Final = "value_error"
_PYDANTIC_RAISED_ERROR: Final = "error"

# Where an explanation's evidence is, as the answer tool names it.
_SUPPORTING_EVIDENCE: Final = "supporting_evidence"

logger = logging.getLogger(__name__)


_A_TURN_THAT_ANSWERED_NOTHING: Final = (
    "That turn asked for nothing and answered nothing. Ask for the evidence you need, "
    f"or call {ANSWER_TOOL} with what you have."
)

ONE_TURN_LEFT: Final = (
    "This is your last turn: there is no budget for another retrieval. Answer now, "
    f"with {ANSWER_TOOL}, from what you have already read."
)

# What the last turn adds where a lead has been shown: there is no turn after
# it to weigh in, and an answer given there without a weighing beside it is
# taken with the lead unweighed.
WEIGH_IN_THE_LAST_TURN: Final = f" Weigh every lead with {WEIGH_TOOL} in that same turn."

# Said of a weighing made in a turn that gave no answer: it is kept for an
# investigation that ends without one, and is not what an answer is taken with.
_WEIGH_AGAIN_BESIDE_THE_ANSWER: Final = (
    f" Weigh it again in the turn you call {ANSWER_TOOL}, against the answer you give."
)


@dataclass(frozen=True, kw_only=True)
class Investigator:
    """What finds the cause of an incident - built once, by the worker's root,
    from everything it needs, and asked with an incident.

    Every field but the last four is required, so that one left out is a type
    error where this is built rather than a collaborator that does nothing; the
    four default to the real thing. What is known of the incident is no field
    here: it comes with each call of `investigate`. The collaborators are the
    real retrieval calls and the real model in production and doubles in a test,
    with no monkeypatching either way.

    `conversations` is how the model is reached: which provider answers is the
    composition root's to choose. It is a factory rather than a conversation
    because the conversation has to be built from the incident, the recorder and
    this agent's policy, and the incident is not known until an investigation is
    asked for; a test hands over one that returns its script. `model` is the one
    it asks, named in that provider's catalogue - the provider's to configure,
    and so handed in rather than read off `settings`, which are this agent's.

    `publisher` and `recorder` are the process's, one of each for every
    incident. They change nothing about the conclusion, which is the same
    whether or not anybody is listening or filing the receipts, and everything
    about what can be said of it afterwards (spec §4 principles 8 and 6).

    `windows` is how wide a channel's default window is and how wide any may
    be: the read tier serves the same windows, and both read them from the one
    declaration (`evidence_contract.EvidenceWindows`).

    `read_tier_tools` is how the read tier is asked for the three of its reads the
    Investigator holds (`READ_TIER_HELD`), as it declares them. Asked once an
    investigation, where the model is first asked anything, and never by one that
    ends before then: nothing is offered to a model that is never asked.

    `sleep` is the wait between reads of the metrics while the minute the alert
    fired in has not been reported yet - real time in production, nothing at all
    in a test.

    `open_with` writes the opening message, and is a seam for what the loop
    hands it rather than for what it writes: every value it is handed is one
    the loop measured or was given, and a test of the loop asserts those, where
    a test of the message asserts the prose.

    `budget_for` makes the budget one investigation is held to, from `settings`.
    What makes one rather than one, because a budget is spent by the
    investigation it bounds and this outlives every investigation it is asked
    for.

    `rejected` is told of each answer sent back, by the check that refused it.
    """

    settings: InvestigationSettings
    windows: EvidenceWindows
    model: str
    thresholds: AnomalyThresholds
    conversations: Conversations
    publisher: Publisher
    recorder: Recorder
    read_tier_tools: ReadTierTools
    fetch_metrics: MetricsFetcher
    fetch_logs: LogFetcher
    fetch_change_events: ChangeFetcher
    fetch_dependencies: DependencyFetcher
    fetch_what_a_deployment_changed: DeploymentDiffFetcher
    fetch_rollout: RolloutFetcher
    fetch_placements: PlacementFetcher
    sleep: Callable[[float], None] = time.sleep
    open_with: OpeningMessage = the_opening_message
    budget_for: Callable[[InvestigationSettings], Budget] = a_budget_for
    rejected: CountsRejections = count_rejections

    def investigate(self,
                    alert: Alert,
                    incident_id: str,
                    *,
                    already_read: Sequence[Reading],
                    already_refuted: Sequence[Attempt],
                    still_wanted: StillWanted,
                    leads: Leads,
                    established_onset: EstablishedOnset | None,
                    earlier_candidates: int) -> Findings:
        """Investigates one incident as a tool-use conversation (spec §9),
        returning what it concluded - including that it concluded nothing.

        The metrics are read first and the onset located from them, before the
        model has seen anything. That is not a retrieval the model was denied: it
        may read the metrics again itself. It is that the anchor every window is
        measured from must be the same on every run of the same incident.

        From there the model decides. Each turn it asks for evidence, gets it, and
        asks again; the loop ends when it calls the answer tool, or when a bound
        binds and it is reported as having run out - naming which bound, because "I
        ran out of time" and "I read everything I was allowed to and still could
        not tell" call for different things from the human who reads it.

        `already_refuted` and `already_read` are how a later round differs from a
        first, which hands both over empty. The refutations are the valuable half:
        a cause was named, acted on, and the service stayed broken, which is
        evidence no amount of reading would have produced.

        `established_onset` is the third, and the one a later round must not work
        out for itself. An incident has one beginning, and the window a later round
        reads is one Argus has since acted on: a departure found there is what
        followed the action - a flap after a revert - rather than a better reading
        of when the incident began. Handed one, the round works from it, grade and
        all, and announces no onset of its own. `None` is a first round's, which
        measures one.

        `earlier_candidates` is how many candidates the incident's earlier rounds
        formed, and what this round numbers its own from (`Hypothesis.number`): a
        candidate is said by its number the moment it is formed, so the count has
        to be in hand then.

        `still_wanted` is asked before every turn, which is the one place a
        withdrawn incident can be noticed without discarding an answer already paid
        for. A turn in flight comes back and is recorded; the next is not asked for.

        `leads` is what people have told the incident in its thread so far, asked
        before each turn. The opening message carries every lead there is when the
        investigation starts, each labelled and with whatever an earlier round made
        of it; one written since rides on the next tool result. `final_answer` is
        refused while a lead shown is unweighed and a turn remains to weigh it in.
        """
        alert_time = to_iso(alert.started_at) if alert.started_at is not None else None
        narrator = Narrator(incident_id, self.publisher)
        # Built here for the same reason the narrator beside it is: both bind this
        # incident to a collaborator this was built with, and both would otherwise
        # have to thread an incident id through every call that uses them.
        replay = Replay(incident_id, self.recorder)
        speak = self.conversations(
            incident_id,
            self.recorder,
            policy=ModelPolicy(
                model=self.model,
                effort=self.settings.investigation_effort,
                brief=BRIEF
            )
        )

        metric_buckets, metrics_answered = _the_metrics_read(
            alert, alert_time, self.fetch_metrics, self.settings, self.thresholds,
            established_onset, narrator, replay, self.sleep
        )
        the_onset = the_onset_or_an_ending(
            alert, incident_id, earlier_candidates, metric_buckets,
            metrics_answered=metrics_answered, thresholds=self.thresholds,
            established_onset=established_onset, narrator=narrator
        )

        if isinstance(the_onset, Findings):
            return the_onset

        established, stated_onset = the_onset
        onset = established.minute
        how_the_minute_is_known = established.how_known

        # Read here, after the onset and before the model is asked anything, for the
        # reason the metrics are read above: a pin to a card is decided from it, and
        # what a later node acts on cannot depend on whether the model thought to
        # ask. Against the onset, because which pods started at it is what makes a
        # card a suspect - and said to be against the alarm's minute where that is
        # all the minute is, since a pod placed then is not one placed as the
        # incident began.
        placement = _the_placement_recorded(
            alert.service, onset, self.fetch_placements, narrator, replay,
            against_the_alarm=how_the_minute_is_known is HowTheMinuteIsKnown.NOTHING_DATES_IT
        )

        # Whether the window says anything at all about the incident's own minutes.
        # Measured here because here is the only place holding both the onset and the
        # buckets, and carried out on the findings because what reads it - the gate
        # deciding whether an action could ever be confirmed - has the onset alone.
        #
        # Asked of the stated minute wherever the alert states one, because the
        # question is about the alert's claim: whether the minutes it dates were ever
        # read. A measured onset cannot answer it - it is a minute of this very window,
        # so asked of that one the answer is yes whatever came after - and the gate
        # pairs this with the stated onset, so the two have to be about one minute.
        the_incident_was_read = has_a_reading_since(metric_buckets, stated_onset or onset)

        dispatcher = Dispatcher(
            service=alert.service,
            onset=onset,
            alert_time=alert_time,
            # The rule the read above was made for, so the model's own re-read
            # comes back with the same columns rather than without the one this
            # alarm fired on.
            rule=alert.rule,
            settings=self.settings,
            windows=self.windows,
            # The same measurement the findings carry, handed here because it decides
            # a window as well as a gate: where no reading covers the incident's
            # minutes the onset is the last one before the evidence stopped, and what
            # stopped it lies at or after it.
            readings_cover_the_incident=the_incident_was_read,
            narrator=narrator,
            # The same `Replay` the metrics read above went through, so that every
            # call one investigation made reaches one place: what the model was
            # asked and what the tools answered are two halves of one run.
            replay=replay,
            # The metrics are read above, before the model's first turn, and their
            # buckets go into the opening message - so they are read, and asking
            # for the same fixed span again would return what is already in front
            # of it. Not where that read went unanswered: nothing is in front of it,
            # and asking again is the one way it might be.
            having_read=([Reading(RetrievalChannel.METRICS, window_start=alert_time)]
                         if metrics_answered else []),
            fetch_metrics=self.fetch_metrics,
            fetch_logs=self.fetch_logs,
            fetch_change_events=self.fetch_change_events,
            fetch_dependencies=self.fetch_dependencies,
            fetch_what_a_deployment_changed=self.fetch_what_a_deployment_changed,
            fetch_rollout=self.fetch_rollout
        )
        spend = self.budget_for(self.settings)
        tools = investigator_tools(self.read_tier_tools(READ_TIER_HELD))
        # Every lead the model has been shown, in the order it was shown them -
        # which is the order they were written, and what their labels count by.
        shown = leads()
        weighed: dict[str, Weighing] = {}
        transcript: list[Exchange] = [
            Ask(text=self.open_with(
                alert,
                onset,
                metric_buckets,
                already_refuted,
                already_read,
                # Asked once, here, where the thresholds are: the message says
                # whether the window opened already elevated, and whether it did is
                # a measurement rather than a thing prose can work out.
                opened_already_elevated=the_window_opens_inside_the_incident(
                    established, metric_buckets, self.thresholds
                ),
                # Whether the minute above came out of the buckets or out of the
                # alert. The message says which, because the two ask the model for
                # different readings of the same flat rows: evidence it has already
                # seen, or evidence it does not have.
                how_the_minute_is_known=how_the_minute_is_known,
                # The last minute the window carries, where it carries none as late as
                # the alert. A measurement rather than prose for the reason the
                # elevation above is one: the model is told when the alert fired and
                # never what time it is now, so rows that stop early are invisible to
                # it and the gap is Argus's to state.
                rows_stop_at=where_the_rows_stop(metric_buckets, alert),
                # Whether a fault could be in the rows without departing from them.
                # Measured here for the reason the elevation is.
                could_hide_an_incident=could_hide_an_incident(
                    metric_buckets, self.thresholds
                ),
                placement=placement,
                leads=shown,
                metrics_answered=metrics_answered
            ))
        ]

        return converse_until(
            _Investigating(
                alert=alert,
                incident_id=incident_id,
                earlier_candidates=earlier_candidates,
                most_candidates=self.settings.investigation_max_candidates,
                dispatcher=dispatcher,
                narrator=narrator,
                readings_cover_the_incident=the_incident_was_read,
                placement=placement,
                onset=established,
                tools=tools,
                shown=shown,
                weighed=weighed,
                spend=spend,
                leads=leads,
                rejected=self.rejected
            ),
            converse=speak,
            transcript=transcript,
            # A person's lead has to be weighed in the turn that answers, so a
            # thread with many of them would reach the call bound by itself -
            # and an answer past the bounds is taken with none of its checks.
            # What people write is not the model's to be charged for.
            record=partial(spend.record, not_counting=(WEIGH_TOOL,)),
            still_wanted=still_wanted
        )


# Which answer a refusal here is counted as one of, and the checks that refuse one
# before it is read as an answer at all. Those that read it are `_ANSWER_CHECKS`.
_THE_ANSWER: Final = "findings"
_GIVEN_MORE_THAN_ONCE: Final = "given_more_than_once"
_UNREADABLE: Final = "unreadable"
_NO_EXPLANATION: Final = "no_explanation"


class _NoAnswer(NamedTuple):
    """A call to the answer tool that gave no answer to read: the check that found
    so, and what the model is told."""

    check: str
    told: ToolResult


class _Investigating:
    """The investigation's conversation as the turn loop drives it
    (`converse_until`): what each turn means, what the model is told next, and
    every way it ends - each a Findings, so each is returned. It never runs out
    of turns there: the bounds end it inside a turn, once what the turn asked
    for has been dispatched."""

    def __init__(self,
                 *,
                 alert: Alert,
                 incident_id: str,
                 earlier_candidates: int,
                 most_candidates: int,
                 dispatcher: Dispatcher,
                 narrator: Narrator,
                 readings_cover_the_incident: bool,
                 placement: RecordedPlacement | None,
                 onset: EstablishedOnset,
                 tools: list[ToolDefinition],
                 shown: list[ThreadMessage],
                 weighed: dict[str, Weighing],
                 spend: Budget,
                 leads: Leads,
                 rejected: CountsRejections) -> None:
        self._alert = alert
        self._incident_id = incident_id
        self._earlier_candidates = earlier_candidates
        self._most_candidates = most_candidates
        self._dispatcher = dispatcher
        self._narrator = narrator
        self._readings_cover_the_incident = readings_cover_the_incident
        self._placement = placement
        self._onset = onset
        self._tools = tools
        self._shown = shown
        self._weighed = weighed
        self._spend = spend
        self._leads = leads
        self._rejected = rejected

    def goes_on(self) -> bool:
        return True

    def stopped(self) -> Findings:
        logger.info("investigation stopped, incident no longer wanted")

        return _stopped(self._alert, self._incident_id, self._earlier_candidates,
                        self._dispatcher)

    def tools(self) -> list[ToolDefinition]:
        return _the_tools_for(self._tools, self._shown)

    def cut_short(self, cut_short: AnswerTruncated, /) -> Findings:
        # Charged before anything else, because running out of room means
        # the model generated to its cap and was stopped there: the turn
        # carried nothing back and was billed in full for it.
        #
        # Then ended, rather than asked again. A retry here would put the
        # same question to the same evidence - the transcript is
        # unchanged by a turn that carried nothing - through a seam that
        # has no more room to offer it, so it differs from the first
        # attempt only by resampling, and reliably spends another whole
        # cap of output to discover that. When the seam can carry a
        # larger bound, a retry becomes a thing with a mechanism behind
        # it and this is where it goes back.
        self._spend.record(cut_short.billed)
        logger.warning("answer truncated")

        return self._ended(
            [_nothing_determined(self._alert, self._incident_id, self._earlier_candidates,
                                 self._narrator, because=_CUT_SHORT)],
            self._weighed
        )

    def declined(self, declined: ModelRefused, /) -> Findings:
        logger.warning("model declined to answer", extra={"category": declined.category})

        return self._ended(
            [_nothing_determined(self._alert, self._incident_id, self._earlier_candidates,
                                 self._narrator, because=_DECLINED)],
            self._weighed
        )

    def unusable(self, unusable: ModelDidNotAnswer, /) -> Findings:
        # Charged as a turn cut short is, and ended rather than asked again:
        # where sending the request again could help, it was sent again before
        # this was raised. An error in the log, because the likeliest reason is
        # Argus's to put right - a schema the model cannot fit its answer in, or
        # an ending the adapter has to learn.
        self._spend.record(unusable.billed)
        logger.error("model answer could not be used", extra={"failure": str(unusable)})

        return self._ended(
            [_nothing_determined(self._alert, self._incident_id, self._earlier_candidates,
                                 self._narrator, because=_UNUSABLE)],
            self._weighed
        )

    def on_turn(self, turn: Turn, /) -> Ended[Findings] | list[Exchange]:
        """What one turn comes to: the findings, where it gave an answer that
        stands or the bounds were reached, and otherwise what the model is told
        next."""
        # Read before the answer, because it decides whether refusing one can
        # lead anywhere: past the last turn there is no turn to weigh a lead in,
        # and a refusal there throws away the answer and weighs nothing.
        reached = self._spend.bounds_reached()

        # Weighed before the answer is read, so a turn that weighs and answers
        # together is answered with its weighings counted.
        weighings, weighed_beside = self._weighed_in(turn)
        answered = self._answered_in(turn, weighed_beside, on_the_last_turn=bool(reached))

        if isinstance(answered, list):
            return self._ended_with(answered, weighed_beside)

        reads = [self._dispatcher.hold(call) for call in turn.tool_calls
                 if call.name not in (ANSWER_TOOL, WEIGH_TOOL)]

        if reached:
            return self._ended_by_the_budget(reached)

        # Every answer after the first is answered too, whatever the first comes
        # to: a call left without a result is a request the API refuses.
        also_answering = [_not_the_one_read(call) for call in the_calls(turn, ANSWER_TOOL)[1:]]
        results = ([*map(_kept_until_the_answer, weighings), *reads] if answered is None
                   else [answered, *also_answering, *weighings, *reads])

        return self._told_next(turn, results, reads)

    def _weighed_in(self, turn: Turn) -> tuple[list[ToolResult], set[object]]:
        """What each weighing in a turn is told, and the labels of the leads it
        weighed.

        Only this turn's: a weighing made a turn before the answer is one the
        answer can have moved on from, and the person who wrote the lead is told
        its reason beside that answer.
        """
        calls = the_calls(turn, WEIGH_TOOL)
        weighings = [_weigh(call, self._shown, self._weighed) for call in calls]

        return weighings, {call.arguments.get(LEAD_ARG)
                           for call, weighing in zip(calls, weighings, strict=True)
                           if not weighing.failed}

    def _answered_in(self,
                     turn: Turn,
                     weighed_beside: set[object],
                     *, on_the_last_turn: bool) -> list[Hypothesis] | ToolResult | None:
        """The candidates of the answer a turn gave, where it stands; what the
        model is told of it, where it does not; `None` where the turn gave none.

        Two answers do not say which is the answer, so a turn giving more than
        one is sent back while a turn remains. On the last turn nothing is sent
        back: the first is taken, as the postmortem's reader takes it for an
        attempt with no second after it, and held to no check - and one that
        could not be read ends the investigation, told to nobody.
        """
        answerings = the_calls(turn, ANSWER_TOOL)

        if not answerings:
            return None

        answering = answerings[0]

        if on_the_last_turn:
            taken = self._read(answering)

            return taken.told if isinstance(taken, _NoAnswer) else taken

        given = (_given_more_than_once(answerings) if len(answerings) > 1
                 else self._read(answering))

        if isinstance(given, _NoAnswer):
            return self._sent_back(given.check,
                                   _and_weighed_beside_the_next(given.told, self._shown))

        return self._held_to_the_checks(given, answering, weighed_beside)

    def _read(self, answering: ToolCall) -> list[Hypothesis] | _NoAnswer:
        """The candidates in an answer's call, or why there are none to read."""
        return _the_answer_in(answering, self._incident_id, self._earlier_candidates,
                              self._most_candidates)

    def _held_to_the_checks(self,
                            answered: list[Hypothesis],
                            answering: ToolCall,
                            weighed_beside: set[object]) -> list[Hypothesis] | ToolResult:
        """The candidates, where every check lets them through, or what the
        model is told by the first to refuse them - the only one it hears."""
        unweighed = [label for label, _lead in labelled(self._shown)
                     if label not in weighed_beside]

        for check in _ANSWER_CHECKS:
            refused = check.refuses(answered, answering, unweighed)

            if refused is not None:
                return self._sent_back(
                    check.name,
                    _and_weighed_beside_the_next(refused, self._shown)
                    if check.told_to_weigh_beside_the_next else refused
                )

        return answered

    def _sent_back(self, check: str, told: ToolResult) -> ToolResult:
        """What the model is told of an answer `check` refused, logged and
        counted against the check."""
        logger.warning("investigation answer rejected", extra={"check": check})
        self._rejected(_THE_ANSWER, [check])

        return told

    def _ended_with(self,
                    answered: list[Hypothesis],
                    weighed_beside: set[object]) -> Ended[Findings]:
        """The end an answer that stands comes to, each candidate said as formed.

        With only the weighings made beside it. Past the last turn an answer is
        taken without one, and the lead goes back unweighed rather than with a
        reason never weighed against that answer.
        """
        for candidate in answered:
            say_formed(self._narrator, candidate)

        return Ended(self._ended(
            answered,
            {label: weighing for label, weighing in self._weighed.items()
             if label in weighed_beside}
        ))

    def _ended_by_the_budget(self, reached: list[Bound]) -> Ended[Findings]:
        """The end of a turn past the bounds that gave no answer to take.

        What it read is settled as read, as every read past the bounds always
        was: the account and the next round are told it was.
        """
        self._dispatcher.settle(())
        logger.warning("investigation ran out of budget",
                       extra={"bounds": [bound.value for bound in reached]})

        return Ended(self._ended(
            [_ran_out(self._alert, self._incident_id, self._earlier_candidates,
                      reached, self._narrator)],
            self._weighed
        ))

    def _told_next(self,
                   turn: Turn,
                   results: list[ToolResult],
                   reads: list[ToolResult]) -> list[Exchange]:
        """What the model is told after a turn that ended nothing: its results,
        the leads people wrote since, and the notice of its last turn."""
        # Asked before every turn, as `still_wanted` is: a person writes while
        # the model reads, and what they wrote rides on the next result rather
        # than waiting for an investigation there may never be.
        written_since = not_yet_shown(self._leads(), self._shown)
        first_new = len(self._shown) + 1
        self._shown = [*self._shown, *written_since]

        # Only the reads are weighed: the answers sent back and the weighings
        # are the loop's own words, the leads people wrote since are theirs,
        # and the notice is Argus's - each sent whatever its size, so their
        # room is taken first.
        sent = within_room(
            results,
            self._spend.room_after(turn),
            weighed={read.call_id for read in reads},
            postscript=_leads_written_since(written_since, first_new),
            notice=_the_notice(one_turn_left=self._spend.is_on_its_last_call(),
                               leads_shown=bool(self._shown))
        )
        self._dispatcher.settle(sent.withheld)

        return told_next(sent, nothing_asked=_A_TURN_THAT_ANSWERED_NOTHING)

    def out_of_time(self, out_of_time: OutOfTime, /) -> Findings:
        # Ended as running out of time ends it between turns, the time named
        # whether or not the budget has reached it yet: the call was cut at the
        # deadline, or a retry could not be waited for inside it. Nothing to
        # settle - the last turn settled its reads as it was answered.
        reached = self._spend.bounds_reached()
        with_time = [bound for bound in Bound if bound in reached or bound is Bound.TIME]
        logger.warning("investigation ran out of time while the model was asked",
                       extra={"bounds": [bound.value for bound in with_time]})

        return self._ended(
            [_ran_out(self._alert, self._incident_id, self._earlier_candidates,
                      with_time, self._narrator)],
            self._weighed
        )

    def _ended(self, candidates: list[Hypothesis], weighed: dict[str, Weighing]) -> Findings:
        """The findings every ending but a stop hands back, a cause named or not.

        One place, so every ending carries the same fields: what was read,
        the placement and the onset are the same whichever way the
        conversation ended, and so is what each deployment the model looked
        into changed - settled as read before any ending is reached. Only the
        weighings differ, so they are the caller's to pick.
        """
        self._narrator.say(ChannelsUnread, incident_id=self._narrator.incident_id,
                           channels=self._dispatcher.channels_unread)

        return Findings(
            candidates=candidates,
            already_read=self._dispatcher.readings,
            readings_cover_the_incident=self._readings_cover_the_incident,
            placement=self._placement,
            leads_weighed=_the_leads_weighed(self._shown, weighed),
            onset=self._onset,
            deployment_changes=self._dispatcher.deployment_changes
        )

    def time_left(self) -> float | None:
        return self._spend.seconds_left()

    def ran_out(self) -> NoReturn:
        raise AssertionError("an investigation always goes on; its bounds end it in a turn")


def _the_placement_recorded(service: str,
                            onset: str,
                            fetch_placements: PlacementFetcher,
                            narrator: Narrator,
                            replay: Replay,
                            *,
                            against_the_alarm: bool = False) -> RecordedPlacement | None:
    """Where the service's pods are running, recorded against the onset - or
    against the alarm's minute where nothing dated the incident - or `None`
    where the platform would not say.

    Said either way, and written down where it answered. Published because it is
    the basis of an action and the one reading nothing else in the record holds;
    filed on the replay because it is a read the dispatcher never sees, as the
    metrics read is.

    `None` and never an empty placement where the read failed. An empty one says
    the service runs on no pod, and a strategy deciding from it finds no replica
    that moved - an outage read as an all-clear. And the investigation goes on
    without it: the placement is evidence for one mode, and a walk that stopped
    for want of it would lose every other.
    """
    try:
        pods = fetch_placements(service)
    except Exception as unanswered:
        logger.warning("placement could not be read", exc_info=True)
        narrator.say(
            RetrievalUnanswered,
            incident_id=narrator.incident_id,
            what_was_asked="where the service's replicas run",
            because=said_in_its_words(unanswered)
        )

        return None

    placement = RecordedPlacement(onset=parse_iso(onset), pods=tuple(pods),
                                  against_the_alarm=against_the_alarm)
    narrator.say(PlacementRecorded, incident_id=narrator.incident_id, placement=placement)
    replay.record(
        call_type=CallType.MCP,
        target=_PLACEMENTS_TOOL,
        request={"arguments": {"service": service}},
        response={"pods": [pod.model_dump(mode="json") for pod in pods]}
    )

    return placement


def _the_answer_in(answering: ToolCall,
                   incident_id: str,
                   earlier_candidates: int,
                   most_candidates: int) -> list[Hypothesis] | _NoAnswer:
    """The investigation's answer, from the call the model made to give it.

    Two outcomes, because the answer tool can be called well or called badly;
    a turn that did not call it is the model still working, and never reaches
    here. A list means it has finished. A `_NoAnswer` means it called the
    answer tool with something that is not an answer - which is the model's to
    correct, like any other bad call, rather than the end of an investigation
    that may have read plenty. Only what the validator refuses is sent back:
    the tool goes out strict, so an answer of another shape never arrives, and
    one that did would be a fault in Argus to surface, not the model's to
    correct.

    An answer of no explanations is one of those: the tool asks for a list
    that is never empty, and nothing after it can read an empty one - the walk
    tries the first candidate. Finding no cause has a form of its own, one
    explanation carrying no cause, and the refusal says so. On the last turn it
    ends the investigation as one that ran out, as any unreadable answer does.

    An answer naming more than `most_candidates` keeps the first that many, as
    it stands rather than sent back: the answer is sound, only longer than the
    walk can use.
    """
    try:
        hypotheses = _hypotheses_in(answering, incident_id, earlier_candidates,
                                    most_candidates)
    except _UnreadableAnswer as malformed:
        logger.warning("answer could not be read", exc_info=True)

        return _NoAnswer(_UNREADABLE, ToolResult(
            call_id=answering.id,
            content=(
                f"that answer could not be read: {'; '.join(malformed.problems)}. "
                f"Call {ANSWER_TOOL} again "
                f"with one entry per explanation, each carrying a summary, a failure_mode "
                f"and confidence that are both null or both set, its supporting "
                f"evidence, a subject, and a from_state and to_state that are both "
                f"null or both set."
            ),
            failed=True
        ))

    if not hypotheses:
        return _NoAnswer(_NO_EXPLANATION, ToolResult(
            call_id=answering.id,
            content=(
                f"that answer named no explanation. Call {ANSWER_TOOL} again with at "
                f"least one; where the evidence identifies no cause, say so in one "
                f"explanation carrying no cause and no confidence."
            ),
            failed=True
        ))

    return hypotheses


def _hypotheses_in(answering: ToolCall,
                   incident_id: str,
                   earlier_candidates: int,
                   most_candidates: int) -> list[Hypothesis]:
    """The model's ranked explanations, joined to the incident they explain.

    The order is the model's own, because it was asked for one: the first is
    what a mitigation tries first. `rank` is written down rather than left as
    list position, since rows come back from a table in no order at all. Each
    is numbered on from `earlier_candidates`, in that order.

    Only the first `most_candidates` are read. The walk tries no more and sizes
    its step budget from that number, so one past it is a candidate nothing
    could reach - and cut before reading, so one that could not be read is no
    reason to send back an answer whose kept explanations are sound.

    `incident_id` is supplied here rather than asked of the model. It is not
    something the model knows, and a schema offering the field would be
    inviting it to invent one.

    The two prose fields are put on one line as they are accepted, because both
    are one sentence by definition and the model wraps whichever it happens to
    be writing when its line runs out. Here rather than in a view: this claim
    reaches a page, a postmortem and whoever is paged, and a repair living in
    one of those is missing from the other two.

    Raises `_UnreadableAnswer` with every kept explanation's problems, not the
    first one's: the model corrects them all in one turn, where told one at a
    time it would spend a turn on each.
    """
    read = [
        _an_explanation_read(explanation, incident_id, rank, earlier_candidates + rank)
        for rank, explanation in enumerate(
            answering.arguments[HYPOTHESES_ARG][:most_candidates], start=1
        )
    ]

    unread = [each for each in read if isinstance(each, _Unread)]
    if unread:
        raise _UnreadableAnswer(
            [problem for each in unread for problem in each.problems]
        ) from unread[0].failure

    return [each for each in read if isinstance(each, Hypothesis)]


class _UnreadableAnswer(ValueError):
    """An answer some kept explanation of which could not be read, with what
    is wrong in each - said in the validator's own words and placed in the
    explanation it is in, so the model is told what to correct rather than
    shown a library's report of the dictionary it sent.
    """

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class _Unread(NamedTuple):
    """One explanation that could not be read: what is wrong with it, and the
    first failure that said so, which the log keeps."""

    problems: list[str]
    failure: ValidationError


def _an_explanation_read(explanation: dict[str, Any],
                         incident_id: str,
                         rank: int,
                         number: int) -> Hypothesis | _Unread:
    """One explanation as the candidate it names, or what is wrong with it.

    Its evidence is read first, each cited fact on its own, so every fact that
    could not be read is named. The explanation is then checked with the facts
    that could be, whether or not all were: nothing that checks an explanation
    reads its evidence, so a fact that could not be read hides nothing wrong
    with the rest, and both are said in the one refusal.
    """
    facts: list[Evidence] = []
    problems: list[str] = []
    failures: list[ValidationError] = []

    for place, cited in enumerate(explanation.get(_SUPPORTING_EVIDENCE) or []):
        try:
            facts.append(_a_cited_fact(cited))
        except ValidationError as failure:
            problems.extend(_the_problems(rank, failure, (_SUPPORTING_EVIDENCE, place)))
            failures.append(failure)

    try:
        hypothesis = Hypothesis(
            incident_id=incident_id,
            summary=on_one_line(explanation["summary"]),
            failure_mode=explanation["failure_mode"],
            confidence=explanation["confidence"],
            supporting_evidence=facts,
            subject=explanation.get("subject"),
            from_state=explanation.get("from_state"),
            to_state=explanation.get("to_state"),
            faulting_service=explanation.get("faulting_service"),
            rank=rank,
            number=number
        )
    except ValidationError as failure:
        problems.extend(_the_problems(rank, failure))
        failures.append(failure)
    else:
        if not failures:
            return hypothesis

    return _Unread(problems, failures[0])


def _the_problems(rank: int,
                  failure: ValidationError,
                  within: tuple[str | int, ...] = ()) -> list[str]:
    """What `failure` found wrong with explanation `rank`, one problem for each
    error, in the order the validator found them.

    A validator's own `ValueError` is said in its own sentence; anything else
    in pydantic's short message, after the place it is at - `within` the
    explanation, then the field. Never its model's name, the input it echoes or
    a link to its documentation: none is anything the model can correct.
    """
    problems = []

    for error in failure.errors(include_url=False, include_input=False):
        place = ".".join(str(part) for part in (*within, *error["loc"]))
        words = (str(error.get("ctx", {})[_PYDANTIC_RAISED_ERROR])
                 if error["type"] == _PYDANTIC_VALUE_ERROR else error["msg"])

        problems.append(f"explanation {rank}: {place}: {words}" if place
                        else f"explanation {rank}: {words}")

    return problems


def _a_cited_fact(cited: dict[str, Any]) -> Evidence:
    """One piece of evidence, with its claim said as the sentence it is.

    The instant is kept as it arrived where it is one: a value the model copied
    out of a line it retrieved. Where it is not - a window, a time of day with
    no date, a date with no time - the claim rests on no one minute, and says
    so. Refused, it lost the whole answer for one field; read as midnight, a
    date alone would point a reader at a minute nobody cited.
    """
    at = cited.get("at")
    validated = Evidence.model_validate(
        cited | {"at": at if isinstance(at, str) and _ONE_INSTANT.fullmatch(at) else None}
    )

    return validated.model_copy(update={"claim": on_one_line(validated.claim)})


def _the_notice(*, one_turn_left: bool, leads_shown: bool) -> str:
    """What Argus tells the model after its results, before its next turn
    (`told_next`): that it is its last, where it is - or nothing.

    Argus's own word, so it follows the results as a notice of its own rather
    than riding inside one: a tool result is where text from outside Argus
    arrives. Where a lead has been shown it also asks for it weighed in that
    turn, and only there: a sentence about leads nobody wrote is a request
    that changed for nothing.
    """
    if not one_turn_left:
        return ""

    return ONE_TURN_LEFT + (WEIGH_IN_THE_LAST_TURN if leads_shown else "")


def _the_tools_for(tools: list[ToolDefinition],
                   shown: Sequence[ThreadMessage]) -> list[ToolDefinition]:
    """What the model is offered this turn: a way to weigh a lead once it has
    been shown one, and never before - a tool for weighing nothing is a request
    that changed for an incident nobody wrote about.

    The price is one cache write, and only where the first lead arrives in the
    middle of an investigation. Tools come first in what the provider caches,
    so the turn that adds this one writes the whole conversation afresh. Leads
    written before the walk are shown from the opening message, and the tool
    is offered from the first turn with them; an incident with no lead never
    pays at all. Offered from the first turn everywhere, it would ask every
    incident nobody wrote about to weigh what nobody said."""
    return [*tools, weigh_lead_tool()] if shown else tools


def _leads_written_since(written: Sequence[ThreadMessage], first_number: int) -> str:
    """What is said of leads written mid-investigation, numbered on from those
    already shown - or nothing, where nobody wrote."""
    if not written:
        return ""

    return "\n\n" + "\n".join([
        "## Written in the incident's thread since you started",
        HOW_A_LEAD_IS_TAKEN,
        *(a_lead_as_a_line(label, lead)
          for label, lead in labelled(written, first=first_number))
    ])


def _weigh(call: ToolCall,
           shown: Sequence[ThreadMessage],
           weighed: dict[str, Weighing]) -> ToolResult:
    """Keeps the weighing a call carries, and says it was kept - or why it
    could not be, which is the model's to correct like any other bad call.
    A later weighing of the same lead replaces an earlier one."""
    labels = [label for label, _lead in labelled(shown)]
    lead = call.arguments.get(LEAD_ARG)

    if lead not in labels:
        return ToolResult(
            call_id=call.id,
            content=f"there is no lead called {lead!r}. The leads are {', '.join(labels)}.",
            failed=True
        )

    try:
        weighing = Weighing(standing=Standing(str(call.arguments.get(STANDING_ARG))),
                            reason=on_one_line(str(call.arguments.get(REASON_ARG, ""))))
    except ValueError as unreadable:
        return ToolResult(
            call_id=call.id,
            content=(f"that weighing could not be read: {unreadable}. The standing is one "
                     f"of {', '.join(standing.value for standing in Standing)}."),
            failed=True
        )

    weighed[lead] = weighing

    return ToolResult(call_id=call.id, content=f"{lead} weighed as {weighing.standing.value}.")


def _the_leads_weighed(shown: Sequence[ThreadMessage],
                       weighed: dict[str, Weighing]) -> list[ThreadMessage]:
    """Each lead the model weighed, carrying what it made of it - from every
    ending, because a weighing is a reading of the evidence and outlives the
    question of whether a cause was named."""
    return [lead.model_copy(update={"weighing": weighed[label]})
            for label, lead in labelled(shown) if label in weighed]


def _an_answer_past(_answered: list[Hypothesis],
                    answering: ToolCall,
                    unweighed: Sequence[str]) -> ToolResult | None:
    """The answer refused, because a lead the model was shown is not weighed
    beside it: a lead is weighed, never obeyed and never ignored, and weighed
    against the answer it is reported with - or `None` where every lead shown
    is weighed beside it."""
    if not unweighed:
        return None

    return ToolResult(
        call_id=answering.id,
        content=(f"that answer was not taken: {', '.join(unweighed)} not weighed in this "
                 f"turn. Call {WEIGH_TOOL} for each in the same turn as {ANSWER_TOOL}."),
        failed=True
    )


def _given_more_than_once(answerings: Sequence[ToolCall]) -> _NoAnswer:
    """The answer refused, addressed to the first of the calls that gave one,
    because two answers in one turn do not say which is the answer. In the
    turn that showed it in the postmortem the real one came first; a model
    revising its answer puts the real one second, so keeping either is a guess.
    """
    return _NoAnswer(_GIVEN_MORE_THAN_ONCE, ToolResult(
        call_id=answerings[0].id,
        content=(f"that answer was not taken: your turn called {ANSWER_TOOL} "
                 f"{len(answerings)} times, and they do not say which is the answer. "
                 f"Call {ANSWER_TOOL} once, with the whole answer."),
        failed=True
    ))


def _not_the_one_read(answering: ToolCall) -> ToolResult:
    """What an answer after the first in a turn is told: that only the first
    call's result says what became of the answer."""
    return ToolResult(
        call_id=answering.id,
        content=(f"not read: this turn called {ANSWER_TOOL} more than once, and only "
                 f"the result of the first call says what became of the answer."),
        failed=True
    )


def _kept_until_the_answer(weighing: ToolResult) -> ToolResult:
    """A weighing made in a turn that gave no answer, said to be one the
    answer is not taken with - so the turn the model answers in is the turn it
    weighs in, rather than one more turn spent learning it from a refusal."""
    if weighing.failed:
        return weighing

    return weighing.model_copy(update={"content": weighing.content
                                       + _WEIGH_AGAIN_BESIDE_THE_ANSWER})


def _and_weighed_beside_the_next(refused: ToolResult,
                                 shown: Sequence[ThreadMessage]) -> ToolResult:
    """An answer sent back for something other than a lead, told that the next
    one is taken only with its leads weighed beside it - whether or not this
    turn weighed them, since any it did went back with the answer. Unchanged
    where no lead has been shown: the refusal it always was."""
    if not shown:
        return refused

    labels = ", ".join(label for label, _lead in labelled(shown))

    return refused.model_copy(update={"content": f"{refused.content} Send it again in the "
                                                 f"turn you weigh {labels} in."})


def _an_answer_naming_loosely(answered: list[Hypothesis],
                              answering: ToolCall,
                              _unweighed: Sequence[str]) -> ToolResult | None:
    """The answer refused, because a candidate's subject is more than one name -
    or `None` where every subject is one name or none.

    Something acts on the subject, and a description is nothing it can act on:
    "metrics port name" named no key a deploy could be matched to. Every subject
    a recorded walk got wrong had whitespace in it and none it got right did - a
    key, a flag, a revision, a service or a path is one name. Not "found
    verbatim in the evidence", which refuses the right name for a nested key: a
    YAML diff never spells `cache.port`.

    Refused while a turn remains, and taken as it stands on the last one, as an
    unweighed lead is: never quietly dropped, since a candidate shown with no
    subject reads as one that blamed nothing.
    """
    loose = [(hypothesis.rank, hypothesis.subject) for hypothesis in answered
             if hypothesis.subject is not None and len(hypothesis.subject.split()) != 1]
    if not loose:
        return None

    named = "; ".join(f"explanation {rank} names [{subject}]" for rank, subject in loose)

    return ToolResult(
        call_id=answering.id,
        content=(f"that answer was not taken: {named}. A subject is the one key, flag, "
                 f"revision, service or path the explanation blames, as a single name - "
                 f"or null. Call {ANSWER_TOOL} again."),
        failed=True
    )


def _an_answer_naming_no_dependency(answered: list[Hypothesis],
                                    answering: ToolCall,
                                    _unweighed: Sequence[str]) -> ToolResult | None:
    """The answer refused, because a candidate blames an upstream dependency
    and names none - or `None` where every such candidate names one.

    The dependency is what the incident is handed on about: an escalation, the
    owner it goes to. Blamed and not named, there is nobody to hand it to. The
    service register is where its name is to be found, so that is what the
    model is pointed at.

    Refused while a turn remains, and taken as it stands on the last one, as a
    loosely worded subject is.
    """
    unnamed = [hypothesis.rank for hypothesis in answered
               if hypothesis.failure_mode == FailureMode.UPSTREAM_DEPENDENCY_FAILURE
               and hypothesis.subject is None]
    if not unnamed:
        return None

    # A clause for each, as the loose check names each: one verb for two reads
    # as one candidate, and the model may name a dependency for only one.
    named = "; ".join(f"explanation {rank} blames an upstream dependency and names none"
                      for rank in unnamed)

    return ToolResult(
        call_id=answering.id,
        content=(f"that answer was not taken: {named}. The subject of an upstream failure "
                 f"is the dependency that failed - its name or its host as the service "
                 f"register lists it. Call {ANSWER_TOOL} again."),
        failed=True
    )


class _AnswerCheck(NamedTuple):
    """One reason an answer is sent back: the name its refusals are counted
    under, what refuses it, given the answer,
    the call it came in and the leads shown that it was not weighed beside -
    and whether the refusal also tells the model its next answer is taken only
    with its leads weighed beside it."""

    name: str
    refuses: Callable[[list[Hypothesis], ToolCall, Sequence[str]], ToolResult | None]
    told_to_weigh_beside_the_next: bool


# Every reason an answer is sent back, in the order they are asked: the first
# to refuse it is the refusal the model hears. An answer past an unweighed lead
# is sent back saying so and nothing more, since what it asks for is that very
# weighing; the others say the next answer needs its leads weighed beside it.
_ANSWER_CHECKS: Final = (
    _AnswerCheck("lead_unweighed", _an_answer_past, told_to_weigh_beside_the_next=False),
    _AnswerCheck("subject_named_loosely", _an_answer_naming_loosely,
                 told_to_weigh_beside_the_next=True),
    _AnswerCheck("dependency_unnamed", _an_answer_naming_no_dependency,
                 told_to_weigh_beside_the_next=True)
)


def _ran_out(alert: Alert,
             incident_id: str,
             earlier_candidates: int,
             reached: list[Bound],
             narrator: Narrator) -> Hypothesis:
    """The candidate, said as formed, when the budget bound before the model
    answered.

    Every bound that ran out is named, not the first noticed: two bounds
    binding together is a different account of an investigation than one, and
    which one a human hears about should not depend on the order the checks
    happen to be written in.

    Only ever reached with a bound in hand. A turn the model never finished
    has its own ending below, because it is not a question of affordability
    and a sentence built from the bounds reached would have an empty space
    where the reason belongs.
    """
    spent = ", ".join(bound.value for bound in reached)

    return _nothing_determined(
        alert, incident_id, earlier_candidates, narrator,
        because=f"the investigation ran out of {spent} before it identified one"
    )


def _stopped(alert: Alert,
             incident_id: str,
             earlier_candidates: int,
             dispatcher: Dispatcher) -> Findings:
    """The outcome when the incident stopped being wanted mid-investigation.

    Says nothing to the timeline - no hypothesis formed, no channels left
    unread. Whoever stopped the incident has recorded that themselves, and a
    line about a conclusion here would be an account of work nobody asked to
    have finished. What was read still comes back, as from every ending.
    """
    return Findings(
        candidates=[undetermined_hypothesis(
            alert,
            incident_id,
            earlier_candidates,
            "the investigation was stopped because the incident is no longer wanted"
        )],
        already_read=dispatcher.readings,
        stopped=True
    )


# Why an investigation ended with no cause found, as a person reads it. The
# budget's is not here: it names the bounds that ran out, so `_ran_out` builds it.

# The model's turn ran out of room before it finished. Its own ending rather
# than a flag on the out-of-budget one, because it is a different account of the
# same silence: nothing here was too expensive. Told that an investigation ran
# out of budget, a human buys it more and gets the identical turn cut off at the
# identical place.
#
# Final in the same way a refusal is, and for a related reason. The transcript
# is unchanged by a turn that carried nothing, so a second attempt puts the same
# question to the same evidence; and the seam a loop holds carries no larger
# bound to put it with. What separates the two is that a refusal would still be
# a refusal with more room, and this would not - so this is the one that comes
# back when the seam can say how much room to use.
_CUT_SHORT: Final = (
    "the model's turn was cut short before it finished, and asking again "
    "would put the same question with no more room to answer it"
)

# The model declined to answer. Final however much budget is left, which is what
# separates it from a turn that was cut short: the same question over the same
# evidence is declined again, so a retry spends a turn to be told no twice.
_DECLINED: Final = (
    "the model declined to answer, and asking again would put the same "
    "evidence to it"
)

# The model's answer came back in a form nothing can be read from. Its own
# ending, because it says nothing about the evidence or the budget, and a reader
# told of either would look in the wrong place. Without the provider's word for
# it, which is in the log: what a person needs is that no cause was looked at
# and set aside here.
_UNUSABLE: Final = (
    "the model's answer came back in a form that could not be used, so "
    "nothing was concluded from the evidence"
)


def _nothing_determined(alert: Alert,
                        incident_id: str,
                        earlier_candidates: int,
                        narrator: Narrator,
                        *,
                        because: str) -> Hypothesis:
    """The candidate, said as formed, where an investigation ended with no cause
    found."""
    undetermined = undetermined_hypothesis(alert, incident_id, earlier_candidates, because)
    say_formed(narrator, undetermined)

    return undetermined


def _read_until_the_alarms_minute(alert: Alert,
                                  alert_time: str | None,
                                  metric_buckets: list[MetricBucket],
                                  fetch_metrics: MetricsFetcher,
                                  settings: InvestigationSettings,
                                  sleep: Callable[[float], None]) -> list[MetricBucket]:
    """The metrics, read again until they reach the minute the alarm fired in.

    Every `metrics_recheck_interval_seconds`, for at most
    `metrics_recheck_max_wait_seconds`. Gives back the last window read, which
    is still short of the minute where the wait ran out - and a read that fails,
    or comes back empty, ends the wait with the window read before it, since a
    window that says nothing is no nearer the minute than the one in hand.
    """
    rechecks = int(
        settings.metrics_recheck_max_wait_seconds // settings.metrics_recheck_interval_seconds
    )

    for _ in range(rechecks):
        if where_the_rows_stop(metric_buckets, alert) is None:
            break

        sleep(settings.metrics_recheck_interval_seconds)

        try:
            read_again = fetch_metrics(service=alert.service, alert_time=alert_time,
                                       rule=alert.rule)
        except Exception:
            logger.warning("metrics could not be read again", exc_info=True)
            break

        if not read_again:
            break

        metric_buckets = read_again

    return metric_buckets


def _the_metrics_read(alert: Alert,
                      alert_time: str | None,
                      fetch_metrics: MetricsFetcher,
                      settings: InvestigationSettings,
                      thresholds: AnomalyThresholds,
                      established_onset: EstablishedOnset | None,
                      narrator: Narrator,
                      replay: Replay,
                      sleep: Callable[[float], None]) -> tuple[list[MetricBucket], bool]:
    """The service's metrics, read before the model is asked anything, and
    whether the read answered - said, and recorded, as every read the
    investigation makes is."""
    # Read by the loop rather than offered as the first tool call, so that the
    # onset is a measurement instead of a decision. Anchored on the alert
    # rather than bounded, which is what the event says: the span is the
    # metrics tool's own (spec §16), not this loop's to name. Read for the rule
    # that paged, so the onset is measured on the series it fired on as well as
    # on the five.
    narrator.say(
        RetrievalRequested,
        incident_id=narrator.incident_id,
        channel=RetrievalChannel.METRICS,
        window_start=alert_time
    )

    try:
        metric_buckets = fetch_metrics(service=alert.service, alert_time=alert_time,
                                       rule=alert.rule)
        metrics_answered = True
    except Exception as unanswered:
        # The one read no channel guard can absorb, because it happens before
        # there is a model to tell. It goes on the way a window with no minutes
        # in it goes on - from whatever minute there is: an onset an earlier
        # round established, one the alert states, or the minute the alarm fired
        # in. A service nobody can see in its metrics is the one whose deploys
        # and logs matter most. Only where none of them exists does it end - in
        # `the_onset_or_an_ending`, as a read nobody could take.
        #
        # Said first, though. Letting it out of here ended the walk with nothing
        # anywhere saying which read failed, and the incident's only account of
        # its own first act was the run's failure row.
        logger.warning("metrics could not be read", exc_info=True)
        narrator.say(
            RetrievalUnanswered,
            incident_id=narrator.incident_id,
            what_was_asked="the service's metrics",
            because=said_in_its_words(unanswered)
        )

        metric_buckets = []
        metrics_answered = False

    if metrics_answered and a_flat_window_short_of_the_alarms_minute(
        alert, metric_buckets, thresholds, established_onset
    ):
        # A source that reports a minute only once it is over has nothing yet for
        # the minute the alert fired in, and that minute can hold the whole of
        # what fired. Read again until it is there, or until the wait allowed
        # runs out: only a window reaching it can call the alarm false.
        metric_buckets = _read_until_the_alarms_minute(
            alert, alert_time, metric_buckets, fetch_metrics, settings, sleep
        )

    # Only for a read that answered: one that did not is already said above, and
    # a window of nothing said beside it would read as an answer.
    if metrics_answered:
        narrator.say(
            MetricsRetrieved,
            incident_id=narrator.incident_id,
            window_start=metric_buckets[0].bucket_id if metric_buckets else None,
            window_end=metric_buckets[-1].bucket_id if metric_buckets else None,
            buckets=metric_buckets,
            # Measured here and said here, because the alert's firing time is not
            # in the event and the story is told from the event alone.
            stopped_before_the_alert=where_the_rows_stop(metric_buckets, alert) is not None
        )
        # One of the two retrievals the dispatcher never sees - the placement is
        # the other - and so one it cannot write down. Recorded here and now
        # rather than at the end of the investigation: where the window disproves
        # the alarm, or nothing dates the incident and the alert gives no start,
        # `the_onset_or_an_ending` ends it and `Investigator.investigate` returns
        # that ending without a model ever being asked - and that is exactly the
        # run someone later asks what it actually had in front of it.
        #
        # Filed under the model's own name for this channel, because it is the
        # same channel read by a different caller - a reader counting what an
        # investigation retrieved should not have to know which of the two asked.
        replay.record(
            call_type=CallType.MCP,
            target=METRICS_TOOL,
            # No window of its own: the span belongs to the metrics source, and
            # what identifies this read is the alert it was anchored on (spec §16).
            request={"arguments": {}, "window_start": alert_time, "window_end": None},
            # The buckets as they came back, rather than as the opening message
            # renders them. Nothing rendered them at this point, and the numbers
            # are what a later reader wants - the prose around them is
            # reconstructible and the measurements are not.
            response={"buckets": [bucket.model_dump(mode="json")
                                  for bucket in metric_buckets]}
        )

    return metric_buckets, metrics_answered
