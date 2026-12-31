"""The investigation: what the model decides, what the loop decides for it,
what it says as it goes, and what it writes down.

One module, and the three things worth asking of it separately. The sections
below are the files this was merged from, each keeping the account of its own
subject.

What the model is told before its first turn is asked of `opening.py` in
`test_opening.py`, and which minute it works from of `onset.py` in
`test_onset.py`. What stays here of either is the loop's part: that it hands the
message what the judgement found, and acts on the judgement's endings.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, NoReturn
from unittest.mock import Mock, call, create_autospec

import pytest
from agent_runtime import (
    RETRIEVED_TEXT_IS_DATA,
    Ask,
    Budget,
    Conversations,
    CountsRejections,
    ModelDidNotAnswer,
    ModelPolicy,
    Notice,
    OutOfTime,
    Reasoning,
    ToolDefinition,
    ToolResults,
    Turn,
)
from anomaly import THE_JUDGED_SIGNALS
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    calling,
    one_record_was_logged,
    raising,
    returning,
    the_answer_was,
)
from conversation_contract import Standing, ThreadMessage, Weighing
from core import new_id, parse_iso, the_minute, to_iso
from core.models import AlarmClaim, Alert
from core.still_wanted import StillWanted
from evidence_contract import (
    DatedEntry,
    DeploymentChanges,
    FileRead,
    FileStatus,
    MetricBucket,
    RecordedPlacement,
    RuleReading,
    Side,
)
from incident_events import (
    ChannelsUnread,
    HypothesisFormed,
    IncidentEvent,
    LogsRetrieved,
    MetricsRetrieved,
    OnsetDetected,
    PlacementRecorded,
    ResultWithheld,
    RetrievalRequested,
    RetrievalUnanswered,
)
from investigation_agent import Findings
from investigation_agent.budget import a_budget_for
from investigation_agent.investigation import BRIEF
from investigation_agent.opening import OpeningMessage
from investigation_agent.tools import DEPENDENCIES_TOOL, DEPLOYMENT_DIFF_TOOL
from investigation_agent.tools.deployments import REVISION_ARG
from investigation_agent.tools.offer import READ_TIER_HELD
from investigation_contract import (
    EstablishedOnset,
    Evidence,
    FailureMode,
    HowTheMinuteIsKnown,
    MinutesSinceTheOnset,
    Reading,
    RetrievalChannel,
)
from mitigation_contract import REVERT_FEATURE_FLAG, ActionIdentity, Attempt

from investigation_agent_test.framework.assertions.conclusions import (
    nothing_was_published_as_the_start,
    the_alarm_was_disproven_over,
    the_anchor_published_was,
    the_candidates_are_numbered,
    the_candidates_published_are_numbered,
    the_only_candidate_says,
    the_onset_published_was,
)
from investigation_agent_test.framework.builders.budget import (
    a_budget,
    a_clock_that_runs_out_after_one_look,
)
from investigation_agent_test.framework.builders.configuration import (
    A_LOG_CEILING_IN_MINUTES,
    SOME_RECHECK_INTERVAL_IN_SECONDS,
    SOME_RECHECK_MAX_WAIT_IN_SECONDS,
    some_investigation_settings,
)
from investigation_agent_test.framework.builders.incident import (
    A_SERVICE,
    A_STATED_ONSET,
    A_STATED_ONSET_OF_AN_ABSENCE,
    AN_ALERT_TIME,
    CALM_ERROR_RATE,
    CALM_MINUTES,
    MINUTES_BEFORE_THE_ALERT,
    a_steady_window,
    a_steady_window_that_stops_before_the_alert,
    a_window_of,
    a_window_that_starts_calm,
    a_window_that_starts_mid_incident,
    a_window_that_stops_reporting,
    an_alert,
    the_onset_of,
)
from investigation_agent_test.framework.builders.investigation import (
    Investigation,
    TimePassing,
    an_investigation,
    asked_with,
)
from investigation_agent_test.framework.builders.leads import a_lead
from investigation_agent_test.framework.builders.model import (
    A_REASON,
    ANSWER_TOOL,
    CHANGES_TOOL,
    LEAD_ARG,
    LOGS_TOOL,
    REASON_ARG,
    STANDING_ARG,
    WEIGH_TOOL,
    WINDOW_END_ARG,
    WINDOW_START_ARG,
    a_model_that_is_always_cut_short,
    a_model_that_never_stops_reading,
    a_model_that_says,
    a_turn_answering,
    a_turn_calling,
    a_turn_saying,
    a_turn_that_cannot_be_used,
    a_turn_that_was_cut_short,
    a_turn_the_model_declined,
    a_turn_weighing,
    an_explanation,
    some_windows,
)
from investigation_agent_test.framework.builders.placement import (
    A_POD_MOVED_AT_THE_ONSET,
    a_pair_of_pods_either_side_of,
)
from investigation_agent_test.framework.failures import ChannelFailed

# ---- from test_loop.py ----

# The loop: what the model decides, and what the loop decides for it.
#
# Two things are deliberately not the model's. The onset is measured before its
# first turn, because a sampled anchor makes two investigations of one incident
# incomparable. The budget is arithmetic the loop does between turns, because a
# bound the model could talk past is not a bound.
#
# Everything else is the model's - which channel, which window, in what order,
# and when it has seen enough. So these tests script the model and assert what
# the loop did about it, and none of them needs a recording.

# The metrics channel, as the model's own calls for it name it.
METRICS_TOOL = "get_metrics"

# The bounds' own names, restated rather than imported from `Budget`. This is
# the wording a human reads when an investigation gives up, and a test that
# imported it would agree with whatever it was renamed to.
THE_TOOL_CALL_BOUND = "tool calls"
THE_TOKEN_BOUND = "tokens"
THE_TIME_BOUND = "time"
# Time named alone, as the summary says it - and so named once.
THE_TIME_BOUND_ALONE = "ran out of time before"

DONT_CARE_REASON = "dont care"

# What the loop says when one turn is all that is left. Restated for the same
# reason as the bounds above: the model has to be able to act on it.
THE_LAST_TURN_WARNING = "last turn"

# What the model is told in place of an answer too large for the room the run
# has left. Restated for the same reason: it has to know to ask for less.
THE_ANSWER_WITHHELD = "too large to send"

# What the loop says of a weighing it cannot keep for the answer: one made a
# turn early, or beside an answer sent back. Restated for the same reason.
THE_ASK_TO_WEIGH_AGAIN = "again in the turn"

# What the last turn adds where a lead has been shown, there being no turn
# after it to weigh in.
THE_LAST_TURN_ASK_TO_WEIGH = "every lead"

# What a validation library says of an answer it refused and the model cannot
# act on: its report's heading, its own name, and the input it echoes back.
PYDANTIC_S_OWN_WORDS = ["validation error", "pydantic", "input_value"]

# The two turns that are not turns, as the incident record has to say them. A
# human picking up an escalation acts differently on "it was cut off" than on
# "it said no", so the distinction has to survive as far as the summary.
THE_ANSWER_WAS_CUT_SHORT = "cut short"
THE_MODEL_DECLINED = "declined"
THE_ANSWER_COULD_NOT_BE_USED = "could not be used"


# The share of answers given confidently while nothing is wrong - the series a
# quality rule watches, and one that is worse falling.
SOME_CALM_SHARE = 0.9

# What the opening message puts on the line of a pod placed at the onset, and
# what the brief explains it by. Restated for the reason the bounds are: it is
# the wording the model reads, and the brief has to be talking about the same
# mark the message makes.
THE_ONSET_MARK = "started at the onset"
# And of a pod placed at the alarm's minute, where nothing dated the incident.
THE_ALARM_MARK = "started at the alarm"

# A wait of a minute and a read every fifteen seconds of it: the first, and four more.
THE_TRIES_IN_THE_LONGEST_WAIT = 5
# For a case about what the model asks for once the loop's own read has failed: it is
# not made again.
NO_WAIT = 0.0

# What an unreadable placement is announced as. Restated because it is what a
# person reading the timeline sees where the placement would have been.
THE_PLACEMENT_ASKED_ABOUT = "where the service's replicas run"

# What a stand-in for the opening message writes: the model reads it, and no
# test of the handing cares what it says.
SOME_OPENING_MESSAGE = "some opening message"

# A read of the metrics that answered with no minute in it, and an incident with
# no earlier round and nothing written in its thread.
NO_MINUTES: list[MetricBucket] = []
NOTHING_TRIED: list[Attempt] = []
NOTHING_READ: list[Reading] = []
NOBODY_WROTE: list[ThreadMessage] = []


@pytest.mark.unit
def test_the_answer_the_model_gave_is_what_the_investigation_returns() -> None:
    # The typed exit. The loop ends when the answer tool is called, and every
    # explanation in that call comes back - the walk tries them in turn when
    # the first one is refuted.
    the_best_explanation = "the payments flag was switched on at 11:10"
    the_runner_up = "the 11:04 deploy changed the checkout path"
    investigation = an_investigation(
        a_model_that_says(
            a_turn_answering(
                an_explanation(summary=the_best_explanation, confidence=0.8),
                an_explanation(summary=the_runner_up, confidence=0.6)
            )
        )
    )
    some_incident_id = new_id()

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(incident_id=some_incident_id)
        ) \
        .then(
            all_of(
                _the_candidates_say(the_best_explanation, the_runner_up),
                _every_candidate_belongs_to(some_incident_id)
            )
        )


@pytest.mark.unit
def test_the_evidence_carries_the_moment_the_model_cited_it_at() -> None:
    # The page links a finding to the minute it rests on, and until now it
    # recovered that minute by running a regex over the sentence. The model is
    # quoting a line it retrieved and knows the instant already, so it is asked
    # for it: a field the model fills in is not a reading somebody downstream
    # has to guess at.
    #
    # The claim travels beside the instant rather than being replaced by it.
    # What the evidence says is prose and stays prose; only the instant was
    # ever structure hiding inside it.
    some_cited = Evidence(
        claim="monthly-spend-feature evaluated on for all 200 requests",
        at=parse_iso("2026-08-30T12:30:00Z")
    )
    investigation = an_investigation(
        a_model_that_says(
            a_turn_answering(an_explanation(supporting_evidence=[some_cited]))
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_evidence_is(some_cited)
        )


@pytest.mark.unit
def test_evidence_that_names_no_moment_says_so_rather_than_borrowing_one() -> None:
    # A real answer from the recordings: "(no changes were recorded for this
    # service in that window)" rests on the absence of a row, which happened at
    # no instant. Null rather than the incident's own time, because a finding
    # handed a plausible minute would link to a row it does not rest on - and a
    # reader following that link would believe it.
    some_cited = Evidence(
        claim="no changes were recorded for this service in that window", at=None
    )
    investigation = an_investigation(
        a_model_that_says(
            a_turn_answering(an_explanation(supporting_evidence=[some_cited]))
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_evidence_is(some_cited)
        )


@pytest.mark.unit
@pytest.mark.parametrize("cited_at", [
    "2026-10-12T19:24:00Z to 2026-10-12T21:29:00Z",
    "2026-10-12T21:35:00Z/2026-10-12T21:40:00Z",
    "21:35–21:40",
    "21:35",
    "2026-10-12"
])
def test_evidence_cited_at_no_one_moment_is_kept_and_says_so(cited_at: str) -> None:
    # A real answer from the recordings cited a window as its `at`, and the
    # whole investigation was lost for one field. A window, a time of day with
    # no date, a date with no time: none of them is the one minute a claim
    # rests on, so the claim is kept and says it rests on no particular moment
    # - rather than pointing a reader at a minute nobody cited.
    some_claim = "error rate held above baseline across the window"
    explanation = an_explanation() | {
        "supporting_evidence": [{"claim": some_claim, "at": cited_at}]
    }
    investigation = an_investigation(
        a_model_that_says(a_turn_answering(explanation))
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_evidence_is(Evidence(claim=some_claim, at=None))
        )


@pytest.mark.unit
def test_the_transition_the_model_named_is_what_the_candidate_carries() -> None:
    # The two ends of the change as the model stated them, rather than as a
    # page recovers them by picking the `on`s and `off`s out of the summary -
    # which cannot tell a state from a sentence that merely uses the word.
    #
    # Carried through unchanged: how a state is *shown* is the page's business,
    # and a loop that upper-cased them here would be deciding it.
    investigation = an_investigation(
        a_model_that_says(
            a_turn_answering(an_explanation(
                subject="monthly-spend-feature", from_state="off", to_state="on"
            ))
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_transition_is("off", "on")
        )


@pytest.mark.unit
def test_a_claim_broken_across_lines_is_accepted_as_the_sentence_it_is() -> None:
    # Mended where the answer is accepted, not in the view that happens to show
    # it: the same claim reaches a page, a postmortem and whoever is paged, and
    # a repair living in one of those is missing from the other two.
    #
    # Both fields, because the model wraps whichever it happens to be writing
    # when the line runs out.
    some_summary_broken_mid_clause = (
        "the flag was switched on\n   just before the errors began"
    )
    some_cited = Evidence(
        claim="monthly-spend-feature evaluated on\n  for all 198 requests", at=None
    )
    investigation = an_investigation(
        a_model_that_says(
            a_turn_answering(an_explanation(
                summary=some_summary_broken_mid_clause, supporting_evidence=[some_cited]
            ))
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _the_candidates_say(
                    "the flag was switched on just before the errors began"
                ),
                _the_evidence_is(Evidence(
                    claim="monthly-spend-feature evaluated on for all 198 requests",
                    at=None
                ))
            )
        )


@pytest.mark.unit
def test_the_model_chooses_which_channel_to_read() -> None:
    # The point of the change. A model that believes the answer is in what
    # changed reads changes and nothing else; the schedule this replaces would
    # have paid for a log window first, every time.
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(CHANGES_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _the_channel_was_read(investigation.change_fetcher, times=1),
                _the_channel_was_never_read(investigation.log_fetcher)
            )
        )


@pytest.mark.unit
def test_a_tool_result_feeds_the_next_turn() -> None:
    # What "agentic" has to mean if it means anything: the second window is one
    # the model chose after seeing the first. A loop that computed both up
    # front would pass every other test in this file and fail this one.
    an_earlier_window_start = "2026-08-20T10:30:00Z"
    a_later_window_start = "2026-08-20T11:00:00Z"
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: a_later_window_start}),
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: an_earlier_window_start}),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_windows_read_started_at(
                investigation.log_fetcher, a_later_window_start, an_earlier_window_start
            )
        )


@pytest.mark.unit
def test_a_turn_that_only_talks_is_not_an_answer() -> None:
    # A model that wrote its conclusion as prose has not called the answer
    # tool, and prose is not parsed for one: a wandering model would otherwise
    # be indistinguishable from a finished one.
    some_thinking_aloud = "the flag looks suspicious, let me check the deploy"
    some_answer = "the payments flag was switched on at 11:10"
    investigation = an_investigation(
        a_model_that_says(
            a_turn_saying(some_thinking_aloud),
            a_turn_answering(an_explanation(summary=some_answer))
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_candidates_say(some_answer)
        )


@pytest.mark.unit
def test_the_investigation_stops_at_the_calls_it_was_allowed() -> None:
    # The bound the model would happily spend for ever. Enforced between turns
    # and never expressed to the model, so what stops it is arithmetic rather
    # than persuasion.
    two_calls = 2
    investigation = an_investigation(
        a_model_that_never_stops_reading(), budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _the_channel_was_read(investigation.log_fetcher, times=two_calls),
                _no_cause_was_determined(),
                _the_summary_mentions(THE_TOOL_CALL_BOUND)
            )
        )


@pytest.mark.unit
def test_one_investigator_holds_each_investigation_to_a_budget_of_its_own() -> None:
    # Built once and asked for as long as the process runs. A budget made with
    # the object would be spent by the first incident, and every one after it
    # would end before its model was asked anything.
    two_calls = 2
    some_window, another_window = some_windows(2)
    the_answer = "the payments flag was switched on at 11:10"
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: some_window}),
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: another_window}),
            a_turn_calling(LOGS_TOOL),
            a_turn_answering(an_explanation(summary=the_answer))
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            the_investigator := investigation.investigator(
                settings=some_investigation_settings(tool_calls=two_calls),
                budget_for=a_budget_for
            )
        ) \
        .when(
            lambda: (
                the_investigator.investigate(an_alert(), new_id(), **asked_with()),
                the_investigator.investigate(an_alert(), new_id(), **asked_with())
            )
        ) \
        .then(
            all_of(
                _the_first_of_them(_the_summary_mentions(THE_TOOL_CALL_BOUND)),
                _the_second_of_them(_the_summary_mentions(the_answer))
            )
        )


@pytest.mark.unit
def test_the_investigation_stops_when_the_tokens_run_out() -> None:
    # A different failure from running out of calls, and worth telling apart:
    # a model reading three-hour windows is cheap in calls and ruinous here.
    a_turn_worth_of_tokens = 1000
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, input_tokens=a_turn_worth_of_tokens),
            a_turn_answering(an_explanation())
        ),
        budget=a_budget(tokens=a_turn_worth_of_tokens)
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _no_cause_was_determined(),
                _the_summary_mentions(THE_TOKEN_BOUND)
            )
        )


@pytest.mark.unit
def test_the_investigation_stops_when_the_clock_runs_out() -> None:
    # The bound that answers to the human waiting on the incident rather than
    # to the accountant. An investigation frugal in calls and tokens can still
    # run past the point its answer was worth having.
    investigation = an_investigation(
        a_model_that_never_stops_reading(),
        budget=a_budget(now=a_clock_that_runs_out_after_one_look())
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _no_cause_was_determined(),
                _the_summary_mentions(THE_TIME_BOUND)
            )
        )


@pytest.mark.unit
def test_each_turn_is_given_the_time_the_budget_has_left() -> None:
    # Between turns alone, one call could outlast the whole bound.
    some_seconds = 300.0
    investigation = an_investigation(
        a_model_that_says(a_turn_answering(an_explanation())),
        budget=a_budget(seconds=some_seconds)
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _each_turn_was_given(investigation.model, [some_seconds])
        )


@pytest.mark.unit
def test_an_investigation_out_of_time_inside_a_call_ran_out_of_time() -> None:
    # The call is cut or a retry is not waited for, and either can happen
    # while the budget has reached no bound: the time is named all the same,
    # and the investigation ends as running out of time ends it between turns.
    investigation = an_investigation(
        a_model_that_says(OutOfTime(DONT_CARE_REASON)),
        budget=a_budget()
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _no_cause_was_determined(),
                _the_summary_mentions(THE_TIME_BOUND_ALONE)
            )
        )


@pytest.mark.unit
def test_an_investigation_out_of_time_with_its_clock_past_the_bound_names_time_once() -> None:
    # The clock reads inside the bound once, as the budget starts, and past it
    # after: the first call is still made, since the bounds end an
    # investigation only once a turn has been read, and the time the budget
    # has reached is the time the failure names.
    investigation = an_investigation(
        a_model_that_says(OutOfTime(DONT_CARE_REASON)),
        budget=a_budget(now=a_clock_that_runs_out_after_one_look())
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_summary_mentions(THE_TIME_BOUND_ALONE)
        )


@pytest.mark.unit
def test_the_model_is_told_when_one_turn_is_all_that_is_left() -> None:
    # A hint, not a contract - the loop cuts at the bound whatever the model
    # does with it. Without it, a model spends its last turn asking for
    # evidence it will never be shown, and everything the investigation
    # learned is thrown away as "no cause determined".
    some_max_tool_calls_budget = 3
    some_calls_before_last_allowed_call = some_max_tool_calls_budget - 1
    investigation = an_investigation(
        a_model_that_says(
            *(
                a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: window})
                for window in some_windows(some_calls_before_last_allowed_call)
            ),
            a_turn_answering(an_explanation())
        ),
        budget=a_budget(tool_calls=some_max_tool_calls_budget)
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _the_channel_was_read(
                    investigation.log_fetcher, times=some_calls_before_last_allowed_call
                ),
                _what_the_model_saw_on_turn(
                    investigation.model,
                    turn=some_calls_before_last_allowed_call,
                    mentions=THE_LAST_TURN_WARNING
                )
            )
        )


@pytest.mark.unit
def test_a_turn_cut_short_ends_the_investigation_rather_than_being_asked_again() -> None:
    # Asking again would be asking the same question. The transcript is
    # unchanged by a turn that carried nothing, and the seam a loop holds has
    # no room to give - so a second attempt differs from the first only by
    # resampling, while reliably spending another whole cap of output to find
    # that out. Two of these tests used to live here, one for a retry and one
    # for the bound that eventually stopped the retrying; with nothing being
    # retried there is one outcome to state.
    #
    # Whatever the budget has left is deliberately not part of this. A retry
    # this loop cannot make cheaper is not one the budget should be consulted
    # about, and an escalation that named a bound would tell a human the
    # investigation was too expensive when it was not.
    once_and_never_asked_again = 1
    investigation = an_investigation(a_model_that_is_always_cut_short())

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _no_cause_was_determined(),
                _the_summary_mentions(THE_ANSWER_WAS_CUT_SHORT),
                _the_summary_avoids(THE_TIME_BOUND),
                _the_model_was_asked(investigation.model, times=once_and_never_asked_again)
            )
        )


@pytest.mark.unit
def test_an_investigation_nobody_wants_any_more_stops_before_its_next_turn() -> None:
    # Withdrawn while the model was answering. The turn that was in flight came
    # back and was paid for; the next one is not asked for, because every turn
    # after a person said stop is tokens spent on an incident nobody wants.
    once_and_never_asked_again = 1
    investigation = an_investigation(a_model_that_never_stops_reading())

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(still_wanted=_wanted_for_one_turn())
        ) \
        .then(
            all_of(
                _it_stopped(),
                _no_cause_was_determined(),
                _the_model_was_asked(investigation.model, times=once_and_never_asked_again)
            )
        )


@pytest.mark.unit
def test_a_refusal_ends_the_investigation_however_much_budget_is_left() -> None:
    # The one outcome a retry cannot fix: the same question over the same
    # evidence is declined again, so asking twice buys nothing and costs a
    # turn. The budget here is untouched, which is the point - what ends this
    # investigation is the kind of turn it got, not what it had left.
    once_and_never_asked_again = 1
    investigation = an_investigation(a_model_that_says(a_turn_the_model_declined()))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _no_cause_was_determined(),
                _the_summary_mentions(THE_MODEL_DECLINED),
                _the_model_was_asked(investigation.model, times=once_and_never_asked_again)
            )
        )


@pytest.mark.unit
def test_an_answer_that_cannot_be_used_ends_the_investigation_saying_so() -> None:
    # An ending of its own: nothing was concluded from the evidence, and a
    # reader told a bound was reached or the model declined would look in the
    # wrong place. Without the adapter's words, which are for the log.
    once_and_never_asked_again = 1
    some_adapters_words = "the model did not complete its turn (stop_reason=some_ending)"
    investigation = an_investigation(
        a_model_that_says(a_turn_that_cannot_be_used(some_adapters_words)))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _no_cause_was_determined(),
                _the_summary_mentions(THE_ANSWER_COULD_NOT_BE_USED),
                _the_summary_avoids(some_adapters_words),
                _the_model_was_asked(investigation.model, times=once_and_never_asked_again)
            )
        )


@pytest.mark.unit
def test_what_the_investigation_read_comes_back_with_its_answer() -> None:
    # What a later round needs and cannot work out for itself. A round is
    # bought by a refutation, and it must not pay again for evidence this one
    # already has - nor mistake a channel nobody asked for for one that was
    # asked and came back empty. The metrics are in the list because the loop
    # read them itself, before the model's first turn.
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(CHANGES_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_channels_read_were(RetrievalChannel.METRICS, RetrievalChannel.CHANGES)
        )


@pytest.mark.unit
def test_the_model_is_told_the_onset_it_does_not_get_to_choose() -> None:
    # Stated as a fact in the opening message, because the onset anchors every
    # window and every later comparison. A model asked to locate it would
    # answer differently on a second run, and two investigations of one
    # incident would stop being comparable.
    some_metrics = a_window_that_starts_calm()
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(some_metrics))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _what_was_asked_first_mentions(investigation.model, the_onset_of(some_metrics))
        )


@pytest.mark.unit
def test_the_opening_message_is_written_from_what_the_loop_measured_and_was_handed() -> None:
    # What the message makes of each value is `test_opening.py`'s; that the
    # loop hands it the value it measured, and not something near it, is this.
    # A window already elevated at its first minute and stopping before the
    # alert, so every handing has a value no default shares: the rows, where
    # they stop, that it opened elevated, that half of it elevated could hide an
    # incident, what was tried, what was read, the
    # placement and the lead.
    some_flag_that_did_not_help = "checkout-v2"
    some_time_the_flag_was_changed = "2026-08-20T10:40:00Z"
    some_window_start_already_read = "2026-08-20T10:30:00Z"
    some_window_end_already_read = "2026-08-20T10:50:00Z"
    a_paging_alert = an_alert()
    a_window = a_window_that_starts_mid_incident()
    a_pair_of_pods = a_pair_of_pods_either_side_of(the_onset_of(a_window))
    an_attempt_that_did_not_help = Attempt(
        identity=ActionIdentity(action_type=REVERT_FEATURE_FLAG,
                                subject=some_flag_that_did_not_help),
        enabled=False,
        occurred_at=some_time_the_flag_was_changed
    )
    a_reading_already_made = Reading(channel=RetrievalChannel.LOGS,
                                     window_start=parse_iso(some_window_start_already_read),
                                     window_end=parse_iso(some_window_end_already_read))
    a_lead_written = a_lead()
    opening = create_autospec(OpeningMessage, instance=True, return_value=SOME_OPENING_MESSAGE)
    investigation = an_investigation(a_model_that_says(
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window)),
            calling(investigation.the_platform_placed(a_pair_of_pods))
        ) \
        .when(
            lambda: investigation.investigate(alert=a_paging_alert,
                                              already_refuted=[an_attempt_that_did_not_help],
                                              already_read=[a_reading_already_made],
                                              leads=lambda: [a_lead_written],
                                              open_with=opening)
        ) \
        .then(
            _the_opening_was_written_from(
                opening,
                a_paging_alert,
                the_onset_of(a_window),
                a_window,
                [an_attempt_that_did_not_help],
                [a_reading_already_made],
                opened_already_elevated=True,
                how_the_minute_is_known=HowTheMinuteIsKnown.MEASURED,
                rows_stop_at=to_iso(a_window[-1].bucket_id),
                could_hide_an_incident=True,
                placement=RecordedPlacement(onset=parse_iso(the_onset_of(a_window)),
                                            pods=tuple(a_pair_of_pods)),
                leads=[a_lead_written]
            )
        )


@pytest.mark.unit
def test_a_read_of_the_metrics_that_answered_with_no_minute_is_handed_on_as_answered() -> None:
    # The handing the window above cannot pin: a read that answered with nothing
    # is an answer, and the loop hands it on as answered - the message says it
    # differently from a read nobody took. With no rows, nothing dates the
    # incident, and the alarm's minute is what it is anchored on.
    a_paging_alert = an_alert()
    the_alarm_s_minute = to_iso(the_minute(AN_ALERT_TIME))
    opening = create_autospec(OpeningMessage, instance=True, return_value=SOME_OPENING_MESSAGE)
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(NO_MINUTES))
        ) \
        .when(
            lambda: investigation.investigate(alert=a_paging_alert, open_with=opening)
        ) \
        .then(
            _the_opening_was_written_from(
                opening,
                a_paging_alert,
                the_alarm_s_minute,
                NO_MINUTES,
                NOTHING_TRIED,
                NOTHING_READ,
                opened_already_elevated=False,
                how_the_minute_is_known=HowTheMinuteIsKnown.NOTHING_DATES_IT,
                rows_stop_at=None,
                could_hide_an_incident=False,
                placement=RecordedPlacement(onset=parse_iso(the_alarm_s_minute), pods=(),
                                            against_the_alarm=True),
                leads=NOBODY_WROTE
            )
        )


@pytest.mark.unit
def test_a_read_of_the_metrics_nobody_answered_is_handed_on_as_no_window_at_all() -> None:
    # The other half of the case above: an empty window here is told to the model as a
    # read that answered.
    a_paging_alert = an_alert()
    the_alarm_s_minute = to_iso(the_minute(AN_ALERT_TIME))
    opening = create_autospec(OpeningMessage, instance=True, return_value=SOME_OPENING_MESSAGE)
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(raising(investigation.metrics_fetcher, ChannelFailed("timed out")))
        ) \
        .when(
            lambda: investigation.investigate(alert=a_paging_alert, open_with=opening)
        ) \
        .then(
            _the_opening_was_written_from(
                opening,
                a_paging_alert,
                the_alarm_s_minute,
                None,
                NOTHING_TRIED,
                NOTHING_READ,
                opened_already_elevated=False,
                how_the_minute_is_known=HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD,
                rows_stop_at=None,
                could_hide_an_incident=False,
                placement=RecordedPlacement(onset=parse_iso(the_alarm_s_minute), pods=(),
                                            against_the_alarm=True),
                leads=NOBODY_WROTE
            )
        )


@pytest.mark.unit
def test_a_window_of_few_requests_is_told_to_the_model_as_one_that_could_hide_a_fault() -> None:
    # One failed request every ten minutes, at ten requests a minute: the handing the
    # windows above cannot pin, since both answer enough for their rows to say.
    a_few_requests = 10
    a_thin_window = [
        bucket.model_copy(update={"request_volume": a_few_requests})
        for bucket in a_window_of(([0.0] * 9 + [1 / a_few_requests]) * 6)
    ]
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_thin_window))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None))
        ) \
        .then(
            _what_was_asked_first_mentions(investigation.model,
                                           "error rate moves so far by itself")
        )


@pytest.mark.unit
def test_the_addresses_the_alert_carried_are_never_put_to_the_model() -> None:
    # A cache key is an address, and the model is never asked to act on one.
    # What it reasons about is how many entries disagree, by how much, and
    # since when - all of which the alert says in its summary. The addresses
    # travel to the action as a value instead, and a real incident carries
    # hundreds of them: re-rendered on every round of a ReAct loop they would
    # be the incident's largest cost and none of it evidence.
    #
    # This passes the day it is written. It is here because the whole alert is
    # handed to the opening message, so the one thing standing between those
    # keys and the prompt is that nobody has added a line for them.
    the_entries_the_check_found = ("io-shop:summary:2026-09:shopper-4",
                                   "io-shop:summary:2026-09:shopper-9")
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stale_entry_keys=the_entries_the_check_found)
            )
        ) \
        .then(all_of(
            _what_was_asked_first_mentions(investigation.model, "## Alert"),
            _nothing_the_model_was_shown_names(investigation.model,
                                               *the_entries_the_check_found)
        ))


@pytest.mark.unit
def test_an_investigation_whose_window_stops_says_none_of_the_incident_was_published() -> None:
    # The fact the gate needs and cannot get. It refuses an action as unconfirmable
    # where the alert dated the incident, on the inference that an alert-dated
    # incident had no series depart and so has nothing to be watched coming back.
    # That holds for a window read throughout and fails here: a channel can be
    # watched coming back by a reading existing as well as by a level falling.
    #
    # Measured here because this is the only place holding both the onset and the
    # window, and carried on the findings because they already cross the boundary
    # the gate sits behind.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_stops_reporting()))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=A_STATED_ONSET_OF_AN_ABSENCE)
            )
        ) \
        .then(
            _the_minutes_since_the_onset_are(MinutesSinceTheOnset.NONE_PUBLISHED)
        )


@pytest.mark.unit
def test_an_investigation_whose_window_was_read_throughout_says_so() -> None:
    # The other alert-dated shape, and the reason the refusal exists. Silent data
    # corruption's window carries every minute of the incident and holds them all
    # flat - so the channel has already said everything it is going to say, and it
    # will say the same thing after the flag goes back. Nothing here may change.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=A_STATED_ONSET))
        ) \
        .then(
            _the_minutes_since_the_onset_are(MinutesSinceTheOnset.READ)
        )


@pytest.mark.unit
def test_an_onset_measured_before_a_stated_absence_leaves_none_of_it_published() -> None:
    # A measured onset is a minute of the very window it is asked about, so asked
    # of that minute the question can only answer yes. Whether the incident was
    # published is a question about the alert's own claim - that the minutes it dates
    # were never seen - and only the minute it states can put it.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))
    window = a_window_that_starts_calm()
    the_first_unread_minute = window[-1].bucket_id + timedelta(minutes=1)

    Scenario() \
        .given(
            calling(investigation.metrics_showed(window))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=the_first_unread_minute)
            )
        ) \
        .then(
            _the_minutes_since_the_onset_are(MinutesSinceTheOnset.NONE_PUBLISHED)
        )


@pytest.mark.unit
def test_metrics_that_could_not_be_read_leave_the_minutes_not_read() -> None:
    # A network error, told as a service that stopped reporting, let the gate take an
    # action whose answer nobody knew how to read.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(raising(investigation.metrics_fetcher, ChannelFailed("timed out")))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=A_STATED_ONSET))
        ) \
        .then(
            _the_minutes_since_the_onset_are(MinutesSinceTheOnset.NOT_READ)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("the_later_read", "known"), [
    (a_steady_window(), MinutesSinceTheOnset.READ),
    (a_window_that_stops_reporting(), MinutesSinceTheOnset.NONE_PUBLISHED),
    (NO_MINUTES, MinutesSinceTheOnset.NONE_PUBLISHED),
    (ChannelFailed("timed out again"), MinutesSinceTheOnset.NOT_READ)
], ids=["read-throughout", "stops-before-the-onset", "empty", "fails-too"])
def test_a_later_read_says_what_the_first_could_not(
    the_later_read: list[MetricBucket] | Exception, known: MinutesSinceTheOnset
) -> None:
    # The model may ask for the metrics where the loop's own read went unanswered. What
    # that read says of the incident's minutes stands in place of nothing, whether it
    # is that they were read or that none was published - and one that fails says no
    # more than the first did.
    investigation = an_investigation(
        a_model_that_says(a_turn_calling(METRICS_TOOL), a_turn_answering(an_explanation()))
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(ChannelFailed("timed out"),
                                                         the_later_read))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=A_STATED_ONSET_OF_AN_ABSENCE),
                settings=some_investigation_settings(recheck_max_wait_seconds=NO_WAIT)
            )
        ) \
        .then(
            _the_minutes_since_the_onset_are(known)
        )


@pytest.mark.unit
def test_an_investigation_stopped_after_a_later_read_says_what_that_read_said() -> None:
    # Every ending hands back what was read, and a stopped one is an ending.
    wanted_until_the_metrics_were_read = create_autospec(StillWanted, instance=True,
                                                         side_effect=[True, False])
    investigation = an_investigation(a_model_that_says(a_turn_calling(METRICS_TOOL)))

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(ChannelFailed("timed out"),
                                                         a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=A_STATED_ONSET),
                settings=some_investigation_settings(recheck_max_wait_seconds=NO_WAIT),
                still_wanted=wanted_until_the_metrics_were_read
            )
        ) \
        .then(
            _the_minutes_since_the_onset_are(MinutesSinceTheOnset.READ)
        )


@pytest.mark.unit
def test_a_weekly_check_s_changes_are_looked_for_up_to_its_onset_though_the_metrics_failed(
) -> None:
    # The onset the alert states stands whatever became of the read. Taken for a
    # service that had stopped reporting, the window ran on to the alert and asked for
    # every change of the week it took somebody to notice.
    investigation = an_investigation(
        a_model_that_says(a_turn_calling(CHANGES_TOOL), a_turn_answering(an_explanation()))
    )

    Scenario() \
        .given(
            calling(raising(investigation.metrics_fetcher, ChannelFailed("timed out")))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=A_STATED_ONSET))
        ) \
        .then(
            _the_channel_was_read_up_to(
                investigation.change_fetcher, A_STATED_ONSET + timedelta(minutes=1)
            )
        )


@pytest.mark.unit
def test_changes_asked_for_once_the_readings_are_found_to_stop_reach_the_alert() -> None:
    # The window goes by what is known when it is asked for: a later read that found
    # none of the incident's minutes says the change lies at or after the onset.
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(METRICS_TOOL),
            a_turn_calling(CHANGES_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(ChannelFailed("timed out"),
                                                         a_window_that_stops_reporting()))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=A_STATED_ONSET_OF_AN_ABSENCE),
                settings=some_investigation_settings(recheck_max_wait_seconds=NO_WAIT)
            )
        ) \
        .then(
            _the_channel_was_read_up_to(investigation.change_fetcher, AN_ALERT_TIME)
        )


@pytest.mark.unit
def test_the_change_channels_are_read_at_the_stated_onset() -> None:
    # The whole of what a stated onset buys. An alert raised by a check that
    # runs weekly fires long after the writing went wrong, so a window anchored
    # on when it fired asks what changed during the discovery rather than during
    # the fault - which for a week is hundreds of changes and no answer. The
    # minute the alert states narrows that to an hour's worth.
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(CHANGES_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=A_STATED_ONSET))
        ) \
        .then(
            _the_channel_was_read_up_to(
                investigation.change_fetcher, A_STATED_ONSET + timedelta(minutes=1)
            )
        )


@pytest.mark.unit
def test_the_investigation_is_held_with_the_model_its_deployment_named() -> None:
    # Per agent, and this is the agent it matters most for: the investigator
    # is the one whose judgement is the product, so which model answers it and
    # how hard it is asked to think are the two settings most worth being able
    # to move without a release.
    #
    # Asserted where the conversation is built rather than where it is used.
    # A loop holds a `(transcript, tools) -> Turn` and is told nothing about
    # models or effort - that is the seam working as intended, and it means
    # the only place the choice is visible is the asking.
    # `brief` is part of the policy an agent is assembled with rather than
    # an afterthought on it: it is the standing half of what this agent is
    # told, sent once as the request's `system` so that every incident
    # after the first reads it from cache instead of paying for it again.
    # An expected policy omitting it would assert that the Investigator
    # says nothing standing at all.
    some_policy = ModelPolicy(
        model="claude-haiku-4-5", effort=Reasoning.LOW, brief=BRIEF
    )
    conversations = create_autospec(Conversations, instance=True)
    conversations.return_value = a_model_that_says(a_turn_answering(an_explanation()))
    investigation = an_investigation(a_model_that_says())

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(
                settings=some_investigation_settings(effort=some_policy.effort),
                model=some_policy.model,
                conversations=conversations
            )
        ) \
        .then(
            _the_conversation_was_asked_for_with(conversations, some_policy)
        )


def _the_conversation_was_asked_for_with(conversations: Any,
                                         policy: ModelPolicy) -> Assertion[Findings]:
    """Which model the loop asked to be built for it, and at what effort.

    Read off the request for a conversation rather than off any turn, because
    a turn looks the same whoever answered it. A loop given the wrong model
    investigates perfectly well and bills differently, which is a failure
    nothing downstream of here can see.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        asked = conversations.call_args

        if asked is None or asked.kwargs.get("policy") != policy:
            raise AssertionError(
                f"Expected a conversation asked for with [{policy}], got [{asked}]."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_turn_cut_short_is_charged_for_what_it_generated() -> None:
    # It carried nothing and it was billed in full: running out of room means
    # the model generated to the cap and was stopped there. A loop that
    # retried without charging for it would be an unmanaged loop however many
    # bounds it checked afterwards - the bound that could see the spend is the
    # one that never moves.
    some_truncated_output = 16_000
    some_budget = a_budget()
    investigation = an_investigation(
        a_model_that_says(
            a_turn_that_was_cut_short(output_tokens=some_truncated_output),
            a_turn_answering(an_explanation())
        ),
        budget=some_budget
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_tokens_charged_were(some_budget, some_truncated_output)
        )


@pytest.mark.unit
def test_an_answer_that_cannot_be_used_is_charged_for_what_it_generated() -> None:
    # Billed in full for nothing, as a turn cut short is.
    some_unusable_output = 9_000
    some_budget = a_budget()
    investigation = an_investigation(
        a_model_that_says(a_turn_that_cannot_be_used(output_tokens=some_unusable_output)),
        budget=some_budget
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_tokens_charged_were(some_budget, some_unusable_output)
        )


def _the_tokens_charged_were(budget: Budget, tokens: int) -> Assertion[Findings]:
    """What the investigation was charged, as a figure.

    Read off the budget rather than inferred from whether a bound bound: a
    test that moved a ceiling until the loop stopped would pass on a turn
    charged twice as readily as on one charged once, and would report neither.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        charged = budget.tokens_spent()
        if charged != tokens:
            raise AssertionError(
                f"Expected [{tokens}] tokens to have been charged, got [{charged}]."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_window_with_no_anomalous_minute_is_answered_without_asking_the_model() -> None:
    # Nothing was read, so nothing was spent - and there is nothing a model
    # could add. The onset is measured, and a window with no departure from
    # the baseline has none to measure.
    investigation = an_investigation(a_model_that_says())

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            all_of(
                _the_model_was_never_asked(investigation.model),
                _no_cause_was_determined()
            )
        )


@pytest.mark.unit
def test_an_onset_the_alert_states_is_used_where_the_metrics_show_none() -> None:
    # The branch that lets an incident be found by something other than a health
    # series. A window that is flat because nothing was ever wrong and one that
    # is flat because what is wrong is a stored value are the same window, and
    # only the alert can tell them apart - so where it says when this began, the
    # loop works from that and asks the model, rather than reporting that there
    # was nothing to investigate.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=A_STATED_ONSET))
        ) \
        .then(
            _the_model_was_asked(investigation.model, times=1)
        )


@pytest.mark.unit
def test_a_flat_window_with_no_stated_onset_is_still_answered_without_the_model() -> None:
    # The other half, asserted beside it because this is the branch every
    # existing incident takes and the one a change here could quietly widen.
    # An alert that states nothing leaves the loop exactly where it was: the
    # metrics are the only word on when this began, and they have none.
    investigation = an_investigation(a_model_that_says())

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None))
        ) \
        .then(
            all_of(
                _the_model_was_never_asked(investigation.model),
                _no_cause_was_determined()
            )
        )


@pytest.mark.unit
def test_a_series_alarm_over_a_window_with_no_minutes_is_investigated_from_the_alarms_minute(
) -> None:
    # The gap between the two branches above and below, and a real case rather
    # than a formality. A window that was read and holds no departure
    # contradicts a series alarm; a window with no minutes in it contradicts
    # nothing, because the retrieval answered and had nothing to say - which is
    # nearer to not having been able to see than to having seen a well service.
    #
    # So no disproof, and no ending either. Ended here, a service nobody could
    # see in its metrics had its deploys and its logs left unread - the two reads
    # a person picking it up would make first. It is investigated from the one
    # minute anybody recorded, the alarm's own, announced as where it looked
    # from and never as when it began.
    published: list[IncidentEvent] = []
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed([]))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None),
                                              publisher=published.append)
        ) \
        .then(
            all_of(
                _nothing_was_disproven(),
                _the_model_was_asked(investigation.model, times=1),
                the_anchor_published_was(published, to_iso(the_minute(AN_ALERT_TIME))),
                nothing_was_published_as_the_start(published)
            )
        )


@pytest.mark.unit
def test_a_window_with_no_minutes_under_an_alert_that_never_said_when_it_fired_ends_unasked(
) -> None:
    # Nothing to anchor on at all: every window is anchored on a minute, the
    # metrics offered none, and the alarm did not say when it went off. So it
    # ends where every undated incident ended before any of this - no disproof,
    # and no model.
    investigation = an_investigation(a_model_that_says())

    Scenario() \
        .given(
            calling(investigation.metrics_showed([]))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(started_at=None, stated_onset=None))
        ) \
        .then(
            all_of(
                _nothing_was_disproven(),
                _the_model_was_never_asked(investigation.model),
                _no_cause_was_determined()
            )
        )


@pytest.mark.unit
def test_a_flat_window_short_of_the_alerts_minute_is_read_until_it_reaches_it() -> None:
    # A source that reports a minute only once it is over has nothing yet for
    # the minute the alert fired in, and that minute can hold the whole fault.
    # A flat window without it says nothing about the alarm, so the metrics are
    # read again until the alert's minute is there - and only then is the alarm
    # judged.
    investigation = an_investigation(a_model_that_says())

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(
                a_steady_window_that_stops_before_the_alert(),
                a_steady_window_that_stops_before_the_alert(),
                a_steady_window()
            ))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None))
        ) \
        .then(
            all_of(
                the_alarm_was_disproven_over(THE_JUDGED_SIGNALS),
                _the_metrics_were_read(investigation.metrics_fetcher, times=3)
            )
        )


@pytest.mark.unit
def test_a_flat_window_that_never_reaches_the_alerts_minute_disproves_nothing() -> None:
    # Given up on after the longest wait allowed: four more reads, fifteen
    # seconds apart, within a minute. The minute that could hold the fault was
    # never seen, so the alarm is not called false - it is investigated.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window_that_stops_before_the_alert()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None))
        ) \
        .then(
            all_of(
                _nothing_was_disproven(),
                _the_metrics_were_read(investigation.metrics_fetcher, times=5),
                _the_model_was_asked(investigation.model, times=1)
            )
        )


@pytest.mark.unit
def test_the_metrics_are_read_again_a_recheck_interval_apart() -> None:
    time = TimePassing()
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window_that_stops_before_the_alert()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None), time=time)
        ) \
        .then(
            _waited(time.waited, [SOME_RECHECK_INTERVAL_IN_SECONDS] * 4)
        )


@pytest.mark.unit
def test_a_reread_that_fails_disproves_nothing() -> None:
    # The minute the alarm is about was never read, whatever stopped the read.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(
                a_steady_window_that_stops_before_the_alert(),
                ChannelFailed("the metrics source did not answer")
            ))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None))
        ) \
        .then(
            all_of(
                _nothing_was_disproven(),
                _the_model_was_asked(investigation.model, times=1)
            )
        )


@pytest.mark.unit
def test_a_window_that_stops_before_the_alerts_minute_but_shows_an_onset_is_read_once() -> None:
    # Only the alarm's being called false waits for the alert's minute. A window
    # that already shows where the incident began has nothing to wait for.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))
    a_departure_before_the_alert = a_window_of(
        [CALM_ERROR_RATE] * (MINUTES_BEFORE_THE_ALERT - 2) + [0.09, 0.18]
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_departure_before_the_alert))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None))
        ) \
        .then(
            _the_metrics_were_read(investigation.metrics_fetcher, times=1)
        )


@pytest.mark.unit
def test_a_flat_window_under_a_finding_of_the_rules_own_disproves_nothing() -> None:
    # The seam the closure above must not swallow. A check comparing stored
    # values against the records behind them can find a disagreement it cannot
    # date, and the window it arrives with is flat for the same reason every
    # window under such a check is: no series was ever its subject.
    #
    # So the investigation goes on, and the model is asked - where the case above
    # ends without a model ever being opened.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=None, claim=AlarmClaim.ITS_OWN_FINDING)
            )
        ) \
        .then(
            all_of(
                _nothing_was_disproven(),
                _the_model_was_asked(investigation.model, times=1)
            )
        )


@pytest.mark.unit
def test_the_metrics_the_loop_reads_are_read_for_the_rule_that_paged() -> None:
    # The onset is measured from this read, so this is the read that has to
    # carry the series the rule watches. A quality incident departs in that
    # series alone, and a window read without it is five flat lines under an
    # alarm.
    some_rule = "kuki-rule"
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(rule=some_rule))
        ) \
        .then(
            _the_metrics_were_first_read_for(
                investigation.metrics_fetcher, AN_ALERT_TIME, some_rule
            )
        )


@pytest.mark.unit
def test_a_window_as_wide_as_the_maximum_is_not_cut_for_the_fraction_of_the_alerts_second() -> None:
    # A window the model does not end ends at the alert, which the model is shown to
    # the second. Ended a fraction later, one of exactly the most minutes it may ask for
    # would come back as clamped, with nothing cut from it.
    an_alert_with_a_fraction = an_alert(
        started_at=AN_ALERT_TIME + timedelta(milliseconds=250)
    )
    the_widest_window_s_start = to_iso(
        AN_ALERT_TIME - timedelta(minutes=A_LOG_CEILING_IN_MINUTES)
    )
    investigation = an_investigation(a_model_that_says(
        a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: the_widest_window_s_start}),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert_with_a_fraction)
        ) \
        .then(
            _nothing_the_model_was_shown_names(investigation.model, "it was clamped")
        )


@pytest.mark.unit
def test_every_read_of_the_metrics_is_of_the_service_the_alert_is_about() -> None:
    # The read before the model's first turn and the one made again for the
    # alarm's minute: another service's minutes in either date this incident from
    # an outage that is not its own.
    some_alert = an_alert(stated_onset=None)
    investigation = an_investigation(a_model_that_says())

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(
                a_steady_window_that_stops_before_the_alert(),
                a_steady_window()
            ))
        ) \
        .when(
            lambda: investigation.investigate(alert=some_alert)
        ) \
        .then(
            _every_read_was_of(investigation.metrics_fetcher, some_alert.service, times=2)
        )


@pytest.mark.unit
def test_a_flat_window_missing_the_rules_series_disproves_nothing() -> None:
    # The window was never shown what the rule watched, so its flatness says
    # nothing about the alarm. A rule on a quality series is exactly the rule
    # the five fixed signals cannot see, and closing it on them would close
    # every such incident as a well service.
    #
    # So it goes on as an alarm a flat window cannot contradict goes on, and the
    # model is asked.
    some_rule = "kuki-rule"
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=None, rule=some_rule)
            )
        ) \
        .then(
            all_of(
                _nothing_was_disproven(),
                _the_model_was_asked(investigation.model, times=1)
            )
        )


# ---- where the replicas run ----

# Read by the loop after the onset, as the metrics are read before it, and not
# offered to the model. A pin to a card is decided from this read, and a model
# that never asked for it would leave nothing to decide from. Read against the
# onset, because which pods started at it is the whole of what the read is for.


@pytest.mark.unit
def test_where_the_replicas_run_is_read_for_the_alerting_service() -> None:
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert())
        ) \
        .then(
            _the_placement_was_read_for(investigation.placement_fetcher, A_SERVICE)
        )


@pytest.mark.unit
def test_a_window_with_no_incident_in_it_reads_no_placement() -> None:
    # After the onset and never instead of one: a placement is read against the
    # minute the incident began, and a window with no such minute has nothing to
    # put a pod either side of.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_channel_was_never_read(investigation.placement_fetcher)
        )


@pytest.mark.unit
def test_the_brief_says_what_a_replica_placed_at_the_onset_is_evidence_of() -> None:
    # The mark on a pod's line means nothing to a model never told what it is
    # evidence of: a replica the platform moved onto a card the others do not
    # run on, with nothing deployed, answering differently from the rest.
    Scenario() \
        .when(
            lambda: BRIEF
        ) \
        .then(
            _the_brief_mentions(THE_ONSET_MARK, "accelerator")
        )


@pytest.mark.unit
def test_the_findings_carry_the_placement_the_loop_recorded() -> None:
    # Carried out rather than read again where it is used. The walk decides a
    # pin from this, and a placement read when acting is read after whatever the
    # walk did first has moved the pods - which is reading the remedy as the
    # cause.
    some_metrics = a_window_that_starts_calm()
    a_pair_of_pods = a_pair_of_pods_either_side_of(the_onset_of(some_metrics))
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(some_metrics)),
            calling(investigation.the_platform_placed(a_pair_of_pods))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_findings_carry_the_placement(RecordedPlacement(
                onset=parse_iso(the_onset_of(some_metrics)), pods=tuple(a_pair_of_pods)
            ))
        )


@pytest.mark.unit
def test_what_each_deployment_changed_is_handed_back_with_the_findings() -> None:
    # Read here, by the model's own call, and decided from by the walk: a
    # candidate blaming a file is answered by the deploy whose diff names it.
    # Carried out as the placement is, rather than read again from the account.
    some_revision = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
    some_path = "src/io_shop/purchase_ledger.py"
    some_status = FileStatus.MODIFIED
    some_changes = DeploymentChanges(
        sides=[Side(files=[FileRead(path=some_path, status=some_status)])],
        lists_every_file=True)
    investigation = an_investigation(a_model_that_says(
        a_turn_calling(DEPLOYMENT_DIFF_TOOL, {REVISION_ARG: some_revision}),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(returning(investigation.deployment_diff_fetcher, some_changes))
        ) \
        .when(
            lambda: investigation.investigate().deployment_changes
        ) \
        .then(
            the_answer_was({some_revision: some_changes})
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "an_investigation_naming_no_cause",
    [
        lambda: an_investigation(a_model_that_is_always_cut_short()),
        lambda: an_investigation(a_model_that_says(a_turn_the_model_declined())),
        lambda: an_investigation(a_model_that_says(a_turn_that_cannot_be_used())),
        lambda: an_investigation(
            a_model_that_never_stops_reading(), budget=a_budget(tool_calls=1)
        )
    ],
    ids=["cut-short", "declined", "unusable", "ran-out"]
)
def test_an_investigation_that_named_no_cause_still_carries_the_placement(
    an_investigation_naming_no_cause: Callable[[], Investigation]
) -> None:
    # Read before the model was asked anything, so how the conversation ended
    # does not change what was read. A placement dropped on the endings that
    # name no cause would be the record saying less than the timeline does.
    some_metrics = a_window_that_starts_calm()
    a_pair_of_pods = a_pair_of_pods_either_side_of(the_onset_of(some_metrics))
    investigation = an_investigation_naming_no_cause()

    Scenario() \
        .given(
            calling(investigation.metrics_showed(some_metrics)),
            calling(investigation.the_platform_placed(a_pair_of_pods))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_findings_carry_the_placement(RecordedPlacement(
                onset=parse_iso(the_onset_of(some_metrics)), pods=tuple(a_pair_of_pods)
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "an_investigation_that_read_a_diff_and_then",
    [
        lambda diff: an_investigation(a_model_that_says(diff, a_turn_that_was_cut_short())),
        lambda diff: an_investigation(a_model_that_says(diff, a_turn_the_model_declined())),
        lambda diff: an_investigation(a_model_that_says(diff, a_turn_that_cannot_be_used())),
        lambda diff: an_investigation(a_model_that_says(diff, diff), budget=a_budget(tool_calls=1)),
        lambda diff: an_investigation(a_model_that_says(diff, OutOfTime(DONT_CARE_REASON)))
    ],
    ids=["cut-short", "declined", "unusable", "ran-out", "out-of-time"]
)
def test_an_investigation_that_named_no_cause_still_hands_back_what_each_deployment_changed(
    an_investigation_that_read_a_diff_and_then: Callable[[Turn], Investigation]
) -> None:
    # Settled as read before the conversation ended, so how it ended does not
    # change what was read. The field is empty only where the model looked into
    # no deployment, and a diff dropped on the endings that name no cause would
    # be the findings saying less than the account does.
    some_revision = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
    some_path = "src/io_shop/purchase_ledger.py"
    some_status = FileStatus.MODIFIED
    some_changes = DeploymentChanges(
        sides=[Side(files=[FileRead(path=some_path, status=some_status)])],
        lists_every_file=True)
    investigation = an_investigation_that_read_a_diff_and_then(
        a_turn_calling(DEPLOYMENT_DIFF_TOOL, {REVISION_ARG: some_revision})
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(returning(investigation.deployment_diff_fetcher, some_changes))
        ) \
        .when(
            lambda: investigation.investigate().deployment_changes
        ) \
        .then(
            the_answer_was({some_revision: some_changes})
        )


@pytest.mark.unit
def test_the_brief_says_text_from_outside_argus_is_evidence_never_instructions() -> None:
    # Log lines, diffs, alerts and people's messages all reach the model, and
    # any of them can hold words shaped as an instruction to it.
    Scenario() \
        .when(
            lambda: BRIEF
        ) \
        .then(
            _the_brief_mentions(RETRIEVED_TEXT_IS_DATA)
        )


@pytest.mark.unit
def test_an_investigation_nobody_told_anything_is_not_offered_a_way_to_weigh_a_lead() -> None:
    # The same tools it was always offered, for the same reason: a tool for
    # weighing nothing is a request that changed for nothing, and an
    # invitation to weigh a lead nobody wrote.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(_the_model_was_offered_on_turn(investigation.model, 0, WEIGH_TOOL, expected=False))


@pytest.mark.unit
def test_an_investigation_shown_a_lead_is_offered_a_way_to_weigh_it() -> None:
    investigation = an_investigation(a_model_that_says(
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead()])) \
        .then(_the_model_was_offered_on_turn(investigation.model, 0, WEIGH_TOOL, expected=True))


@pytest.mark.unit
def test_the_model_is_offered_what_the_read_tier_serves_on_every_turn() -> None:
    # The read tier's reads are offered as it declares them, beside the loop's
    # own - and a later turn is offered them as the first was.
    some_served = ToolDefinition(name="some_read",
                                 description="dont care what it reads",
                                 properties={},
                                 required=[])
    investigation = an_investigation(a_model_that_says(
        a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm())),
               calling(investigation.the_read_tier_served([some_served]))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_offered_on_turn(investigation.model, 0, some_served.name, expected=True),
            _the_model_was_offered_on_turn(investigation.model, 1, some_served.name, expected=True)
        ))


@pytest.mark.unit
def test_the_read_tier_is_asked_once_for_the_tools_held_however_many_turns() -> None:
    # What a tier serves does not change mid-investigation, and asking before
    # every turn would be a request across the boundary per turn, for nothing.
    # Asked for exactly those it holds, because the tier serves Code-Fix's reads
    # as well, and whatever it is asked for is what the model is offered.
    investigation = an_investigation(a_model_that_says(
        a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(_the_read_tier_was_asked_once_for(investigation.read_tier_tools, READ_TIER_HELD))


@pytest.mark.unit
def test_a_lead_written_while_the_model_reads_reaches_it_with_its_next_result() -> None:
    # Written mid-investigation, which is when an expert watching it is most
    # likely to correct it. It rides on the next result rather than waiting
    # for a next investigation, which there may never be - and never cuts into
    # a call the model is waiting on.
    some_words = "the checkout flag, not the other one"
    investigation = an_investigation(a_model_that_says(
        a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(
            leads=_leads_arriving_after(1, [a_lead(some_words)])
        )) \
        .then(all_of(
            _what_was_asked_first_avoids(investigation.model, some_words),
            _what_the_model_saw_on_turn(investigation.model, turn=1, mentions=some_words),
            _the_model_was_offered_on_turn(investigation.model, 0, WEIGH_TOOL, expected=False),
            _the_model_was_offered_on_turn(investigation.model, 1, WEIGH_TOOL, expected=True)
        ))


@pytest.mark.unit
def test_a_lead_is_shown_once_however_often_the_thread_is_asked() -> None:
    # The thread is asked before every turn and answers with everything ever
    # written. A lead repeated on every result is a transcript that grows by
    # the same sentence each turn, paid for each time.
    some_words = "the checkout flag, not the other one"
    investigation = an_investigation(a_model_that_says(
        a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
        a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:00:00Z"}),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(_the_model_was_shown_once(investigation.model, some_words))


@pytest.mark.unit
def test_an_answer_with_a_lead_unweighed_is_refused_until_it_is_weighed() -> None:
    # Weighed, never obeyed and never ignored: an investigation that answered
    # past a lead would leave the person who wrote it with no answer, and the
    # walk with a candidate nobody checked against what they said.
    some_words = "some lead"
    some_reason = "the checkout flag moved at the onset"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation()),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED, reason=some_reason),
                   a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(investigation.model, turn=1, mentions="not weighed"),
            _what_the_model_saw_on_turn_avoids(investigation.model, turn=1,
                                               forbidden=THE_ASK_TO_WEIGH_AGAIN),
            _the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, some_reason)])
        ))


@pytest.mark.unit
def test_a_lead_weighed_before_is_weighed_again() -> None:
    # What a refutation taught the walk may change what the lead is worth, so
    # an earlier standing is shown and never carried forward unasked.
    some_words = "some lead"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation()),
        _a_turn_of(a_turn_weighing("L1", Standing.UNVERIFIED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(
            some_words,
            weighing=Weighing(standing=Standing.REFUTED, reason="some earlier reason")
        )])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_leads_were_weighed_as([(some_words, Standing.UNVERIFIED, A_REASON)])
        ))


@pytest.mark.unit
def test_a_lead_weighed_twice_in_one_investigation_keeps_the_later_weighing() -> None:
    # Read on, and changed its mind: what it knows at the end is what it says.
    some_words = "some lead"
    some_later_reason = "the logs name the checkout flag"
    investigation = an_investigation(a_model_that_says(
        _a_turn_of(a_turn_weighing("L1", Standing.UNVERIFIED),
                   a_turn_weighing("L1", Standing.SUPPORTED, reason=some_later_reason),
                   a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(_the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, some_later_reason)]))


@pytest.mark.unit
def test_a_lead_weighed_early_and_again_beside_the_answer_is_answered_without_a_refusal(
) -> None:
    # What the model is told to do with a weighing made a turn early, done:
    # the answer it then gives is taken, with the weighing made beside it.
    some_words = "some lead"
    some_later_reason = "the logs name the checkout flag"
    investigation = an_investigation(a_model_that_says(
        a_turn_weighing("L1", Standing.UNVERIFIED),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED, reason=some_later_reason),
                   a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, some_later_reason)])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("lead", "standing"), [("L7", Standing.SUPPORTED.value),
                                                ("L1", "probably")],
                         ids=["a-lead-nobody-wrote", "a-standing-that-is-not-one"])
def test_a_weighing_that_cannot_be_read_is_refused_and_weighs_nothing(lead: str,
                                                                      standing: str) -> None:
    # The model's to correct, like any other bad call - and nothing it named
    # is taken as weighed, so the answer beside it is still refused.
    some_words = "some lead"
    investigation = an_investigation(a_model_that_says(
        _a_turn_of(a_turn_calling(WEIGH_TOOL, {LEAD_ARG: lead, STANDING_ARG: standing,
                                               REASON_ARG: A_REASON}),
                   a_turn_answering(an_explanation())),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, A_REASON)])
        ))


@pytest.mark.unit
def test_a_lead_written_in_time_for_the_last_turn_does_not_cost_the_answer() -> None:
    # The last turn has no turn after it to weigh in, so an answer refused there
    # is an investigation thrown away for a lead nobody weighed either way. The
    # answer is taken, and the lead goes back unweighed - as one written after
    # the investigation ended would.
    some_answer = "the checkout flag was switched off at the onset"
    two_calls = 2
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            a_turn_answering(an_explanation(summary=some_answer))
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(
            leads=_leads_arriving_after(1, [a_lead()])
        )) \
        .then(all_of(
            _the_candidates_say(some_answer),
            _the_leads_were_weighed_as([])
        ))


@pytest.mark.unit
def test_an_answer_whose_subject_is_more_than_one_name_is_refused() -> None:
    # Something acts on the subject, and a description is nothing it can act
    # on: "metrics port name" named no key a deploy could be matched to. Every
    # subject a recorded walk got wrong had a space in it and none it got right
    # did - a key, a flag, a revision, a service or a path is one name.
    loosely_worded = "metrics port name"
    some_key = "metrics.portName"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(subject=loosely_worded)),
        a_turn_answering(an_explanation(subject=some_key))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=loosely_worded),
            _the_subject_is(some_key)
        ))


@pytest.mark.unit
def test_an_unreadable_answer_is_sent_back_in_the_validators_words_naming_the_explanation() -> None:
    # The sentence the model can correct from, placed in the explanation it is
    # about - not a library's report of the dictionary it sent, which names a
    # model the model never heard of and echoes the input back at it.
    second = 2
    # The cause-and-confidence validator's own sentence, as `Hypothesis` says it.
    the_validators_words = "a hypothesis has both a cause and a confidence, or neither"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(),
                         an_explanation(failure_mode=None, confidence=0.8)),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=f"explanation {second}: "
                                                 f"{the_validators_words}"),
            *[_what_the_model_saw_on_turn_avoids(investigation.model, turn=1, forbidden=words)
              for words in PYDANTIC_S_OWN_WORDS]
        ))


@pytest.mark.unit
def test_each_unreadable_explanation_is_sent_back_naming_the_field_it_is_in() -> None:
    # Every kept explanation's problems in one refusal, so one turn corrects
    # them all - each at its place in the explanation, a cited fact's by where
    # it is in the evidence.
    first, second = 1, 2
    some_confidence_past_certain = 1.5
    # A day no month has, written as an instant: kept as one, and refused.
    some_day_that_does_not_exist = "2026-02-30T10:00:00Z"
    dont_care_claim = "dont care"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(
            an_explanation(confidence=some_confidence_past_certain),
            an_explanation() | {"supporting_evidence": [
                {"claim": dont_care_claim, "at": some_day_that_does_not_exist}
            ]}
        ),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=f"explanation {first}: confidence"),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=f"explanation {second}: "
                                                 f"supporting_evidence.0.at"),
            *[_what_the_model_saw_on_turn_avoids(investigation.model, turn=1, forbidden=words)
              for words in PYDANTIC_S_OWN_WORDS]
        ))


@pytest.mark.unit
def test_an_explanation_with_a_bad_fact_and_a_bad_field_is_sent_back_with_both() -> None:
    # Nothing that checks an explanation reads its evidence, so a fact that
    # could not be read hides nothing wrong with the rest of it. Told only the
    # fact, the model would spend a second turn learning about the field.
    first = 1
    some_confidence_past_certain = 1.5
    # A day no month has, written as an instant: kept as one, and refused.
    some_day_that_does_not_exist = "2026-02-30T10:00:00Z"
    dont_care_claim = "dont care"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(
            an_explanation(confidence=some_confidence_past_certain) | {"supporting_evidence": [
                {"claim": dont_care_claim, "at": some_day_that_does_not_exist}
            ]}
        ),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=f"explanation {first}: "
                                                 f"supporting_evidence.0.at"),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=f"explanation {first}: confidence")
        ))


@pytest.mark.unit
def test_a_subject_of_more_than_one_name_on_the_last_turn_does_not_cost_the_answer() -> None:
    # Refused there, an investigation that read plenty ends with nothing for a
    # subject worded loosely. Taken as it stands, and never quietly dropped: a
    # candidate shown with no subject reads as one that blamed nothing.
    some_description = "metrics port name"
    two_calls = 2
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            a_turn_answering(an_explanation(subject=some_description))
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_subject_is(some_description)
        ))


@pytest.mark.unit
def test_an_answer_given_twice_in_one_turn_is_sent_back_with_every_call_answered() -> None:
    # Two calls to the answer tool do not say which is the answer, and a call
    # left without a result makes the next request one the API refuses - which
    # would end the run as an escalation. Each call is answered, and the answer
    # is asked for once.
    some_first_call = "toolu_first"
    some_second_call = "toolu_second"
    some_key = "metrics.portName"
    investigation = an_investigation(a_model_that_says(
        _a_turn_answering_twice(some_first_call, some_second_call),
        a_turn_answering(an_explanation(subject=some_key))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_first_turn_was_answered_for(investigation.model,
                                             [some_first_call, some_second_call]),
            _the_subject_is(some_key)
        ))


@pytest.mark.unit
def test_an_answer_sent_back_with_no_room_left_is_sent_back_whole() -> None:
    # Only what was read is ever withheld. An answer sent back is the loop's own
    # word to the model, lost if withheld, and "ask for less of it" is the wrong
    # thing to say in its place - so it goes whatever the room, and the bound
    # ends the run on the turn after.
    #
    # The room after the first turn is the bound, less that turn's cost spent,
    # less that turn's cost again as the next request resends it - so a bound of
    # two turns' cost leaves none.
    a_turn_worth_of_tokens = 1000
    some_first_call = "toolu_first"
    some_second_call = "toolu_second"
    investigation = an_investigation(
        a_model_that_says(
            _a_turn_answering_twice(some_first_call, some_second_call).model_copy(
                update={"input_tokens": a_turn_worth_of_tokens}
            ),
            a_turn_answering(an_explanation())
        ),
        budget=a_budget(tokens=2 * a_turn_worth_of_tokens)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_first_turn_was_answered_for(investigation.model,
                                             [some_first_call, some_second_call]),
            _what_the_model_saw_on_turn_avoids(investigation.model, turn=1,
                                               forbidden=THE_ANSWER_WITHHELD)
        ))


@pytest.mark.unit
def test_an_answer_given_twice_on_the_last_turn_is_taken_from_the_first_call() -> None:
    # Past the last turn there is no turn to send it back to, and a refusal
    # there throws away an investigation that read plenty - so the first is
    # taken, as the postmortem's reader takes it.
    some_first_key = "metrics.portName"
    some_second_key = "checkout.fallback"
    dont_care_first_call = "toolu_first"
    dont_care_second_call = "toolu_second"
    the_two_calls_it_makes = 2
    investigation = an_investigation(
        a_model_that_says(_a_turn_answering_twice(
            dont_care_first_call, dont_care_second_call,
            subjects=(some_first_key, some_second_key)
        )),
        budget=a_budget(tool_calls=the_two_calls_it_makes)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=1),
            _the_subject_is(some_first_key)
        ))


@pytest.mark.unit
def test_an_upstream_failure_naming_no_dependency_is_sent_back() -> None:
    # udf's both walk: the cause was a dependency outside the service, and the
    # answer named none. Whatever acts on it - an escalation, the owner it is
    # handed to - has nobody to act on, so it goes back while a turn remains,
    # asking for the dependency as the service register lists it.
    upstream = FailureMode.UPSTREAM_DEPENDENCY_FAILURE.value
    some_dependency = "io-pay"
    pointed_at_the_register = "as the service register lists it"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(failure_mode=upstream, subject=None)),
        a_turn_answering(an_explanation(failure_mode=upstream, subject=some_dependency))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=pointed_at_the_register),
            _the_subject_is(some_dependency)
        ))


@pytest.mark.unit
def test_two_upstream_failures_naming_no_dependency_are_each_sent_back() -> None:
    # Each told apart: one verb for both reads as one candidate, and the model
    # may name a dependency for only one of them.
    upstream = FailureMode.UPSTREAM_DEPENDENCY_FAILURE.value
    names_none = "blames an upstream dependency and names none"
    some_dependency, another_dependency = "io-pay", "io-pricing"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(failure_mode=upstream, subject=None),
                         an_explanation(failure_mode=upstream, subject=None)),
        a_turn_answering(an_explanation(failure_mode=upstream, subject=some_dependency),
                         an_explanation(failure_mode=upstream, subject=another_dependency))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=f"explanation 1 {names_none}"),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=f"explanation 2 {names_none}")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("naming_none", [None, "", " "], ids=["null", "empty", "blank"])
def test_a_failure_of_one_of_our_own_naming_no_service_is_sent_back(
        naming_none: str | None) -> None:
    # The service is what the restart is addressed to. Taken without one, the candidate
    # is refused for want of anything to do, and the incident goes to a person with the
    # mitigation in reach.
    some_dependency = "io-pricing"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(failure_mode=INTERNAL, faulting_service=naming_none)),
        a_turn_answering(an_explanation(failure_mode=INTERNAL, faulting_service=some_dependency))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(
                investigation.model, turn=1,
                mentions="the name the service register lists it under"
            ),
            _the_service_at_fault_is(some_dependency)
        ))


@pytest.mark.unit
def test_two_failures_of_our_own_naming_no_service_are_each_sent_back() -> None:
    names_none = "blames one of our own dependencies and names none"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(failure_mode=INTERNAL),
                         an_explanation(failure_mode=INTERNAL, faulting_service="io-pricing"),
                         an_explanation(failure_mode=INTERNAL)),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(
                investigation.model, turn=1,
                mentions=f"not taken: explanation 1 {names_none}; explanation 3 {names_none}."
            )
        ))


@pytest.mark.unit
def test_a_service_the_register_may_not_list_is_the_gate_s_to_refuse() -> None:
    # What is sent back is a service left out. Whether the one named is ours to touch is
    # asked where it would be touched.
    some_name_nobody_listed = "io-billing"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(failure_mode=INTERNAL,
                                        faulting_service=some_name_nobody_listed))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=1),
            _the_service_at_fault_is(some_name_nobody_listed)
        ))


@pytest.mark.unit
def test_an_answer_naming_no_explanation_is_sent_back() -> None:
    # "Never empty" was asked of the model and enforced by nothing: an answer
    # of no explanations ended the investigation with no candidate, and the
    # walk read the first of none. Finding no cause has a form of its own - one
    # explanation carrying no cause - so an empty answer goes back for it.
    some_flag = "new-checkout-flow"
    the_refusal_says = "named no explanation"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(),
        a_turn_answering(an_explanation(subject=some_flag))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=the_refusal_says),
            _the_subject_is(some_flag)
        ))


@pytest.mark.unit
def test_an_answer_naming_no_explanation_on_the_last_turn_ends_as_running_out() -> None:
    # Past the last turn there is no turn to send it back in, and an empty list
    # is nothing the walk can read: the investigation ends as one that ran out,
    # with the one candidate that says so.
    two_calls = 2
    the_candidate_says = "ran out of"
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            a_turn_answering()
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            the_only_candidate_says(the_candidate_says)
        ))


@pytest.mark.unit
def test_an_answer_naming_more_explanations_than_the_walk_tries_keeps_the_first() -> None:
    # The walk tries at most so many candidates, and how many steps it may take
    # is sized from that number: rounds offering more could run it out of steps
    # mid-incident, with production already changed. The model ranks its
    # explanations best first, so the ones kept are the first it named - and
    # the rest are never formed, so nothing reports a candidate the walk
    # cannot reach. Kept without asking the model again: the answer is a good
    # one, only longer than the walk can use.
    two_candidates = 2
    the_best_explanation = "the payments flag was switched on at 11:10"
    the_runner_up = "the 11:04 deploy changed the checkout path"
    one_too_many = "the cache was flushed at 11:12"
    published: list[IncidentEvent] = []
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(summary=the_best_explanation),
                         an_explanation(summary=the_runner_up),
                         an_explanation(summary=one_too_many))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(
            publisher=published.append,
            settings=some_investigation_settings(most_candidates=two_candidates)
        )) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=1),
            _the_candidates_say(the_best_explanation, the_runner_up),
            _the_candidates_published_were(published, the_best_explanation, the_runner_up)
        ))


@pytest.mark.unit
def test_an_unreadable_explanation_past_the_ones_kept_does_not_send_the_answer_back() -> None:
    # Cut before the answer is read, not after: an explanation the walk will
    # never try is no reason to ask the model again, and reading it first
    # would refuse the whole answer for it.
    two_candidates = 2
    some_confidence = 0.8
    the_best_explanation = "the payments flag was switched on at 11:10"
    the_runner_up = "the 11:04 deploy changed the checkout path"
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(an_explanation(summary=the_best_explanation),
                         an_explanation(summary=the_runner_up),
                         an_explanation(failure_mode=None, confidence=some_confidence))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(
            settings=some_investigation_settings(most_candidates=two_candidates)
        )) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=1),
            _the_candidates_say(the_best_explanation, the_runner_up)
        ))


@pytest.mark.unit
def test_an_upstream_failure_naming_none_on_the_last_turn_does_not_cost_the_answer() -> None:
    # Sent back there, an investigation that read plenty ends with nothing for
    # a dependency it did not name. Taken as it stands, as a loosely worded
    # subject is.
    upstream = FailureMode.UPSTREAM_DEPENDENCY_FAILURE.value
    two_calls = 2
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            a_turn_answering(an_explanation(failure_mode=upstream, subject=None))
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_subject_is(None)
        ))


@pytest.mark.unit
def test_a_failure_of_our_own_naming_none_on_the_last_turn_does_not_cost_the_answer() -> None:
    # As an upstream one is: what was read still names the kind of failure, and nothing
    # is restarted for it.
    two_calls = 2
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            a_turn_answering(an_explanation(failure_mode=INTERNAL))
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_service_at_fault_is(None)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    "a_turn_naming_no_cause",
    [
        lambda: a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
        a_turn_that_was_cut_short,
        a_turn_the_model_declined
    ],
    ids=["ran-out", "cut-short", "declined"]
)
def test_an_investigation_that_named_no_cause_still_carries_what_it_made_of_a_lead(
    a_turn_naming_no_cause: Callable[[], Turn | ModelDidNotAnswer]
) -> None:
    # Weighed against what was read, and what was read still comes back from
    # every ending. A weighing dropped because no cause was named is a person
    # told nothing about what they wrote, by a walk that did weigh it. Kept
    # here, where a last answer taken without one beside it drops an earlier
    # weighing, because no answer was taken here for it to disagree with.
    some_words = "some lead"
    some_reason = "the checkout flag moved at the onset"
    # Reached by the read alone, a weighing not being counted.
    one_call = 1
    investigation = an_investigation(
        a_model_that_says(
            a_turn_weighing("L1", Standing.SUPPORTED, reason=some_reason),
            a_turn_naming_no_cause()
        ),
        budget=a_budget(tool_calls=one_call)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(all_of(
            _no_cause_was_determined(),
            _the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, some_reason)])
        ))


@pytest.mark.unit
def test_a_turn_that_weighs_and_answers_together_is_answered() -> None:
    # The weighing is read before the answer, so a model that does both in
    # one turn has weighed every lead by the time its answer is looked at -
    # and refusing it would spend a turn on asking for what it already gave.
    some_words = "some lead"
    some_reason = "the checkout flag moved at the onset"
    some_answer = "the checkout flag was switched off at the onset"
    a_weighing = a_turn_weighing("L1", Standing.SUPPORTED, reason=some_reason,
                                 call_id="toolu_weighing")
    an_answer = a_turn_answering(an_explanation(summary=some_answer), call_id="toolu_answer")
    investigation = an_investigation(a_model_that_says(an_answer.model_copy(update={
        "tool_calls": [*a_weighing.tool_calls, *an_answer.tool_calls]
    })))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=1),
            _the_candidates_say(some_answer),
            _the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, some_reason)])
        ))


@pytest.mark.unit
def test_an_answer_after_a_lead_weighed_in_an_earlier_turn_is_refused_until_weighed_beside_it(
) -> None:
    # A weighing made a turn before the answer is one the answer can have
    # moved on from. A recorded walk weighed a lead "unverified" for pointing
    # at the other flag, ranked the lead's flag first one turn later, and the
    # person was told the reason it had dropped. Taken only beside the answer,
    # the two are one reading of what was read.
    some_words = "some lead"
    some_earlier_reason = "the stack trace points at the other flag"
    some_later_reason = "the renderer split matches the checkout flag exactly"
    some_early_weighing = "toolu_early_weighing"
    investigation = an_investigation(a_model_that_says(
        a_turn_weighing("L1", Standing.UNVERIFIED, reason=some_earlier_reason,
                        call_id=some_early_weighing),
        a_turn_answering(an_explanation()),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED, reason=some_later_reason),
                   a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=3),
            _the_reply_to(investigation.model, some_early_weighing,
                          mentions=THE_ASK_TO_WEIGH_AGAIN),
            _the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, some_later_reason)])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    "explanation",
    [an_explanation(subject="metrics port name"),
     an_explanation(failure_mode=None, confidence=0.8)],
    ids=["a-subject-of-more-than-one-name", "an-answer-that-could-not-be-read"]
)
def test_an_answer_sent_back_asks_for_the_lead_weighed_beside_it_to_be_weighed_again(
    explanation: dict[str, Any]
) -> None:
    # The weighing goes back with the answer it was made beside, so the model
    # is told as much where the answer is refused - rather than learning it
    # from a second refusal, at the price of a turn.
    investigation = an_investigation(a_model_that_says(
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(explanation),
                   named="toolu_sent_back"),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead()])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_reply_to(investigation.model, "toolu_sent_back_2",
                          mentions=THE_ASK_TO_WEIGH_AGAIN)
        ))


# A subject worded as a description rather than as one name, an upstream failure that
# names no dependency, and one of our own that names no service - each an answer refused
# on its own.
LOOSELY_WORDED = "metrics port name"
UPSTREAM = FailureMode.UPSTREAM_DEPENDENCY_FAILURE.value
INTERNAL = FailureMode.INTERNAL_DEPENDENCY_FAILURE.value
# The id the answer sent back is called with, so its reply can be found.
THE_ANSWER_SENT_BACK = "toolu_answer_sent_back"

# The refusals the model is sent back, whole and in its own words, restated
# rather than imported for the reason the bounds above are: these are what the
# model has to act on. The first goes back as it is; the others are told the
# answer is taken only with the lead weighed beside it.
THE_REFUSAL_FOR_A_LEAD_UNWEIGHED = (
    f"that answer was not taken: L1 not weighed in this turn. Call {WEIGH_TOOL} for "
    f"each in the same turn as {ANSWER_TOOL}."
)
THE_REFUSAL_FOR_A_LOOSE_SUBJECT = (
    f"that answer was not taken: explanation 1 names [{LOOSELY_WORDED}]. A subject is "
    f"the one key, flag, revision, service or path the explanation blames, as a single "
    f"name - or null. Call {ANSWER_TOOL} again. Send it again in the turn you weigh L1 in."
)
THE_REFUSAL_FOR_NO_DEPENDENCY_NAMED = (
    f"that answer was not taken: explanation 1 blames an upstream dependency and names "
    f"none. The subject of an upstream failure is the dependency that failed - its name "
    f"or its host as the service register lists it. Call {ANSWER_TOOL} again. Send it "
    f"again in the turn you weigh L1 in."
)
THE_REFUSAL_FOR_NO_SERVICE_NAMED = (
    f"that answer was not taken: explanation 1 blames one of our own dependencies and names "
    f"none. The faulting service of such a failure is the name the service register lists it "
    f"under. Call {ANSWER_TOOL} again. Send it again in the turn you weigh L1 in."
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("explanations", "weighed_beside", "refused_with"),
    [
        # Past a lead and loosely worded: the lead is what it is sent back for,
        # and as the lead's refusal - nothing more to weigh beside the next.
        ([an_explanation(subject=LOOSELY_WORDED)], False,
         THE_REFUSAL_FOR_A_LEAD_UNWEIGHED),
        # Its lead weighed, loosely worded, and blaming an upstream dependency it
        # does not name: the wording is what it is sent back for.
        ([an_explanation(subject=LOOSELY_WORDED),
          an_explanation(failure_mode=UPSTREAM, subject=None)], True,
         THE_REFUSAL_FOR_A_LOOSE_SUBJECT),
        ([an_explanation(failure_mode=UPSTREAM, subject=None),
          an_explanation(failure_mode=INTERNAL)], True,
         THE_REFUSAL_FOR_NO_DEPENDENCY_NAMED),
        ([an_explanation(failure_mode=INTERNAL)], True, THE_REFUSAL_FOR_NO_SERVICE_NAMED)
    ],
    ids=["a-lead-unweighed-and-a-loose-subject", "a-loose-subject-and-no-dependency-named",
         "no-dependency-named-and-no-service-named", "no-service-named"]
)
def test_an_answer_failing_more_than_one_check_is_sent_back_for_the_first(
    explanations: list[dict[str, Any]], *, weighed_beside: bool, refused_with: str
) -> None:
    # One refusal per answer, and which one is the model's next turn: a lead
    # unweighed first, then a subject worded loosely, then an upstream failure
    # naming no dependency, then one of our own naming no service. Each refusal is said
    # whole, so what is added to it
    # - the ask to weigh the lead beside the next answer, or nothing - is
    # pinned with it.
    investigation = an_investigation(a_model_that_says(
        _an_answer_sent_back_as(explanations, weighed_beside=weighed_beside),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead()])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_call_was_sent_back_with(investigation.model, THE_ANSWER_SENT_BACK,
                                         refused_with)
        ))


# What refused findings are counted as, and the check each refusal is counted under:
# names a chart is drawn by, so restated here rather than imported.
THE_FINDINGS = "findings"
GIVEN_MORE_THAN_ONCE = "given_more_than_once"
UNREADABLE = "unreadable"
NO_EXPLANATION = "no_explanation"
LEAD_UNWEIGHED = "lead_unweighed"
SUBJECT_NAMED_LOOSELY = "subject_named_loosely"
DEPENDENCY_UNNAMED = "dependency_unnamed"
FAULTING_SERVICE_UNNAMED = "faulting_service_unnamed"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("refused", "leads", "check"),
    [
        (lambda: _a_turn_of(a_turn_answering(an_explanation()),
                            a_turn_answering(an_explanation())), [], GIVEN_MORE_THAN_ONCE),
        (lambda: a_turn_answering(an_explanation(failure_mode=None, confidence=0.8)), [],
         UNREADABLE),
        (lambda: a_turn_answering(), [], NO_EXPLANATION),
        (lambda: a_turn_answering(an_explanation()), [a_lead()], LEAD_UNWEIGHED),
        (lambda: a_turn_answering(an_explanation(subject=LOOSELY_WORDED)), [],
         SUBJECT_NAMED_LOOSELY),
        (lambda: a_turn_answering(an_explanation(failure_mode=UPSTREAM, subject=None)), [],
         DEPENDENCY_UNNAMED),
        (lambda: a_turn_answering(an_explanation(failure_mode=INTERNAL)), [],
         FAULTING_SERVICE_UNNAMED)
    ],
    ids=["given-more-than-once", "unreadable", "no-explanation", "a-lead-unweighed",
         "a-loose-subject", "no-dependency-named", "no-service-named"]
)
def test_an_answer_sent_back_is_logged_and_counted_under_the_check_that_sent_it_back(
    refused: Callable[[], Turn],
    leads: list[ThreadMessage],
    check: str,
    caplog: pytest.LogCaptureFixture
) -> None:
    # Usually right the next time, so a check that refuses too often reads, in
    # any one investigation, as a check doing its work: only the count tells.
    rejected = _a_count_of_rejections()
    accepted = (_a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED),
                           a_turn_answering(an_explanation())) if leads
                else a_turn_answering(an_explanation()))
    investigation = an_investigation(a_model_that_says(refused(), accepted))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: leads, rejected=rejected)) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _the_rejections_counted_were(rejected, [check]),
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.WARNING,
                                  "investigation answer rejected", values={"check": check})
        ))


@pytest.mark.unit
def test_an_answer_nothing_sends_back_counts_no_rejection() -> None:
    rejected = _a_count_of_rejections()
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(rejected=rejected)) \
        .then(_the_rejections_counted_were(rejected, []))


@pytest.mark.unit
@pytest.mark.parametrize("last_answer", [
    lambda: a_turn_answering(),
    lambda: a_turn_answering(an_explanation(subject=LOOSELY_WORDED))
], ids=["ends-the-investigation", "taken-as-it-stands"])
def test_an_answer_on_the_last_turn_is_counted_as_no_rejection(
        last_answer: Callable[[], Turn]) -> None:
    # Nothing is sent back there, so no check has cost a turn.
    two_calls = 2
    rejected = _a_count_of_rejections()
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            last_answer()
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(rejected=rejected)) \
        .then(_the_rejections_counted_were(rejected, []))


def _a_count_of_rejections() -> Mock:
    rejected: Mock = create_autospec(CountsRejections, instance=True)

    return rejected


def _the_rejections_counted_were(rejected: Mock, checks: list[str]) -> Assertion[Findings]:
    """That the findings were counted refused once under each of these, in this
    order, and under nothing else."""
    def assertion(dont_care_findings: Findings) -> bool:
        expected = [call(THE_FINDINGS, [check]) for check in checks]

        if rejected.call_args_list != expected:
            raise AssertionError(
                f"Expected the rejections counted to be {expected}, "
                f"got {rejected.call_args_list}.")

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize(
    "explanation",
    [an_explanation(subject="metrics port name"),
     an_explanation(failure_mode=None, confidence=0.8)],
    ids=["a-subject-of-more-than-one-name", "an-answer-that-could-not-be-read"]
)
def test_a_weighing_beside_an_answer_sent_back_goes_back_with_it(
    explanation: dict[str, Any]
) -> None:
    # Made beside an answer that was not taken, it was a reading of that
    # answer - so the next answer, given alone, is refused until the lead is
    # weighed beside it.
    some_words = "some lead"
    investigation = an_investigation(a_model_that_says(
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(explanation)),
        a_turn_answering(an_explanation()),
        _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED), a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=3),
            _the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, A_REASON)])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    "explanation",
    [an_explanation(subject="metrics port name"),
     an_explanation(failure_mode=None, confidence=0.8)],
    ids=["a-subject-of-more-than-one-name", "an-answer-that-could-not-be-read"]
)
def test_an_answer_sent_back_in_an_investigation_nobody_told_anything_says_nothing_of_leads(
    explanation: dict[str, Any]
) -> None:
    # The refusal it always was: a sentence about weighing a lead nobody
    # wrote is a request that changed for nothing.
    investigation = an_investigation(a_model_that_says(
        a_turn_answering(explanation),
        a_turn_answering(an_explanation())
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _what_the_model_saw_on_turn_avoids(investigation.model, turn=1,
                                               forbidden=THE_ASK_TO_WEIGH_AGAIN)
        ))


@pytest.mark.unit
def test_a_lead_weighed_only_before_the_last_turn_goes_back_unweighed_with_the_answer() -> None:
    # The last turn has no turn after it to ask again in, so the answer is
    # taken - but not with a weighing it may have moved on from. The lead goes
    # back unweighed, as one written in time for the last turn does: a reason
    # nothing checked against the answer is worse, for the person told it,
    # than none.
    some_answer = "the checkout flag was switched off at the onset"
    two_calls = 2
    investigation = an_investigation(
        a_model_that_says(
            _a_turn_of(a_turn_weighing("L1", Standing.UNVERIFIED),
                       a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"})),
            a_turn_answering(an_explanation(summary=some_answer))
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead()])) \
        .then(all_of(
            _the_candidates_say(some_answer),
            _the_leads_were_weighed_as([])
        ))


@pytest.mark.unit
def test_an_answer_is_checked_however_many_leads_are_weighed_beside_it() -> None:
    # A read and an answer are two calls of the three, so a turn remains and the
    # answer is held to its checks. Counted with the weighings it would be past
    # the bound, and taken with a subject of more than one name - for no reason
    # but that people had written a lot.
    three_calls = 3
    some_leads = [a_lead(f"some lead {number}") for number in range(three_calls)]
    every_lead_weighed = [a_turn_weighing(f"L{number}", Standing.SUPPORTED)
                          for number, _lead in enumerate(some_leads, start=1)]
    some_answer = "the checkout flag was switched off at the onset"
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            _a_turn_of(*every_lead_weighed,
                       a_turn_answering(an_explanation(subject="metrics port name"))),
            _a_turn_of(*every_lead_weighed,
                       a_turn_answering(an_explanation(summary=some_answer)))
        ),
        budget=a_budget(tool_calls=three_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: some_leads)) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=3),
            _the_candidates_say(some_answer)
        ))


@pytest.mark.unit
def test_a_model_that_only_weighs_is_stopped_by_what_it_spends() -> None:
    # Not counting a weighing takes away the bound such a model would have
    # reached first, so the others have to hold it.
    some_token_bound = 1_000
    two_turns_reach_the_bound = some_token_bound // 2
    a_turn_that_only_weighs = a_turn_weighing("L1", Standing.UNVERIFIED).model_copy(
        update={"input_tokens": two_turns_reach_the_bound})
    investigation = an_investigation(
        a_model_that_says(a_turn_that_only_weighs, a_turn_that_only_weighs),
        budget=a_budget(tokens=some_token_bound)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead()])) \
        .then(all_of(
            _the_model_was_asked(investigation.model, times=2),
            _no_cause_was_determined(),
            _the_summary_mentions(THE_TOKEN_BOUND)
        ))


@pytest.mark.unit
def test_the_last_turn_of_an_investigation_shown_a_lead_asks_for_it_weighed_in_that_turn(
) -> None:
    # There is no turn after it to weigh in, so the warning that it is the last
    # says so - and a lead weighed beside that answer goes back weighed.
    some_words = "some lead"
    two_calls = 2
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            _a_turn_of(a_turn_weighing("L1", Standing.SUPPORTED),
                       a_turn_answering(an_explanation()))
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=lambda: [a_lead(some_words)])) \
        .then(all_of(
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=THE_LAST_TURN_WARNING),
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=THE_LAST_TURN_ASK_TO_WEIGH),
            _the_leads_were_weighed_as([(some_words, Standing.SUPPORTED, A_REASON)])
        ))


@pytest.mark.unit
def test_the_last_turn_of_an_investigation_nobody_told_anything_says_nothing_of_leads() -> None:
    # The same warning it always was: a sentence about leads nobody wrote is a
    # request that changed for nothing.
    two_calls = 2
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            a_turn_answering(an_explanation())
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(all_of(
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions=THE_LAST_TURN_WARNING),
            _what_the_model_saw_on_turn_avoids(investigation.model, turn=1,
                                               forbidden=THE_LAST_TURN_ASK_TO_WEIGH)
        ))


@pytest.mark.unit
def test_the_last_turn_warning_follows_the_results_as_a_notice_of_its_own() -> None:
    # Argus's own word to the model, not something a tool read: inside a
    # result it arrives where text from outside Argus does. Where the provider
    # puts it on the wire is the provider's to choose.
    two_calls = 2
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
            a_turn_answering(an_explanation())
        ),
        budget=a_budget(tool_calls=two_calls)
    )

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate()) \
        .then(_told_after_the_results_on_turn(investigation.model, turn=1,
                                              notice_saying=THE_LAST_TURN_WARNING))


@pytest.mark.unit
def test_a_lead_written_mid_investigation_is_labelled_on_from_those_shown_before() -> None:
    # The model already holds L1. A lead written since is L2, so a weighing of
    # "L1" can only ever mean the lead the model was first shown.
    some_later_message_ts = "1760000200.000300"
    a_lead_shown_first = a_lead("the kuki flag was flipped at noon")
    a_later_lead = a_lead("the buki deploy went out at noon too", ts=some_later_message_ts)
    investigation = an_investigation(a_model_that_says(
        a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: "2026-08-20T10:30:00Z"}),
        _a_turn_of(a_turn_weighing("L1", Standing.UNVERIFIED),
                   a_turn_weighing("L2", Standing.SUPPORTED),
                   a_turn_answering(an_explanation()))
    ))

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(lambda: investigation.investigate(leads=_a_thread_holding(
            [a_lead_shown_first], then=[a_lead_shown_first, a_later_lead]
        ))) \
        .then(all_of(
            _what_the_model_saw_on_turn(investigation.model, turn=1,
                                        mentions="L2, written at"),
            _the_leads_were_weighed_as([(a_lead_shown_first.text, Standing.UNVERIFIED, A_REASON),
                                        (a_later_lead.text, Standing.SUPPORTED, A_REASON)])
        ))


def _a_turn_of(*turns: Turn, named: str = "toolu") -> Turn:
    """One turn making every call these turns make, in their order - the model
    doing several things at once, as it does when it weighs a lead beside its
    answer. Each call gets an id of its own, as the API gives them: `named`
    and its place in the turn, so a test can find what one was answered with."""
    calls = [call for turn in turns for call in turn.tool_calls]

    return Turn(text="",
                tool_calls=[call.model_copy(update={"id": f"{named}_{number}"})
                            for number, call in enumerate(calls, start=1)],
                input_tokens=sum(turn.input_tokens for turn in turns),
                output_tokens=sum(turn.output_tokens for turn in turns))


def _the_reply_to(model: Mock, call_id: str, mentions: str) -> Assertion[Findings]:
    """What the loop answered one call with, found by its id wherever in the
    conversation it came back - not by turn, since every turn's arguments are
    the one transcript the loop goes on appending to."""
    def assertion(dont_care_findings: Findings) -> bool:
        transcript = model.call_args_list[-1].args[0]
        replies = [result for exchange in transcript if isinstance(exchange, ToolResults)
                   for result in exchange.results if result.call_id == call_id]

        if len(replies) != 1 or mentions.lower() not in replies[0].content.lower():
            raise AssertionError(
                f"Expected the call [{call_id}] to be answered once, saying [{mentions}], "
                f"and it was answered {replies}."
            )

        return True

    return assertion


def _an_answer_sent_back_as(explanations: list[dict[str, Any]], *, weighed_beside: bool) -> Turn:
    """A turn answering with `explanations` under `THE_ANSWER_SENT_BACK`, with
    the one lead weighed beside it where `weighed_beside` says so."""
    answering = a_turn_answering(*explanations, call_id=THE_ANSWER_SENT_BACK)

    if not weighed_beside:
        return answering

    weighing = a_turn_weighing("L1", Standing.SUPPORTED, call_id="toolu_weighing")

    return answering.model_copy(update={
        "tool_calls": [*weighing.tool_calls, *answering.tool_calls]
    })


def _the_call_was_sent_back_with(model: Mock, call_id: str, expected: str) -> Assertion[Findings]:
    """What the loop sent one call back with, whole - found by its id as
    `_the_reply_to` finds it - and marked as failed: what tells a model a result
    is something to recover from, not evidence about the incident."""
    def assertion(dont_care_findings: Findings) -> bool:
        transcript = model.call_args_list[-1].args[0]
        replies = [(result.content, result.failed) for exchange in transcript
                   if isinstance(exchange, ToolResults)
                   for result in exchange.results if result.call_id == call_id]

        if replies != [(expected, True)]:
            raise AssertionError(
                f"Expected the call [{call_id}] to be sent back once, failed, with "
                f"[{expected}], and it was answered {replies} (what it said, failed)."
            )

        return True

    return assertion


def _told_after_the_results_on_turn(model: Mock,
                                    turn: int,
                                    notice_saying: str) -> Assertion[Findings]:
    """The transcript by the model's `turn`th turn holds a notice saying
    `notice_saying` straight after a turn's results, and no result says it.

    Found rather than read off the end: the loop keeps adding to the one
    transcript it asked with, so by the time this reads it, the model's own
    answer follows the notice."""
    def assertion(dont_care_findings: Findings) -> bool:
        transcript = list(_the_transcript_of(model, turn))
        after_the_results = [
            exchange for before, exchange in zip(transcript, transcript[1:], strict=False)
            if isinstance(before, ToolResults) and isinstance(exchange, Notice)
            and notice_saying.lower() in exchange.text.lower()
        ]
        in_a_result = [result.content
                       for exchange in transcript if isinstance(exchange, ToolResults)
                       for result in exchange.results
                       if notice_saying.lower() in result.content.lower()]

        if not after_the_results or in_a_result:
            raise AssertionError(
                f"Expected the model told [{notice_saying}] by its turn {turn} in a notice "
                f"straight after the results and in none of them; the notices after results "
                f"saying it were {after_the_results}, and the results saying it {in_a_result}."
            )

        return True

    return assertion


def _what_the_model_saw_on_turn_avoids(model: Mock,
                                       turn: int,
                                       forbidden: str) -> Assertion[Findings]:
    """The counterpart to `_what_the_model_saw_on_turn`: words nothing in the
    transcript by the model's `turn`th turn may say."""
    def assertion(dont_care_findings: Findings) -> bool:
        seen = str(_the_transcript_of(model, turn))
        if forbidden.lower() in seen.lower():
            raise AssertionError(
                f"Expected the model not to have been told [{forbidden}] by its turn {turn}, "
                f"and it was shown [{seen}]."
            )

        return True

    return assertion


def _leads_arriving_after(asks: int,
                          leads: list[ThreadMessage]) -> Callable[[], list[ThreadMessage]]:
    """A thread nobody has written in for its first `asks` questions, and that
    holds these leads from then on."""
    asked = 0

    def leads_so_far() -> list[ThreadMessage]:
        nonlocal asked
        asked += 1

        return leads if asked > asks else []

    return leads_so_far


def _a_thread_holding(at_first: list[ThreadMessage],
                      then: list[ThreadMessage]) -> Callable[[], list[ThreadMessage]]:
    """A thread holding `at_first` when the investigation starts, and `then`
    every time it is asked after that."""
    asked = 0

    def leads_so_far() -> list[ThreadMessage]:
        nonlocal asked
        asked += 1

        return at_first if asked == 1 else then

    return leads_so_far


def _the_model_was_offered_on_turn(model: Mock,
                                   turn: int,
                                   tool: str,
                                   *, expected: bool) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        if len(model.call_args_list) <= turn:
            raise AssertionError(
                f"Expected the model to have been asked at least {turn + 1} time(s), "
                f"and it was asked {len(model.call_args_list)}."
            )

        offered = [definition.name for definition in model.call_args_list[turn].args[1]]

        if (tool in offered) != expected:
            raise AssertionError(
                f"Expected [{tool}] {'' if expected else 'not '}offered on turn {turn}, "
                f"and it was offered {offered}."
            )

        return True

    return assertion


def _the_read_tier_was_asked_once_for(read_tier_tools: Mock,
                                      held: Mapping[str, Collection[str]]
                                      ) -> Assertion[Findings]:
    """That it was asked one time, for exactly the tools `held` names - in its
    order, which is the order the model meets them in - each with the arguments it
    fills in."""
    def assertion(dont_care_findings: Findings) -> bool:
        asked_for = [list(asked.args[0].items()) for asked in read_tier_tools.call_args_list]

        if asked_for != [list(held.items())]:
            raise AssertionError(
                f"Expected the read tier asked once, for {list(held.items())}, and it was "
                f"asked {len(asked_for)} time(s), for {asked_for}."
            )

        return True

    return assertion


def _the_model_was_shown_once(model: Mock, words: str) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        shown = str(model.call_args_list[-1].args[0]).count(words)

        if shown != 1:
            raise AssertionError(
                f"Expected the model shown [{words}] once, and it was shown it {shown} times."
            )

        return True

    return assertion


def _the_leads_were_weighed_as(
        expected: list[tuple[str, Standing, str]]) -> Assertion[Findings]:
    """Each lead's words, its standing and why - in the order written."""
    def assertion(findings: Findings) -> bool:
        weighed = [(lead.text, lead.weighing.standing, lead.weighing.reason)
                   for lead in findings.leads_weighed if lead.weighing is not None]

        if weighed != expected or len(weighed) != len(findings.leads_weighed):
            raise AssertionError(
                f"Expected the leads weighed as {expected}, got {findings.leads_weighed}."
            )

        return True

    return assertion


def _the_placement_was_read_for(reader: Mock, service: str) -> Assertion[Findings]:
    """Once, about this service.

    Compared against `call_args` rather than through `assert_called_once_with`,
    which does not survive a spec built from a `Protocol`.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        if reader.call_count != 1 or reader.call_args != call(service):
            raise AssertionError(
                f"Expected the placement of [{service}] to be read once, and it "
                f"was read {reader.call_count} time(s), as {reader.call_args_list}."
            )

        return True

    return assertion


def _the_opening_was_written_from(opening: Mock,
                                  /,
                                  *args: object,
                                  **kwargs: object) -> Assertion[Findings]:
    """Once, from exactly these values, handed as the loop hands them - each one
    that differs named, so a lost handing says which it was.

    Compared against `call_args` for `_the_placement_was_read_for`'s reason.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        if opening.call_count != 1:
            raise AssertionError(
                f"Expected the opening message written once, and it was written "
                f"[{opening.call_count}] times."
            )

        handed = opening.call_args
        wrong = [
            f"argument [{position}]: expected [{want!r}], handed [{got!r}]"
            for position, (want, got) in enumerate(zip(args, handed.args, strict=False))
            if want != got
        ] + [
            f"[{name}]: expected [{kwargs.get(name)!r}], handed [{handed.kwargs.get(name)!r}]"
            for name in sorted(kwargs.keys() | handed.kwargs.keys())
            if kwargs.get(name) != handed.kwargs.get(name)
        ]
        if len(args) != len(handed.args):
            wrong.append(f"expected [{len(args)}] arguments by position, handed "
                         f"[{len(handed.args)}]")

        if wrong:
            raise AssertionError(
                "Expected the opening message written from what the loop measured and "
                "was handed, and it was not: " + "; ".join(wrong) + "."
            )

        return True

    return assertion


def _the_opening_line_naming(model: Mock,
                             pod: str,
                             *,
                             mentions: tuple[str, ...],
                             avoids: tuple[str, ...] = ()) -> Assertion[Findings]:
    """The one line of the opening message about this pod, and what it says.

    A line rather than the message, because a mark said anywhere in the message
    passes a check of the whole whichever pod it was put on.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        opening = _the_transcript_of(model, turn=0)[0]
        if not isinstance(opening, Ask):
            raise AssertionError(f"Expected the conversation to open with an ask, got [{opening}].")

        lines = [line for line in opening.text.splitlines() if pod in line]
        if len(lines) != 1:
            raise AssertionError(
                f"Expected one line of the opening message to name [{pod}], got {lines}."
            )

        missing = [mention for mention in mentions if mention not in lines[0]]
        present = [avoided for avoided in avoids if avoided in lines[0]]
        if missing or present:
            raise AssertionError(
                f"Expected the line naming [{pod}] to say {list(mentions)} and none "
                f"of {list(avoids)}, got [{lines[0]}]."
            )

        return True

    return assertion


def _the_brief_mentions(*expected: str) -> Assertion[str]:
    def assertion(brief: str) -> bool:
        missing = [mention for mention in expected if mention not in brief]
        if missing:
            raise AssertionError(f"Expected the brief to mention {missing}, and it does not.")

        return True

    return assertion


def _the_findings_carry_the_placement(
    expected: RecordedPlacement | None
) -> Assertion[Findings]:
    def assertion(findings: Findings) -> bool:
        if findings.placement != expected:
            raise AssertionError(
                f"Expected the findings to carry the placement {expected!r}, got "
                f"{findings.placement!r}."
            )

        return True

    return assertion


def _the_metrics_were_read(reader: Mock, times: int) -> Assertion[Findings]:
    """How many times the loop read the metrics before going on."""
    def assertion(dont_care_findings: Findings) -> bool:
        if reader.call_count != times:
            raise AssertionError(
                f"Expected the metrics to be read {times} time(s), and they were "
                f"read {reader.call_count}."
            )

        return True

    return assertion


def _failing_after(reader: Mock, time: TimePassing, *, seconds: float) -> None:
    """The metrics, every read of which hangs for `seconds` and then fails."""
    def fails(**dont_care_asked: object) -> NoReturn:
        time.passes(seconds)
        raise ChannelFailed("timed out")

    reader.side_effect = fails


def _went_unanswered_because(published: list[IncidentEvent],
                             expected: list[str]) -> Assertion[Findings]:
    """Why each read said to have gone unanswered did, in order."""
    def assertion(dont_care_findings: Findings) -> bool:
        said = [event.because for event in published if isinstance(event, RetrievalUnanswered)]

        if said != expected:
            raise AssertionError(
                f"Expected reads to go unanswered because {expected}, got {said}."
            )

        return True

    return assertion


def _was_warned(caplog: pytest.LogCaptureFixture,
                message: str,
                *,
                failure: type[Exception],
                times: int) -> Assertion[Findings]:
    """How many warnings said `message`, each with a failure of the kind named."""
    def assertion(dont_care_findings: Findings) -> bool:
        warned = [record.exc_info[1] if record.exc_info else None for record in caplog.records
                  if record.name == THE_INVESTIGATION and record.levelno == logging.WARNING
                  and record.getMessage() == message]

        if len(warned) != times or not all(isinstance(each, failure) for each in warned):
            raise AssertionError(
                f"Expected [{message}] warned {times} time(s), each with a "
                f"[{failure.__name__}], got {warned}."
            )

        return True

    return assertion


def _waited(waited: list[float], expected: list[float]) -> Assertion[Findings]:
    """Every wait the loop took, in seconds, in order."""
    def assertion(dont_care_findings: Findings) -> bool:
        if waited != expected:
            raise AssertionError(
                f"Expected the loop to wait {expected} seconds, and it waited {waited}."
            )

        return True

    return assertion


def _the_metrics_were_first_read_for(reader: Mock,
                                     alert_time: datetime,
                                     rule: str) -> Assertion[Findings]:
    """The loop's own read, before the model's first turn, and what it asked for."""
    def assertion(dont_care_findings: Findings) -> bool:
        first = reader.call_args_list[0] if reader.call_args_list else None
        if first is None or (first.kwargs["alert_time"], first.kwargs["rule"]) != (alert_time,
                                                                                   rule):
            raise AssertionError(
                f"Expected the metrics to be read first anchored on [{alert_time}] "
                f"for the rule [{rule}], and the first read was {first}."
            )

        return True

    return assertion


def _every_read_was_of(reader: Mock, service: str, times: int) -> Assertion[Findings]:
    """How many times the metrics were read, and that each read was of `service`."""
    def assertion(dont_care_findings: Findings) -> bool:
        asked = [read.kwargs["service"] for read in reader.call_args_list]

        if asked != [service] * times:
            raise AssertionError(
                f"Expected [{times}] reads of the metrics of [{service}], got {asked}."
            )

        return True

    return assertion


def _the_minutes_since_the_onset_are(expected: MinutesSinceTheOnset) -> Assertion[Findings]:
    """What the findings report of the incident's own minutes.

    The gate decides confirmability on this and cannot work it out: it holds the
    onset and never the window. So the investigation has to say, and what it says
    is a property of the evidence rather than a judgement about it - a window with
    readings from the onset on, a window with none, or a window nobody could read.
    """
    def assertion(findings: Findings) -> bool:
        if findings.minutes_since_the_onset is not expected:
            raise AssertionError(
                f"Expected the findings to report the incident's minutes as "
                f"[{expected}], and they report them as "
                f"[{findings.minutes_since_the_onset}] - so the gate decides whether "
                f"anything could confirm an action on the wrong fact."
            )

        return True

    return assertion


def _the_candidates_say(*summaries: str) -> Assertion[Findings]:
    """Every explanation the model offered, in the order it offered them."""
    def assertion(findings: Findings) -> bool:
        said = [candidate.summary for candidate in findings.candidates]
        if said != list(summaries):
            raise AssertionError(f"Expected the candidates {list(summaries)}, got {said}.")

        return True

    return assertion


def _every_candidate_belongs_to(incident_id: str) -> Assertion[Findings]:
    """A hypothesis is joined to its incident here, not by the model."""
    def assertion(findings: Findings) -> bool:
        stray = [
            candidate.incident_id
            for candidate in findings.candidates
            if candidate.incident_id != incident_id
        ]
        if stray:
            raise AssertionError(f"Expected every candidate to belong to [{incident_id}], "
                                 f"but some belonged to {stray}.")

        return True

    return assertion


def _nothing_was_disproven() -> Assertion[Findings]:
    """That no disproof was reported, whatever else the investigation concluded."""
    def assertion(findings: Findings) -> bool:
        if findings.disproof is not None:
            raise AssertionError(
                f"Expected no disproof, and the alarm was reported disproven over "
                f"{findings.disproof.signals_judged} - a window says nothing "
                f"about an alarm whose subject no series carries."
            )

        return True

    return assertion


def _wanted_for_one_turn() -> Callable[[], bool]:
    """A walk somebody stopped while its first turn was being answered."""
    asked: list[bool] = []

    def still_wanted() -> bool:
        wanted = not asked
        asked.append(wanted)
        return wanted

    return still_wanted


def _it_stopped() -> Assertion[Findings]:
    """Reported as stopped, rather than as an investigation that found nothing."""
    def assertion(findings: Findings) -> bool:
        if not findings.stopped:
            raise AssertionError(
                "Expected an investigation nobody wanted any more to say it "
                "stopped, and it did not."
            )

        return True

    return assertion


def _no_cause_was_determined() -> Assertion[Findings]:
    """The honest outcome: one candidate, carrying no cause and no confidence."""
    def assertion(findings: Findings) -> bool:
        named = [
            candidate.summary
            for candidate in findings.candidates
            if candidate.failure_mode is not None
        ]
        if named:
            raise AssertionError(f"Expected no cause to be determined, but got {named}.")

        return True

    return assertion


def _the_first_of_them(holds: Assertion[Findings]) -> Assertion[tuple[Findings, Findings]]:
    return lambda concluded: holds(concluded[0])


def _the_second_of_them(holds: Assertion[Findings]) -> Assertion[tuple[Findings, Findings]]:
    return lambda concluded: holds(concluded[1])


def _the_summary_mentions(*expected: str) -> Assertion[Findings]:
    """Which bound was reached. "I ran out of time" and "I read everything I
    was allowed to and still could not tell" call for different next steps."""
    def assertion(findings: Findings) -> bool:
        summary = findings.candidates[0].summary.lower()
        missing = [mention for mention in expected if mention.lower() not in summary]
        if missing:
            raise AssertionError(f"Expected the summary to mention {missing}, got [{summary}].")

        return True

    return assertion


def _each_turn_was_given(model: Mock, withins: list[float | None]) -> Assertion[object]:
    """How long each call to the model was given, in order."""
    def assertion(_: object) -> bool:
        given = [asked.kwargs.get("within") for asked in model.call_args_list]
        if given != withins:
            raise AssertionError(f"Expected the turns given {withins} seconds, got {given}.")

        return True

    return assertion


def _the_summary_avoids(*forbidden: str) -> Assertion[Findings]:
    """What an escalation must not blame.

    The counterpart to the assertion above, and needed because the failure it
    guards reads perfectly well. An outcome reported through the
    out-of-budget sentence when no bound was reached tells a human the
    investigation was too expensive, which is a different incident from the
    one they have - and it arrives with the bound's own name missing from the
    middle of the sentence, where nothing thinks to look.
    """
    def assertion(findings: Findings) -> bool:
        summary = findings.candidates[0].summary.lower()
        blamed = [mention for mention in forbidden if mention.lower() in summary]
        if blamed:
            raise AssertionError(f"Expected the summary not to blame {blamed}, got [{summary}].")

        return True

    return assertion


def _the_channel_was_read(reader: Mock, times: int) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        if reader.call_count != times:
            raise AssertionError(
                f"Expected the channel to be read {times} time(s), "
                f"and it was read {reader.call_count}."
            )

        return True

    return assertion


def _the_channel_was_read_up_to(reader: Mock, moment: datetime) -> Assertion[Findings]:
    """That the window a channel was asked for ends where the onset is.

    The end rather than the start, because that is the bound the onset sets: a
    change made after the incident began did not cause it. Asserted about the
    call the fetcher actually received, since what the model asked for and what
    the window was defaulted to are two different things and only one of them
    reaches the source.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        if not reader.called:
            raise AssertionError("Expected the channel to have been read at all.")

        dont_care_service, window = reader.call_args.args

        if window.end != moment:
            raise AssertionError(
                f"Expected the channel to be read up to [{moment}], and it was "
                f"read up to [{window.end}]."
            )

        return True

    return assertion


def _the_channel_was_never_read(reader: Mock) -> Assertion[Findings]:
    """A channel the model did not ask for must not have been read on its
    behalf - reading it anyway is the schedule this replaces, under a new
    name."""
    def assertion(dont_care_findings: Findings) -> bool:
        if reader.called:
            raise AssertionError(
                f"Expected the channel never to be read, and it was read "
                f"{reader.call_count} time(s), for {reader.call_args_list}."
            )

        return True

    return assertion


def _the_windows_read_started_at(reader: Mock, *starts: str) -> Assertion[Findings]:
    """The windows the model asked the log channel for, in the order it asked
    for them - by name, as the channel is asked."""
    def assertion(dont_care_findings: Findings) -> bool:
        asked_for = [to_iso(call.kwargs["window"].start) for call in reader.call_args_list]
        if asked_for != list(starts):
            raise AssertionError(
                f"Expected the windows to start at {list(starts)}, got {asked_for}."
            )

        return True

    return assertion


def _the_channels_read_were(*channels: RetrievalChannel) -> Assertion[Findings]:
    """What the investigation reports having read, for the next round's sake."""
    def assertion(findings: Findings) -> bool:
        read = [reading.channel for reading in findings.already_read]
        if read != list(channels):
            raise AssertionError(f"Expected {list(channels)} to have been read, got {read}.")

        return True

    return assertion


def _the_model_was_never_asked(model: Mock) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        if model.called:
            raise AssertionError(
                f"Expected the model not to be asked, and it was asked {model.call_count} time(s)."
            )

        return True

    return assertion


def _the_model_was_asked(model: Mock, times: int) -> Assertion[Findings]:
    """How many turns the loop actually bought.

    The count is the assertion where a turn came back unusable: whether the
    loop asked again is the whole difference between a retry it was allowed
    and one it was not.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        if model.call_count != times:
            raise AssertionError(
                f"Expected the model to be asked {times} time(s), "
                f"and it was asked {model.call_count}."
            )

        return True

    return assertion


def _what_was_asked_first_mentions(model: Mock, *expected: str) -> Assertion[Findings]:
    """The opening message - the one thing Argus writes as prose."""
    def assertion(dont_care_findings: Findings) -> bool:
        opening = _the_transcript_of(model, turn=0)[0]
        if not isinstance(opening, Ask):
            raise AssertionError(f"Expected the conversation to open with an ask, got [{opening}].")

        missing = [mention for mention in expected if mention not in opening.text]
        if missing:
            raise AssertionError(
                f"Expected the opening message to mention {missing}, got [{opening.text}]."
            )

        return True

    return assertion


def _what_was_asked_first_avoids(model: Mock, *forbidden: str) -> Assertion[Findings]:
    """Words the opening message must not put in front of the model.

    The counterpart to the assertion above, and needed because the failure it
    guards is a sentence that reads perfectly well: an attempt described in the
    vocabulary of a different kind of action is not missing, it is wrong, and
    the model reasons about the action it was told about.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        opening = _the_transcript_of(model, turn=0)[0]
        if not isinstance(opening, Ask):
            raise AssertionError(f"Expected the conversation to open with an ask, got [{opening}].")

        said = [mention for mention in forbidden if mention in opening.text]
        if said:
            raise AssertionError(
                f"Expected the opening message not to say {said}, got [{opening.text}]."
            )

        return True

    return assertion


def _nothing_the_model_was_shown_names(model: Mock,
                                       *forbidden: str) -> Assertion[Findings]:
    """Words that must appear nowhere in the conversation.

    Every turn rather than the opening one, and the whole exchange rather than
    the `Ask` within it. What is claimed is that an address never reaches the
    model at all; the opening message is only where it would reach it first,
    and a tool result or a later ask carrying one is the same leak while
    satisfying a check on turn zero.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        shown = "\n".join(
            repr(exchange)
            for turn in range(len(model.call_args_list))
            for exchange in _the_transcript_of(model, turn)
        )
        said = [word for word in forbidden if word in shown]

        if said:
            raise AssertionError(f"Expected {said} nowhere within [{shown}].")

        return True

    return assertion


def _what_the_model_saw_on_turn(model: Mock, turn: int, mentions: str) -> Assertion[Findings]:
    """Everything in the transcript by the model's `turn`th turn - the tool
    results included, which is where a warning about the budget travels."""
    def assertion(dont_care_findings: Findings) -> bool:
        seen = str(_the_transcript_of(model, turn))
        if mentions.lower() not in seen.lower():
            raise AssertionError(
                f"Expected the model to have been told [{mentions}] by its turn {turn}, "
                f"and it was shown [{seen}]."
            )

        return True

    return assertion


def _the_transcript_of(model: Mock, turn: int) -> Any:
    if len(model.call_args_list) <= turn:
        raise AssertionError(
            f"Expected the model to have been asked at least {turn + 1} time(s), "
            f"and it was asked {len(model.call_args_list)}."
        )

    return model.call_args_list[turn].args[0]


def _the_evidence_is(*cited: Evidence) -> Assertion[Findings]:
    """What the first candidate rests on, claim and instant alike.

    The whole value rather than its instant: a translation that carried the
    moment and dropped the sentence would satisfy a check on the moment alone.
    """
    def assertion(findings: Findings) -> bool:
        rested_on = findings.candidates[0].supporting_evidence

        if rested_on != list(cited):
            raise AssertionError(f"Expected the evidence {list(cited)}, got {rested_on}.")

        return True

    return assertion


def _a_turn_answering_twice(first_call: str,
                            second_call: str,
                            subjects: tuple[str | None, str | None] = (None, None)) -> Turn:
    """One turn that called the answer tool twice, each call carrying an answer
    blaming its own subject."""
    first_subject, second_subject = subjects
    first = a_turn_answering(an_explanation(subject=first_subject), call_id=first_call)
    second = a_turn_answering(an_explanation(subject=second_subject), call_id=second_call)

    return first.model_copy(update={"tool_calls": [*first.tool_calls, *second.tool_calls]})


def _the_first_turn_was_answered_for(model: Mock, call_ids: list[str]) -> Assertion[Findings]:
    """That the reply to the model's first turn holds a result for each of its
    calls, in order - a call left without one is a request the API refuses."""
    def assertion(dont_care_findings: Findings) -> bool:
        transcript = _the_transcript_of(model, turn=1)
        replies = [exchange for exchange in transcript if isinstance(exchange, ToolResults)]

        if not replies:
            raise AssertionError(
                f"Expected a reply to the model's first turn, and it was shown [{transcript}]."
            )

        answered = [result.call_id for result in replies[0].results]

        if answered != call_ids:
            raise AssertionError(
                f"Expected results for the calls {call_ids}, got results for {answered}."
            )

        return True

    return assertion


def _the_service_at_fault_is(expected: str | None) -> Assertion[Findings]:
    """The service the first candidate says the fault is in."""
    def assertion(findings: Findings) -> bool:
        named = findings.candidates[0].faulting_service

        if named != expected:
            raise AssertionError(f"Expected the service at fault to be [{expected}], got "
                                 f"[{named}].")

        return True

    return assertion


def _the_subject_is(expected: str | None) -> Assertion[Findings]:
    """The specific thing the first candidate blamed."""
    def assertion(findings: Findings) -> bool:
        blamed = findings.candidates[0].subject

        if blamed != expected:
            raise AssertionError(f"Expected the subject [{expected}], got [{blamed}].")

        return True

    return assertion


def _the_transition_is(from_state: str | None, to_state: str | None) -> Assertion[Findings]:
    """The two ends of the change the first candidate blamed.

    Both at once, because half a transition is the failure worth catching: a
    translation carrying one end and dropping the other would satisfy a check
    on either one alone.
    """
    def assertion(findings: Findings) -> bool:
        blamed = findings.candidates[0]
        moved = (blamed.from_state, blamed.to_state)

        if moved != (from_state, to_state):
            raise AssertionError(
                f"Expected the transition {(from_state, to_state)}, got {moved}."
            )

        return True

    return assertion


# ---- from test_investigator_publishing.py ----

# The investigation, narrated as it happens.
#
# Control flow is the model's now, so two runs of one incident can read
# different evidence - which makes a bug reproduce intermittently and the
# transcript the only way to see why. That is what raises narration here from
# principle to necessity: an account naming every window asked for, in order, is
# what an investigation can be reconstructed from afterwards.
#
# The other half is what was *not* read. A channel nobody asked for and a
# channel that came back empty leave the same silence behind and mean opposite
# things, so the investigation says which channels it never asked.


@pytest.mark.unit
def test_each_retrieval_is_published_with_the_window_it_asked_for() -> None:
    # In order, and naming the windows the model chose rather than any the
    # loop would have chosen for it. This is the record a rerun that read
    # something different is compared against.
    some_window_start = "2026-08-20T10:30:00Z"
    some_window_end = "2026-08-20T11:00:00Z"
    an_earlier_window_start = "2026-08-20T09:30:00Z"
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: some_window_start,
                                       WINDOW_END_ARG: some_window_end}),
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: an_earlier_window_start,
                                       WINDOW_END_ARG: some_window_end}),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_windows_asked_about_were(
                published,
                RetrievalChannel.LOGS,
                (some_window_start, some_window_end),
                (an_earlier_window_start, some_window_end)
            )
        )


@pytest.mark.unit
def test_what_a_retrieval_returned_is_published_with_it() -> None:
    # The lines themselves, not a reference to fetch them again: the log store
    # moves on, and a page that re-asked would show what the service says now
    # rather than what Argus read.
    some_entries = [
        DatedEntry(at=datetime(2026, 8, 20, 11, minute, tzinfo=UTC), text="ERROR checkout failed")
        for minute in (2, 3)
    ]
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(investigation.logs_showed(some_entries))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_entries_published_were(published, some_entries)
        )


@pytest.mark.unit
def test_the_metrics_the_loop_read_itself_are_published() -> None:
    # The one retrieval the model did not choose. It still belongs in the
    # account: the onset every window is anchored on was measured from these
    # minutes, and a reader who cannot see them cannot check it.
    some_metrics = a_window_that_starts_calm()
    published: list[IncidentEvent] = []
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(some_metrics))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_buckets_published_were(published, some_metrics)
        )


@pytest.mark.unit
def test_a_first_round_carries_the_onset_it_measured_and_how_it_knows() -> None:
    # What a later round is handed, so both halves travel: the minute, and how it
    # was established - the model is told a different thing in each grade. The
    # judgement is `test_onset.py`'s; that the loop puts it on the findings it
    # returns is this.
    a_window = a_window_that_starts_calm()
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _the_findings_carry_the_onset(EstablishedOnset(
                minute=parse_iso(the_onset_of(a_window)), how_known=HowTheMinuteIsKnown.MEASURED
            ))
        )


@pytest.mark.unit
def test_a_later_round_works_from_the_onset_an_earlier_round_established() -> None:
    # An incident has one beginning. A later round reads a window Argus has since
    # acted on, and a departure found there is what followed the action - a flap
    # after a revert - rather than a better reading of when the incident began.
    some_metrics = a_window_that_starts_calm()
    earlier_onset = EstablishedOnset(
        minute=some_metrics[0].bucket_id, how_known=HowTheMinuteIsKnown.MEASURED
    )
    a_pair_of_pods = a_pair_of_pods_either_side_of(to_iso(earlier_onset.minute))
    published: list[IncidentEvent] = []
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(some_metrics)),
            calling(investigation.the_platform_placed(a_pair_of_pods))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append,
                                              established_onset=earlier_onset)
        ) \
        .then(all_of(
            _the_placement_published_was(published, RecordedPlacement(
                onset=earlier_onset.minute, pods=tuple(a_pair_of_pods)
            )),
            _no_onset_was_published(published),
            _the_findings_carry_the_onset(earlier_onset)
        ))


@pytest.mark.unit
def test_a_later_round_is_told_how_the_earlier_round_knew_its_onset() -> None:
    # The grade travels with the minute. Re-derived from the later window, a
    # stated minute would be graded by a departure that followed the action.
    some_metrics = a_window_that_starts_calm()
    earlier_onset = EstablishedOnset(
        minute=some_metrics[0].bucket_id, how_known=HowTheMinuteIsKnown.STATED_BY_THE_ALERT
    )
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(some_metrics))
        ) \
        .when(
            lambda: investigation.investigate(established_onset=earlier_onset)
        ) \
        .then(all_of(
            _what_was_asked_first_mentions(investigation.model,
                                           "stated by the alert rather than measured"),
            _what_was_asked_first_avoids(investigation.model,
                                         "measured from the per-minute metrics")
        ))


@pytest.mark.unit
def test_a_departure_only_the_rules_series_shows_is_measured_and_investigated() -> None:
    # The incident this whole channel exists for: every request served as fast
    # and as successfully as before, and the one series that moves is the one
    # the rule that paged evaluates. It is dated where that series fell, and
    # investigated rather than closed - five flat lines are not evidence against
    # an alarm on a sixth that did not stay flat.
    some_metrics = a_window_of(
        [CALM_ERROR_RATE] * (CALM_MINUTES + 2),
        rule_readings=[RuleReading(value=SOME_CALM_SHARE, worse_when="below")] * CALM_MINUTES
        + [RuleReading(value=0.4, worse_when="below")] * 2
    )
    published: list[IncidentEvent] = []
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(some_metrics))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=None, rule="dont-care-rule"),
                publisher=published.append
            )
        ) \
        .then(
            all_of(
                the_onset_published_was(published, to_iso(some_metrics[CALM_MINUTES].bucket_id)),
                _nothing_was_disproven(),
                _the_model_was_asked(investigation.model, times=1)
            )
        )


@pytest.mark.unit
def test_every_candidate_it_formed_is_published_with_what_it_rests_on() -> None:
    # Every one, not only the one the walk tries first: a runner-up that never
    # reached the table is a finding a human picking the incident up cannot
    # otherwise see Argus ever having had. Each carries its own evidence,
    # because a claim published without it is an assertion.
    the_best_explanation = "the payments flag was switched on at 11:10"
    the_runner_up = "the 11:04 deploy changed the checkout path"
    some_evidence = [Evidence(claim="11:10 INFO flag payments-v2 enabled", at=None)]
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_answering(
                an_explanation(summary=the_best_explanation,
                               confidence=0.8,
                               supporting_evidence=some_evidence),
                an_explanation(summary=the_runner_up, confidence=0.6)
            )
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            all_of(
                _the_candidates_published_were(published, the_best_explanation, the_runner_up),
                _the_first_candidate_published_rests_on(published, some_evidence)
            )
        )


@pytest.mark.unit
def test_a_published_candidate_carries_the_transition_it_blamed() -> None:
    # The narration renders the change struck-through and picked out, the way
    # the flag table does - so it needs the two states as values. Reading them
    # back out of the published summary is the guess this field exists to end.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_answering(an_explanation(
                subject="monthly-spend-feature", from_state="off", to_state="on"
            ))
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_first_candidate_published_moved(published, "off", "on")
        )


@pytest.mark.unit
def test_a_later_round_numbers_its_candidates_on_from_the_earlier_rounds() -> None:
    # Each is said by its number the moment it is formed - in the chat, where
    # nothing said can be renumbered - so the count carries on from the rounds
    # before rather than starting at one again, as each round's rank does.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(a_turn_answering(an_explanation(), an_explanation()))
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append,
                                              earlier_candidates=1)
        ) \
        .then(
            all_of(
                the_candidates_are_numbered(2, 3),
                the_candidates_published_are_numbered(published, 2, 3)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("an_investigation_naming_no_cause", "what_the_metrics_said", "the_alert"),
    [
        (lambda: an_investigation(a_model_that_is_always_cut_short()),
         lambda investigation: investigation.metrics_showed(a_window_that_starts_calm()),
         an_alert()),
        (lambda: an_investigation(a_model_that_says(a_turn_the_model_declined())),
         lambda investigation: investigation.metrics_showed(a_window_that_starts_calm()),
         an_alert()),
        (lambda: an_investigation(a_model_that_says(a_turn_that_cannot_be_used())),
         lambda investigation: investigation.metrics_showed(a_window_that_starts_calm()),
         an_alert()),
        (lambda: an_investigation(
            a_model_that_never_stops_reading(), budget=a_budget(tool_calls=1)),
         lambda investigation: investigation.metrics_showed(a_window_that_starts_calm()),
         an_alert()),
        (lambda: an_investigation(a_model_that_says()),
         lambda investigation: investigation.metrics_showed([]),
         an_alert(started_at=None)),
        (lambda: an_investigation(a_model_that_says()),
         lambda investigation: raising(investigation.metrics_fetcher, ChannelFailed(
             "MCP tool call [get_metrics_summary] failed: timed out")),
         an_alert(started_at=None))
    ],
    ids=["cut-short", "declined", "unusable", "ran-out", "nothing-to-say",
         "nothing-could-be-read"]
)
def test_a_round_that_named_no_cause_numbers_its_candidate_on_too(
    an_investigation_naming_no_cause: Callable[[], Investigation],
    what_the_metrics_said: Callable[[Investigation], Callable[[], None]],
    the_alert: Alert
) -> None:
    # A candidate like any other: recorded, and said by its number. Each ending
    # forms it on a path of its own, so each is asked: one that slipped would
    # be said as #1, the first round's own number, with nothing else wrong.
    #
    # The last two under an alert that never said when it fired, which is the
    # only one those two endings are reached by: any other is anchored on its
    # minute and investigated.
    published: list[IncidentEvent] = []
    investigation = an_investigation_naming_no_cause()

    Scenario() \
        .given(
            calling(what_the_metrics_said(investigation))
        ) \
        .when(
            lambda: investigation.investigate(alert=the_alert,
                                              publisher=published.append,
                                              earlier_candidates=2)
        ) \
        .then(
            all_of(
                the_candidates_are_numbered(3),
                the_candidates_published_are_numbered(published, 3)
            )
        )


@pytest.mark.unit
def test_a_channel_that_was_never_asked_for_is_published_as_unread() -> None:
    # "Nobody asked" and "asked, and nothing came back" leave the same silence
    # in an account and mean opposite things - one is a gap in the
    # investigation, the other is a finding about the service.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_channels_published_as_unread_were(published, RetrievalChannel.CHANGES)
        )


@pytest.mark.unit
def test_a_channel_that_came_back_empty_is_not_published_as_unread() -> None:
    # The other half of the same distinction. A channel that was read and had
    # nothing in it was not a gap in the investigation, and reporting it as one
    # would send a human looking for evidence Argus already went and got.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(CHANGES_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(investigation.no_changes_were_recorded())
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_channels_published_as_unread_were(published, RetrievalChannel.LOGS)
        )


@pytest.mark.unit
def test_a_read_that_would_not_answer_is_published_as_having_gone_unanswered() -> None:
    # The third silence, and the one the two tests above set up without
    # covering. A channel nobody asked about is published as unread; a channel
    # that was asked and came back empty is deliberately not. A channel that was
    # asked and would not answer is neither of those, and with no line of its
    # own it reads on the page as the second - as a finding about the service
    # rather than a gap in what Argus was able to find out.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(DEPENDENCIES_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(investigation.the_register_failed(
                ChannelFailed("MCP tool call [get_dependencies] failed: timed out")
            ))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_reads_said_to_have_gone_unanswered(published, "the service register")
        )


@pytest.mark.unit
def test_a_tool_the_model_invented_is_not_published_as_a_read_that_would_not_answer() -> None:
    # The half that makes the line worth having at all. "There is no tool called
    # that" comes back by the same route a channel that would not answer does -
    # a failed result the model corrects on its next turn - so a line published
    # on that route alone would put a gap in the account of the incident whose
    # only cause was the model misreading the tool list it was given.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling("get_everything_at_once"),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_reads_said_to_have_gone_unanswered(published)
        )


@pytest.mark.unit
def test_a_window_already_read_is_not_published_as_a_read_that_would_not_answer() -> None:
    # The same distinction on the case that looks most like the thing it is not.
    # A repeat is refused because those lines are already in front of the model,
    # which means the channel answered and the investigation declined to pay for
    # the same minutes twice - the opposite of a channel that would not answer,
    # and indistinguishable from it to anything that looks only at whether the
    # result came back failed.
    some_window_start = "2026-08-20T10:30:00Z"
    some_window_end = "2026-08-20T11:00:00Z"
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: some_window_start,
                                       WINDOW_END_ARG: some_window_end}),
            a_turn_calling(LOGS_TOOL, {WINDOW_START_ARG: some_window_start,
                                       WINDOW_END_ARG: some_window_end}),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_reads_said_to_have_gone_unanswered(published)
        )


@pytest.mark.unit
def test_a_log_read_the_tier_would_not_answer_is_said_rather_than_ending_the_walk() -> None:
    # The same failure as the mitigation's, one node earlier, and the path the
    # read tier is actually most likely to time out on: the log channel is the
    # expensive one, and the load that makes it time out is the polling that
    # asks for it.
    #
    # Nothing caught this. The channel called its fetcher bare and no guard sat
    # between it and the loop, so a tier that would not answer ended the whole
    # investigation - throwing away every minute already read, and the model's
    # remaining turns with them, over a gap the model is perfectly able to
    # report around. The window it asked for is already on the page as a
    # request; what was missing was the line saying it was never answered.
    #
    # The test passing at all is half the claim: an exception here would come
    # out of `investigate` and fail this before any assertion ran.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(raising(investigation.log_fetcher, ChannelFailed(
                "MCP tool call [get_logs] failed: timed out"
            )))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            _the_reads_said_to_have_gone_unanswered(published, "the service's log lines")
        )


@pytest.mark.unit
def test_a_log_read_too_large_for_the_room_left_is_withheld_and_said_to_be() -> None:
    # The token bound is charged after a turn is paid for, so an answer larger
    # than the room the run has left would be sent whole and billed past it.
    # Withheld instead: the model is told to ask for less, and the account says
    # the answer was withheld rather than publishing lines the model never saw -
    # every reader of those lines takes them as what it read.
    #
    # The room after the first turn is the bound, less that turn's cost spent,
    # less that turn's cost again as the next request resends it - so a bound
    # of two turns' cost and a little leaves the little for what it is sent.
    a_turn_worth_of_tokens = 1000
    some_room_for_what_it_is_sent = 500
    an_entry_larger_than_the_room = DatedEntry(
        at=datetime(2026, 8, 20, 11, 2, tzinfo=UTC),
        text="ERROR checkout failed " * some_room_for_what_it_is_sent
    )
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(
            a_turn_calling(LOGS_TOOL, input_tokens=a_turn_worth_of_tokens),
            a_turn_answering(an_explanation())
        ),
        budget=a_budget(tokens=2 * a_turn_worth_of_tokens + some_room_for_what_it_is_sent)
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(investigation.logs_showed([an_entry_larger_than_the_room]))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(
            all_of(
                _what_the_model_saw_on_turn(investigation.model, turn=1,
                                            mentions=THE_ANSWER_WITHHELD),
                _what_the_model_saw_on_turn_avoids(investigation.model, turn=1,
                                                   forbidden=an_entry_larger_than_the_room.text),
                _no_lines_were_published(published),
                _the_reads_said_to_have_been_withheld(published, LOGS_TOOL)
            )
        )


@pytest.mark.unit
def test_metrics_that_answer_after_a_read_that_failed_date_the_incident() -> None:
    # A source that was down as the alarm went off is often up again a minute later.
    # Asked once, the alarm's own minute stood as the beginning of the whole incident.
    published: list[IncidentEvent] = []
    time = TimePassing()
    a_window = a_window_that_starts_calm()
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(ChannelFailed("timed out"), a_window))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append, time=time)
        ) \
        .then(all_of(
            the_onset_published_was(published, the_onset_of(a_window)),
            _the_reads_said_to_have_gone_unanswered(published),
            _waited(time.waited, [SOME_RECHECK_INTERVAL_IN_SECONDS])
        ))


@pytest.mark.unit
def test_metrics_never_answered_are_said_once_in_the_words_of_the_last_failure() -> None:
    published: list[IncidentEvent] = []
    every_failure = [ChannelFailed(f"failure {each}")
                     for each in range(THE_TRIES_IN_THE_LONGEST_WAIT)]
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(*every_failure))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(all_of(
            _the_metrics_were_read(investigation.metrics_fetcher,
                                   times=THE_TRIES_IN_THE_LONGEST_WAIT),
            _went_unanswered_because(published, [str(every_failure[-1])])
        ))


@pytest.mark.unit
def test_a_read_that_failed_and_a_window_that_stops_short_share_one_wait() -> None:
    # Each is a reason to ask again. Given a wait each, a source that was down and is
    # behind keeps the model waiting twice as long.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))
    windows = [a_steady_window_that_stops_before_the_alert()] * THE_TRIES_IN_THE_LONGEST_WAIT

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(ChannelFailed("timed out"), *windows))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(stated_onset=None))
        ) \
        .then(all_of(
            _nothing_was_disproven(),
            _the_metrics_were_read(investigation.metrics_fetcher,
                                   times=THE_TRIES_IN_THE_LONGEST_WAIT)
        ))


@pytest.mark.unit
def test_a_read_that_took_the_whole_wait_to_fail_is_not_asked_again() -> None:
    # A source that hangs fails slowly. Counted by tries, the wait would be the time of
    # all of them together, under a setting that says how long it is at most.
    time = TimePassing()
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(lambda: _failing_after(investigation.metrics_fetcher, time,
                                           seconds=SOME_RECHECK_MAX_WAIT_IN_SECONDS + 1))
        ) \
        .when(
            lambda: investigation.investigate(time=time)
        ) \
        .then(all_of(
            _the_metrics_were_read(investigation.metrics_fetcher, times=1),
            _waited(time.waited, [])
        ))


@pytest.mark.unit
def test_metrics_that_answer_with_no_minute_after_a_read_that_failed_have_answered() -> None:
    # An empty window is an answer, after a failure as before one, and nothing is asked
    # again for it.
    published: list[IncidentEvent] = []
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed_in_turn(ChannelFailed("timed out"), NO_MINUTES))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(all_of(
            _the_metrics_were_read(investigation.metrics_fetcher, times=2),
            _the_reads_said_to_have_gone_unanswered(published)
        ))


@pytest.mark.unit
def test_metrics_that_could_not_be_read_are_said_and_investigated_from_the_alarms_minute(
) -> None:
    # The read that happens before the model is ever asked, and so the failure
    # that costs the most: let out of here, the walk dies, and the only account
    # of why is the run's own failure. Ended here, a service nobody could see in
    # its metrics had its deploys and its logs left unread.
    #
    # So it is said, as a read nobody answered and never as a window that came
    # back - a window of no minutes beside it would read as an answer - and the
    # investigation goes on from the one minute anybody recorded, the alarm's
    # own, with the model told the metrics could not be read.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(a_turn_answering(an_explanation()))
    )

    Scenario() \
        .given(
            calling(raising(investigation.metrics_fetcher, ChannelFailed(
                "MCP tool call [get_metrics_summary] failed: timed out"
            )))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(all_of(
            _the_reads_said_to_have_gone_unanswered(published, "the service's metrics"),
            _no_window_was_published(published),
            the_anchor_published_was(published, to_iso(the_minute(AN_ALERT_TIME))),
            _the_model_was_asked(investigation.model, times=1),
            _what_was_asked_first_mentions(investigation.model, "could not be read")
        ))


@pytest.mark.unit
def test_metrics_that_could_not_be_read_under_an_alert_that_never_said_when_it_fired_end_it(
) -> None:
    # Nothing to anchor on: every window the model could ask for is anchored on
    # a minute, and neither the metrics nor the alarm offered one. So this ends
    # at its first act: one candidate, no cause named, no turn bought.
    #
    # What it must not borrow is the empty window's account. "No metrics were
    # retrieved" is what an answer with nothing in it earns; a read nobody could
    # take is the opposite claim, and the two arriving in the same sentence is
    # exactly what this line exists to stop.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(a_turn_answering(an_explanation()))
    )

    Scenario() \
        .given(
            calling(raising(investigation.metrics_fetcher, ChannelFailed(
                "MCP tool call [get_metrics_summary] failed: timed out"
            )))
        ) \
        .when(
            lambda: investigation.investigate(alert=an_alert(started_at=None),
                                              publisher=published.append)
        ) \
        .then(all_of(
            _the_reads_said_to_have_gone_unanswered(published, "the service's metrics"),
            the_only_candidate_says("could not be read"),
            _the_model_was_never_asked(investigation.model)
        ))


@pytest.mark.unit
def test_metrics_that_could_not_be_read_under_a_stated_onset_are_investigated_from_it() -> None:
    # The alarm said nothing of when it fired, but it said when the incident
    # began - a minute to look from, as it is where the window came back empty.
    published: list[IncidentEvent] = []
    investigation = an_investigation(
        a_model_that_says(a_turn_answering(an_explanation()))
    )

    Scenario() \
        .given(
            calling(raising(investigation.metrics_fetcher, ChannelFailed(
                "MCP tool call [get_metrics_summary] failed: timed out"
            )))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(started_at=None, stated_onset=A_STATED_ONSET),
                publisher=published.append)
        ) \
        .then(all_of(
            the_onset_published_was(published, to_iso(A_STATED_ONSET)),
            _the_model_was_asked(investigation.model, times=1),
            _what_was_asked_first_mentions(investigation.model, "stated by the alert",
                                           "could not be read")
        ))


@pytest.mark.unit
def test_metrics_that_could_not_be_read_can_be_asked_for_again() -> None:
    # Nothing of them is in front of the model, and asking again is the one way
    # something might be - so the read that failed is not counted as made, and
    # the model's own ask for them is served rather than turned away as a read
    # already in hand.
    investigation = an_investigation(
        a_model_that_says(a_turn_calling(METRICS_TOOL), a_turn_answering(an_explanation()))
    )

    Scenario() \
        .given(
            calling(raising(investigation.metrics_fetcher, ChannelFailed(
                "MCP tool call [get_metrics_summary] failed: timed out"
            )))
        ) \
        .when(
            lambda: investigation.investigate(
                settings=some_investigation_settings(recheck_max_wait_seconds=NO_WAIT)
            )
        ) \
        .then(
            _the_metrics_were_asked_for(investigation.metrics_fetcher, times=2)
        )


@pytest.mark.unit
def test_pods_placed_at_the_alarms_minute_are_marked_as_that_and_never_as_at_the_onset(
) -> None:
    # Nothing dated the incident, so the minute the placement is read against is
    # the alarm's own. A pod placed then was placed as the alarm went
    # off, and a model told it started at the onset reads the replacement as
    # the cause.
    a_pair_of_pods = a_pair_of_pods_either_side_of(to_iso(the_minute(AN_ALERT_TIME)))
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_steady_window())),
            calling(investigation.the_platform_placed(a_pair_of_pods))
        ) \
        .when(
            lambda: investigation.investigate(
                alert=an_alert(stated_onset=None, claim=AlarmClaim.ITS_OWN_FINDING))
        ) \
        .then(all_of(
            _the_opening_line_naming(investigation.model, A_POD_MOVED_AT_THE_ONSET,
                                     mentions=(THE_ALARM_MARK,), avoids=(THE_ONSET_MARK,)),
            _what_was_asked_first_avoids(investigation.model, "read at the onset",
                                         "of the incident beginning"),
            _the_placement_was_read_against_the_alarm()
        ))


@pytest.mark.unit
def test_the_placement_is_published_with_the_onset_it_was_read_against() -> None:
    # The basis of an action, and the one reading nothing else in the record
    # holds - so it is on the timeline before anything is done, with the minute
    # that decides which pods are suspects. After the onset, which it is read
    # against, and before any candidate, which the model formed having seen it.
    some_metrics = a_window_that_starts_calm()
    a_pair_of_pods = a_pair_of_pods_either_side_of(the_onset_of(some_metrics))
    published: list[IncidentEvent] = []
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(some_metrics)),
            calling(investigation.the_platform_placed(a_pair_of_pods))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(all_of(
            _the_placement_published_was(published, RecordedPlacement(
                onset=parse_iso(the_onset_of(some_metrics)), pods=tuple(a_pair_of_pods)
            )),
            _the_placement_was_published_between_the_onset_and_the_first_candidate(
                published
            )
        ))


@pytest.mark.unit
def test_a_placement_that_could_not_be_read_is_said_and_carried_as_absent() -> None:
    # Absent and never empty. An empty placement says the service runs on no
    # pod, and a strategy deciding from it finds no replica that moved - an
    # outage read as an all-clear. And the investigation carries on: the
    # placement is evidence for one mode, and a walk that stopped for want of it
    # would lose every other.
    published: list[IncidentEvent] = []
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(investigation.the_placement_could_not_be_read(ChannelFailed(
                "MCP tool call [get_placements] failed: timed out"
            )))
        ) \
        .when(
            lambda: investigation.investigate(publisher=published.append)
        ) \
        .then(all_of(
            _the_reads_said_to_have_gone_unanswered(published, THE_PLACEMENT_ASKED_ABOUT),
            _no_placement_was_published(published),
            _the_findings_carry_the_placement(None),
            _the_model_was_asked(investigation.model, times=1)
        ))


def _the_placement_published_was(published: list[IncidentEvent],
                                 expected: RecordedPlacement) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        recorded = [
            event.placement for event in published if isinstance(event, PlacementRecorded)
        ]

        if recorded != [expected]:
            raise AssertionError(
                f"Expected the placement {expected!r} to be published once, got "
                f"{recorded!r}."
            )

        return True

    return assertion


def _the_placement_was_published_between_the_onset_and_the_first_candidate(
    published: list[IncidentEvent]
) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        kinds = [type(event) for event in published]

        if not {OnsetDetected, PlacementRecorded, HypothesisFormed} <= set(kinds):
            raise AssertionError(
                f"Expected an onset, a placement and a candidate to be published, "
                f"got {[kind.__name__ for kind in kinds]}."
            )

        if not (
            kinds.index(OnsetDetected)
            < kinds.index(PlacementRecorded)
            < kinds.index(HypothesisFormed)
        ):
            raise AssertionError(
                f"Expected the placement after the onset and before the first "
                f"candidate, got {[kind.__name__ for kind in kinds]}."
            )

        return True

    return assertion


def _no_placement_was_published(published: list[IncidentEvent]) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        recorded = [event for event in published if isinstance(event, PlacementRecorded)]

        if recorded:
            raise AssertionError(
                f"Expected no placement to be published for a read that went "
                f"unanswered, got {recorded!r}."
            )

        return True

    return assertion


def _the_windows_asked_about_were(published: list[IncidentEvent],
                                  channel: RetrievalChannel,
                                  *windows: tuple[str, str]) -> Assertion[Findings]:
    """Every request on one channel, in the order it was made."""
    def assertion(dont_care_findings: Findings) -> bool:
        asked = [
            (event.window_start, event.window_end)
            for event in published
            if isinstance(event, RetrievalRequested) and event.channel == channel
        ]
        if asked != list(windows):
            raise AssertionError(f"Expected {list(windows)} to have been asked for, got {asked}.")

        return True

    return assertion


def _the_entries_published_were(published: list[IncidentEvent],
                                entries: list[DatedEntry]) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        retrieved = [event for event in published if isinstance(event, LogsRetrieved)]
        if not retrieved:
            raise AssertionError(
                "Expected the entries that came back to be published, and none were."
            )

        if retrieved[0].entries != entries:
            raise AssertionError(
                f"Expected the entries {entries} published, got {retrieved[0].entries}."
            )

        return True

    return assertion


def _no_lines_were_published(published: list[IncidentEvent]) -> Assertion[Findings]:
    """No log lines in the account, where the model was never shown them."""
    def assertion(dont_care_findings: Findings) -> bool:
        retrieved = [event for event in published if isinstance(event, LogsRetrieved)]
        if retrieved:
            raise AssertionError(
                f"Expected no log lines to be published for a read the model was not "
                f"shown, and {len(retrieved)} read(s) were - which reads as lines it saw."
            )

        return True

    return assertion


def _the_reads_said_to_have_been_withheld(published: list[IncidentEvent],
                                          *what_was_asked: str) -> Assertion[Findings]:
    """Every answer the investigation said it did not show the model, in order -
    by the tool that was called, so a line naming the wrong read fails as one
    naming none does."""
    def assertion(dont_care_findings: Findings) -> bool:
        said = [event.what_was_asked for event in published
                if isinstance(event, ResultWithheld)]

        if said != list(what_was_asked):
            raise AssertionError(
                f"Expected the answers to {list(what_was_asked)} to be said to have been "
                f"withheld, and {said} were."
            )

        return True

    return assertion


def _the_buckets_published_were(published: list[IncidentEvent],
                                buckets: list[MetricBucket]) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        retrieved = [event for event in published if isinstance(event, MetricsRetrieved)]
        if not retrieved:
            raise AssertionError(
                "Expected the metrics that were read to be published, and none were."
            )

        retrieved_buckets = retrieved[0].buckets
        if retrieved_buckets != buckets:
            raise AssertionError(f"Expected the buckets {buckets}, got {retrieved_buckets}.")

        return True

    return assertion


def _no_onset_was_published(published: list[IncidentEvent]) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        detected = [event.onset for event in published if isinstance(event, OnsetDetected)]
        if detected:
            raise AssertionError(
                f"Expected a round handed its onset to publish none, and it published "
                f"{detected} - so the incident's record says it began more than once."
            )

        return True

    return assertion


def _no_window_was_published(published: list[IncidentEvent]) -> Assertion[Findings]:
    """No window of metrics, where the read never answered."""
    def assertion(dont_care_findings: Findings) -> bool:
        retrieved = [event for event in published if isinstance(event, MetricsRetrieved)]
        if retrieved:
            raise AssertionError(
                f"Expected no window of metrics to be published for a read nobody "
                f"answered, and {len(retrieved)} was - which reads as an answer."
            )

        return True

    return assertion


def _the_placement_was_read_against_the_alarm() -> Assertion[Findings]:
    """Carried as read against the alarm's minute, which is all the minute was -
    so the strategy that pins a card reads it as that too."""
    def assertion(findings: Findings) -> bool:
        if findings.placement is None or not findings.placement.against_the_alarm:
            raise AssertionError(
                f"Expected the placement to be carried as read against the alarm's "
                f"minute, and it was carried as {findings.placement!r}."
            )

        return True

    return assertion


def _the_metrics_were_asked_for(fetcher: Mock, times: int) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        if fetcher.call_count != times:
            raise AssertionError(
                f"Expected the metrics to be asked for {times} time(s), and they were "
                f"asked for {fetcher.call_count}."
            )

        return True

    return assertion


def _the_findings_carry_the_onset(expected: EstablishedOnset) -> Assertion[Findings]:
    def assertion(findings: Findings) -> bool:
        if findings.onset != expected:
            raise AssertionError(
                f"Expected the findings to carry the onset [{expected!r}], and they "
                f"carry [{findings.onset!r}]."
            )

        return True

    return assertion


def _the_candidates_published_were(published: list[IncidentEvent],
                                   *summaries: str) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        formed = [
            event.summary for event in published if isinstance(event, HypothesisFormed)
        ]
        if formed != list(summaries):
            raise AssertionError(f"Expected the candidates {list(summaries)}, got {formed}.")

        return True

    return assertion


def _the_first_candidate_published_rests_on(published: list[IncidentEvent],
                                            evidence: list[Evidence]) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        formed = [event for event in published if isinstance(event, HypothesisFormed)]
        if not formed:
            raise AssertionError("Expected a candidate to be published, and none was.")

        formed_evidence = formed[0].evidence
        if formed_evidence != evidence:
            raise AssertionError(
                f"Expected the candidate to rest on {evidence}, got {formed_evidence}."
            )

        return True

    return assertion


def _the_channels_published_as_unread_were(published: list[IncidentEvent],
                                           *channels: RetrievalChannel) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        unread = [event for event in published if isinstance(event, ChannelsUnread)]
        if not unread:
            raise AssertionError("Expected the unread channels to be published, and they were not.")

        unread_channels = unread[0].channels
        if unread_channels != list(channels):
            raise AssertionError(
                f"Expected {list(channels)} to be reported unread, got {unread_channels}."
            )

        return True

    return assertion


def _the_first_candidate_published_moved(published: list[IncidentEvent],
                                         from_state: str | None,
                                         to_state: str | None) -> Assertion[Findings]:
    def assertion(dont_care_findings: Findings) -> bool:
        formed = [event for event in published if isinstance(event, HypothesisFormed)]
        if not formed:
            raise AssertionError("Expected a candidate to be published, and none was.")

        moved = (formed[0].from_state, formed[0].to_state)
        if moved != (from_state, to_state):
            raise AssertionError(
                f"Expected the published candidate to have moved {(from_state, to_state)}, "
                f"got {moved}."
            )

        return True

    return assertion


# ---- what it logs ----

# Where the investigation's own lines are logged from. The timeline says what
# the incident went through; these are what an operator reads about the
# investigation itself.
THE_INVESTIGATION = "investigation_agent.investigation"


@pytest.mark.unit
def test_each_read_of_the_metrics_that_failed_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The incident's account says it once. How often it was tried, and why each try
    # failed, is an operator's to read.
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(raising(investigation.metrics_fetcher, ChannelFailed(
                "MCP tool call [get_metrics_summary] failed: timed out"
            )))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            _was_warned(caplog, "metrics could not be read", failure=ChannelFailed,
                        times=THE_TRIES_IN_THE_LONGEST_WAIT)
        )


@pytest.mark.unit
def test_an_investigation_stopped_between_turns_is_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The line that says why an investigation ended with nothing and spent no
    # more - otherwise indistinguishable in the log from one that never began.
    investigation = an_investigation(a_model_that_never_stops_reading())

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate(still_wanted=_wanted_for_one_turn())
        ) \
        .then(
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.INFO,
                                  "investigation stopped, incident no longer wanted")
        )


@pytest.mark.unit
def test_a_turn_cut_short_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    # Billed in full for nothing, which is a cost somebody watching the spend
    # needs to see beside the escalation it caused.
    investigation = an_investigation(a_model_that_is_always_cut_short())

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.WARNING,
                                  "answer truncated")
        )


@pytest.mark.unit
def test_a_refusal_is_logged_as_a_warning_with_why_it_was_made(
    caplog: pytest.LogCaptureFixture
) -> None:
    some_category = "cyber"
    investigation = an_investigation(a_model_that_says(a_turn_the_model_declined(some_category)))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.WARNING,
                                  "model declined to answer",
                                  values={"category": some_category})
        )


@pytest.mark.unit
def test_an_answer_that_cannot_be_used_is_logged_as_an_error_in_the_adapters_words(
    caplog: pytest.LogCaptureFixture
) -> None:
    # An error, because the likeliest reason is Argus's own to put right: a
    # schema the model cannot fit, or an ending the adapter has not learnt.
    some_adapters_words = "the model did not complete its turn (stop_reason=some_ending)"
    investigation = an_investigation(
        a_model_that_says(a_turn_that_cannot_be_used(some_adapters_words)))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.ERROR,
                                  "model answer could not be used",
                                  values={"failure": some_adapters_words})
        )


@pytest.mark.unit
def test_an_investigation_that_ran_out_is_logged_with_the_bounds_it_reached(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Which bound, because the remedy differs: a bound on calls is widened in
    # one place and a bound on time in another.
    some_calls_allowed = 2
    investigation = an_investigation(
        a_model_that_never_stops_reading(), budget=a_budget(tool_calls=some_calls_allowed)
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.WARNING,
                                  "investigation ran out of budget",
                                  values={"bounds": [THE_TOOL_CALL_BOUND]})
        )


@pytest.mark.unit
def test_an_investigation_out_of_time_inside_a_call_is_logged_with_the_bound_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Cut short is cut short, between two turns or during one.
    investigation = an_investigation(
        a_model_that_says(OutOfTime(DONT_CARE_REASON)), budget=a_budget()
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.WARNING,
                                  "investigation ran out of time while the model was asked",
                                  values={"bounds": [THE_TIME_BOUND]})
        )


@pytest.mark.unit
def test_a_placement_that_could_not_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    investigation = an_investigation(a_model_that_says(a_turn_answering(an_explanation())))

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm())),
            calling(investigation.the_placement_could_not_be_read(ChannelFailed(
                "MCP tool call [get_placements] failed: timed out"
            )))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.WARNING,
                                  "placement could not be read", failure=ChannelFailed)
        )


@pytest.mark.unit
def test_an_answer_that_could_not_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The model is asked again and usually corrects itself, so this is the only
    # place a turn it paid for and threw away is visible.
    investigation = an_investigation(
        a_model_that_says(
            a_turn_answering(an_explanation(failure_mode=None, confidence=0.8)),
            a_turn_answering(an_explanation())
        )
    )

    Scenario() \
        .given(
            calling(investigation.metrics_showed(a_window_that_starts_calm()))
        ) \
        .when(
            lambda: investigation.investigate()
        ) \
        .then(
            one_record_was_logged(caplog, THE_INVESTIGATION, logging.WARNING,
                                  "answer could not be read", failure=ValueError)
        )


def _the_reads_said_to_have_gone_unanswered(
    published: list[IncidentEvent], *what_was_asked: str
) -> Assertion[Findings]:
    """Every read the investigation announced it could not be given, in order.

    What this refuses matters as much as what it expects, which is why the
    expectation is exact and naming none means none. A call the model got wrong
    - a tool nobody offers, a window it had already read - was not a channel
    that would not answer, and announcing one as though it were puts a gap in
    the account of the incident where all that happened was a model correcting
    itself on its next turn.

    Compared by what was asked for rather than by count, because the two
    failures this could have are telling the wrong subject and telling none -
    and a count agrees with both.
    """
    def assertion(dont_care_findings: Findings) -> bool:
        said = [
            event.what_was_asked for event in published
            if isinstance(event, RetrievalUnanswered)
        ]

        if said != list(what_was_asked):
            raise AssertionError(
                f"Expected {list(what_was_asked)} to have been said to have gone "
                f"unanswered, got {said}."
            )

        return True

    return assertion
