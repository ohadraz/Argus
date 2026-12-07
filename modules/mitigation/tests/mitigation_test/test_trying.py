from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    dont_care_sleep,
    one_record_was_logged,
)
from core import RunLost, new_id, to_iso_minute
from core.anomaly import AnomalyThresholds
from core.budget import StillWanted, wanted_throughout
from core.events import AwaitingRecovery, IncidentEvent, RecoveryChecked, RetrievalUnanswered
from core.models import (
    DEPLOYMENT_PLATFORM,
    AlertRuleStanding,
    DeploymentRollbackUndo,
    DiscardCacheEntries,
    Made,
    MetricBucket,
    NotMade,
    PinAutoscaler,
    Planned,
    ReplicaUndo,
    RestartedService,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
)
from core.replay import CallType, Replay, ReplayEntry
from mcp_transport import (
    ActionExhausted,
    ChangedSince,
    LostAfterSending,
    McpToolError,
    PlatformUnreachable,
    a_change_made_since,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
    an_unreachable_platform,
    with_what_it_left,
)
from mitigation import (
    Action,
    ChangeMade,
    NobodyCanSay,
    Outcome,
    UndoAttempt,
    Undone,
    Verdict,
    settle_the_refutation,
    take_action,
    watch_what_was_performed,
    whether_it_was_made,
)
from mitigation.kinds import ActionKind, KindOf, Performed, UndoableKind, UndoingKindOf
from mitigation.receipting import (
    ALERT_RULE_TOOL,
    METRICS_SUMMARY_TOOL,
    PLAN_SCALE_OUT_TOOL,
    SET_FEATURE_FLAG_TOOL,
    WHETHER_SCALE_OUT_WAS_MADE_TOOL,
)
from mitigation.tools import (
    Arrival,
    ArrivalFor,
    AutoscalerPinner,
    CacheEntryDiscarder,
    DeploymentRoller,
    DeploymentScaler,
    FlagPlanner,
    MetricsFetcher,
    MitigationSettings,
    PerformingWrites,
    PlannedFlagSetter,
    RollbackPlanner,
    RuleReader,
    ScaleOutPlanner,
    ServiceRestarter,
    WhetherAScaleOutWasMade,
    an_action_in_force_at_once,
)
from mitigation.trying import UndoChange, plan_action

from mitigation_test.framework.assertions import the_verdict_is
from mitigation_test.framework.builders import (
    ACTION_TIME,
    CALM_MINUTES,
    CALM_RATE,
    DONT_CARE_FLAG,
    FAILING_MINUTES,
    FAILING_RATE,
    THE_ONSET,
    WINDOW_START,
    a_clock_frozen_at,
    a_clock_reading_at,
    a_clock_that_runs_out_after_one_look,
    a_discard_removing,
    a_plan_of,
    a_recovered_window,
    a_still_failing_window,
    a_window_ending_at_the_action,
    a_window_of,
    a_window_of_minutes,
    a_window_recovered_before_the_action,
    a_window_that_keeps_flapping,
    a_window_that_never_departed,
    a_window_that_stops_at_the_onset,
    a_window_where_memory_never_fell,
    a_window_where_memory_was_reclaimed,
    a_window_whose_readings_return_at,
    an_action_restarting,
    an_action_setting,
    an_admission_of,
    an_undo_descriptor_for,
    an_undo_nobody_calls,
    an_undo_putting_flags_back,
    an_undo_that_put_it_back,
    metrics_reading,
    nobody_can_say,
    nobody_changed_it,
    nobody_wanted_it_before_it_was_taken,
    nobody_wants_it_after_the_first_look,
    nobody_wants_it_any_more,
    somebody_changed_it,
    the_writes,
)

_SOME_INCIDENT_ID = new_id()
# What the transport says of a call it sent and got no answer to.
DONT_CARE_WHAT_THE_TRANSPORT_SAID = "the call was sent and its answer never came back"
# What a write refused for a lost run says.
A_NEWER_CLAIM_HOLDS_THE_RUN = "a newer claim holds this run"
_A_MINUTE = timedelta(minutes=1)
_A_MINUTE_IN_SECONDS = int(_A_MINUTE.total_seconds())
# An hour, in seconds.
_AN_HOUR_IN_SECONDS = int(timedelta(hours=1).total_seconds())
# The minute ACTION_TIME falls inside, and the first that wholly follows it - the
# earliest one a verdict may be read off.
_THE_ACTIONS_MINUTE = ACTION_TIME.replace(second=0)
_THE_FIRST_WHOLE_MINUTE = _THE_ACTIONS_MINUTE + _A_MINUTE
_THE_FIRST_WHOLE_MINUTE_AFTER = to_iso_minute(_THE_FIRST_WHOLE_MINUTE)
# A call that straddles a minute: claimed late in the minute ACTION_TIME falls
# inside, and the write's answer back early in the next. The service restores
# its rows from the minute it acted in, which is the claim's.
_CLAIMED_LATE_IN_A_MINUTE = _THE_ACTIONS_MINUTE + timedelta(seconds=58)
_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S = _THE_FIRST_WHOLE_MINUTE + timedelta(seconds=1)
# Where a rule evaluation ends, for the cases that read one. The rule ticks on
# whole minutes, and over the one-minute range those cases read, an evaluation
# ending as the first whole minute begins covers the minute the action fell
# inside, one ending a minute later covers the first minute wholly after the
# change, and the one after that the minute after it.
_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE = _THE_FIRST_WHOLE_MINUTE
_AN_EVALUATION_SINCE_THE_CHANGE = _AN_EVALUATION_OVER_THE_ACTIONS_MINUTE + _A_MINUTE
_THE_EVALUATION_AFTER_THAT = _AN_EVALUATION_SINCE_THE_CHANGE + _A_MINUTE

# Words nothing reads: what a kind said it did, why a tier refused, why the
# service, a rule or a rollout could not be read, how a kind usually puts a
# change back, and what an undo found.
DONT_CARE_WHAT_IT_DID = "dont care what it did"
DONT_CARE_REFUSAL = "dont care why it refused"
DONT_CARE_READ_FAILURE = "the service could not be read"
DONT_CARE_RULE_FAILURE = "the rule could not be read"
DONT_CARE_ARRIVAL_FAILURE = "the rollout could not be read"
DONT_CARE_HOW_IT_IS_PUT_BACK = "to dont care"
DONT_CARE_WHAT_THE_UNDO_FOUND = "dont care what the undo found"

# What the watch says where the service was still at the incident's level when
# the time it was given ran out - the finding a refuted change is owed back for,
# quoted rather than paraphrased because the finding is what the row keeps.
THE_SERVICE_WAS_STILL_FAILING = (
    "the service was still at the incident's level when the verification wait "
    "ran out"
)
# What a refuted change the incident ended before it was put back carries as
# the undo's words, beside no undo at all.
IT_WAS_NOT_PUT_BACK = "was not put back: a person ended the incident before it could be"
# How often an attempt refuted on its one look asks whether it is still
# wanted: once before the write, and on the look - as it begins, once the
# service is read, and before what was read is acted on.
THE_QUESTIONS_A_ONE_LOOK_REFUTATION_ASKS = 4
# The two moments a refutation's ending is noted at, in the order they happen.
_OWED = "owed back"
_PUT_BACK = "put back"

# A plan nothing in a case reads: the kind hands it to a write that is stood
# in, and the case is about what came after. A case taking an action with no
# plan - a restart, a discard - hands `None`, which is what such an action has.
DONT_CARE_PLAN = a_plan_of(an_undo_descriptor_for(DONT_CARE_FLAG))
# What every action here is dated from: when its claim was written, before the
# write, and in the minute ACTION_TIME falls inside - so the minute a case's
# window is built around is the action's own, whatever plan it was taken on.
_CLAIMED_AT = ACTION_TIME - timedelta(seconds=1)

# Where the incident's own minutes begin in
# `_a_window_that_flapped_before_the_incident` - after the calm, the earlier
# episode's three and four calm again - and the action, taken in its last minute.
_THE_INCIDENTS_FIRST_MINUTE = CALM_MINUTES + 3 + 4
_ACTED_IN_THE_INCIDENTS_LAST_MINUTE = WINDOW_START + timedelta(
    minutes=_THE_INCIDENTS_FIRST_MINUTE + 2, seconds=30
)

SOME_APPLICATION = "io-shop"
THE_REVISION_IT_WAS_ON = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"

# The ceiling's refusal, in the words the write tier raises it with. Quoted
# rather than paraphrased, because what these cases are about is that those
# words reach the walk: a test inventing its own sentence would go on passing
# while the reason was being dropped somewhere between the tier and the record,
# and an escalation with no reason on it is indistinguishable from a platform
# that fell over.
THE_CEILING_REFUSED = (
    f"[{SOME_APPLICATION}] is running [12] replicas, which is as large as Argus "
    f"may make it ([12])"
)
# The two refusals a pin can meet, in the words the write tier raises them with,
# and quoted for the reason the ceiling's are. The pair is the point: one is an
# estate with nothing left to hold still, the other a platform that would not
# make the change - and they are told apart by the refusal's kind rather than by
# their wording, so a case matching on the words would pass whichever verdict it
# got.
THE_AUTOSCALER_HAS_NO_ROOM_LEFT = (
    f"[{SOME_APPLICATION}]'s autoscaler may fall to [6] replicas and rise to "
    f"[6], and the highest floor Argus may ask for is [6] - so there is no room "
    f"left between the two and nothing here for a pin to stop"
)
THE_PATCH_WAS_REFUSED = (
    f"the platform would not patch [{SOME_APPLICATION}]'s autoscaler"
)
# What the tier says when the platform was not there to be asked, and what it
# says when the platform answered and said no. Two constants because the pair of
# tests they belong to exists precisely to keep the two apart - a suite that used
# one string for both would pass with the branches swapped.
THE_PLATFORM_DID_NOT_ANSWER = "the deployment platform did not answer"
THE_ROLLBACK_WAS_REFUSED = (
    f"the platform would not roll [{SOME_APPLICATION}] back"
)
# What a rollback leaves behind when the platform goes after the suspension
# landed: reconciliation suspended, the revision unmoved. A real descriptor
# rather than an invented shape, because what is asserted is that this exact
# value reaches the outcome.
WHAT_THE_ROLLBACK_LEFT = DeploymentRollbackUndo(
    application=SOME_APPLICATION,
    was_on_history_id=41,
    was_on_revision="0f1e2d3",
    was_syncing_itself=True
)

# A count somebody set since the plan, in the words the write tier refuses it
# with. Quoted rather than paraphrased for the reason the ceiling's refusal is.
SOMEBODY_SCALED_IT = (
    f"[{SOME_APPLICATION}] is running [5] replicas, where the plan found [3] and "
    f"asked for [6] - somebody has scaled it since"
)
# A flag the plan found already as the action asks, in the tier's words.
THE_FLAG_IS_ALREADY_AS_ASKED = f"flag [{DONT_CARE_FLAG}] is already ON"
SOME_CACHE_KEY = "io-shop:summary:shopper-3"

# How long the verification waits. Short, because every test here would
# otherwise sit through it - the clock and the sleeper are injected, so what
# this bounds is the arithmetic rather than any real wait.
A_SHORT_WAIT_IN_SECONDS = 180.0
# A look past the configured wait and inside the one a rule asks for. Twenty
# seconds past is not a relation: any moment between the two would do.
_A_LOOK_PAST_THE_CONFIGURED_WAIT = A_SHORT_WAIT_IN_SECONDS + 20
# Where the wait on `a_still_failing_window` ends, in seconds from the action:
# the one clear minute that window asks for is the first whole minute after the
# action, and it has ended a minute after it began.
_THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS = (
    _THE_FIRST_WHOLE_MINUTE + _A_MINUTE - ACTION_TIME
).total_seconds()
# Where the wait on the rule `_a_rule_standing` reads ends, in seconds from the
# action: its range and one interval after the action, carried to the
# evaluation after that.
_THE_RULES_DEADLINE_IN_SECONDS = (_THE_EVALUATION_AFTER_THAT - ACTION_TIME).total_seconds()

# The rule that paged, for an alert about a series. What an action on one is
# judged by: the rule defines what "acceptable" is for the service, as it would
# for a responder - so whether the rule stopped firing is the verdict, and the
# metrics are read only to date the recovery.
SOME_RULE = "some-rule"

# What a case putting a change and the looks after it in order keeps of each.
_MADE = "made"
_LOOKED = "looked"


@pytest.mark.unit
def test_a_service_that_returns_to_baseline_confirms_the_hypothesis() -> None:
    Scenario() \
        .given(
            some_old_state := False,
            the_service_recovers := a_recovered_window()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=metrics_reading(the_service_recovers),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            # The descriptor is the tier's own account of the change it made.
            _what_it_left_is_known(expected=True)
        ))


@pytest.mark.unit
def test_an_action_nobody_admitted_is_never_written() -> None:
    # §13's gate as the Mitigator meets it: what it writes is what the autonomy
    # policy admitted, and a bare action is not that, however well formed. The
    # type checker refuses the call - which is why it carries an ignore, and why
    # that ignore is reported as unused, and the typecheck fails, the day
    # `take_action` accepts an action again - and a caller nothing type-checked
    # is refused before anything reaches the tier.
    Scenario() \
        .given(writes := the_writes()) \
        .when(attempting(
            lambda: take_action(
                an_action_setting(DONT_CARE_FLAG, enabled=False),  # type: ignore[arg-type]
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=writes,
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        )) \
        .then(all_of(
            an_error_was_raised(TypeError),
            _nothing_was_written_by(writes)
        ))


@pytest.mark.unit
def test_a_service_still_departing_when_the_time_allowed_runs_out_is_refuted() -> None:
    # An expired verification is refuted rather than an error: the action was
    # taken and the service was still at the incident's level when the wait
    # ran out, which is exactly what refuted means. Said as that, rather than
    # as a service that "did not recover": the brief carries the sentence, and
    # a refutation that does not say what was judged is no evidence a reader
    # can weigh.
    Scenario() \
        .given(
            some_old_state := False,
            the_service_never_recovers := a_still_failing_window()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=(set_state := _a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    ))
                ),
                fetch_metrics=metrics_reading(the_service_never_recovers),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_detail_mentions("the service was still at the incident's level when the "
                                 "verification wait ran out"),
            _the_detail_does_not_mention("did not recover")
        ))


@pytest.mark.unit
def test_an_action_withdrawn_mid_wait_reaches_no_verdict() -> None:
    # Withdrawn is not refuted. The action was taken and then abandoned, so
    # nothing was measured about it - and calling that "refuted" would record
    # evidence against a hypothesis that was never tested.
    Scenario() \
        .given(
            some_old_state := False,
            nobody_still_wants_it := nobody_wants_it_any_more()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=nobody_still_wants_it,
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _the_detail_mentions("a person ended the incident before the verification wait "
                                 "reached a verdict"),
            _the_detail_does_not_mention("withdrawn"),
            # Nothing was watched, so nothing was judged and there is no reason
            # for a later round to read.
            _the_reason_is(None),
            # The change was made, so the candidate was tried all the same.
            _it_says_it_was_performed(expected=True)
        ))


@pytest.mark.unit
def test_an_action_withdrawn_before_it_was_taken_is_never_taken() -> None:
    # Withdrawn between the walk choosing the action and applying it. Applying
    # it anyway would be Argus changing the world after a person said stop, and
    # leaving behind a change the withdrawal would then have to put back.
    Scenario() \
        .given(
            some_old_state := False,
            set_state := _a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=some_old_state)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=nobody_wanted_it_before_it_was_taken(),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _the_flag_was_never_set(set_state),
            _it_carries_nothing_to_put_back(),
            _it_says_it_was_performed(expected=False),
            _what_it_left_is_known(expected=True),
            # A person's ending is said by its own line, so no tier's reason.
            _why_it_was_not_performed_is(None),
            # The agent holds a yes-or-no and cannot tell a withdrawal from a
            # resolution, so it says what it knows and claims neither.
            _the_detail_mentions("a person ended the incident"),
            _the_detail_does_not_mention("withdrawn")
        ))


@pytest.mark.unit
def test_the_change_is_told_as_made_before_the_service_is_first_looked_at() -> None:
    # Told the moment the tier answers, with what the tier said would put it
    # back - not with the verdict. The wait is where a worker dies, and a
    # change told only once it was judged is one a dead worker made and
    # nobody can find, or put back.
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            some_old_state := False,
            what_the_tier_said_puts_it_back := an_undo_descriptor_for(
                DONT_CARE_FLAG, was_enabled=some_old_state
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=_each_look_kept_in(happened,
                                                 metrics_reading(a_recovered_window())),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                change_made=_each_change_kept_in(happened)
            )
        ) \
        .then(
            _it_was_told_once_before_the_first_look(happened,
                                                    what_the_tier_said_puts_it_back)
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "an_attempt_ending_before_the_write",
    [
        pytest.param(lambda: (an_action_setting(DONT_CARE_FLAG, enabled=True),
                              the_writes(set_state=_a_flag_setter_changing_from(
                                  DONT_CARE_FLAG, was_enabled=False)),
                              nobody_wanted_it_before_it_was_taken()),
                     id="stopped-before-the-write"),
        pytest.param(lambda: (_a_pin_of(SOME_APPLICATION),
                              the_writes(pin=_a_pinner_with_no_room_left(
                                  THE_AUTOSCALER_HAS_NO_ROOM_LEFT)),
                              wanted_throughout),
                     id="nowhere-left-to-go"),
        pytest.param(lambda: (_a_rollback_of(SOME_APPLICATION),
                              the_writes(roll_back=_a_roller_that_cannot_reach_the_platform(
                                  THE_PLATFORM_DID_NOT_ANSWER)),
                              wanted_throughout),
                     id="platform-unreachable"),
        pytest.param(lambda: (an_action_setting(DONT_CARE_FLAG, enabled=True),
                              the_writes(set_state=_a_flag_setter_that_cannot_write(
                                  DONT_CARE_REFUSAL)),
                              wanted_throughout),
                     id="write-refused")
    ]
)
def test_an_attempt_that_ended_before_its_write_tells_of_no_change(
        an_attempt_ending_before_the_write: Callable[
            [], tuple[Action, PerformingWrites, StillWanted]]) -> None:
    # The four ways an attempt ends before the action itself is done. Told as
    # made, the row would say a candidate was tried that never was - and a
    # withdrawal would go looking for a change that is not there.
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            the_attempt := an_attempt_ending_before_the_write()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(the_attempt[0]),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_attempt[1],
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=the_attempt[2],
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                change_made=_each_change_kept_in(happened)
            )
        ) \
        .then(
            _no_change_was_told(happened)
        )


@pytest.mark.unit
def test_an_action_refused_because_the_run_was_lost_is_raised_rather_than_escalated() -> None:
    # The run is another claim's walk now. An escalation said from here would be
    # said for an incident somebody else is walking, and the walk that lost the
    # run stops writing anything at all.
    Scenario() \
        .given(
            set_state := _a_flag_setter_told_the_run_was_lost()
        ) \
        .when(attempting(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        )) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "an_action_lost_after_it_was_sent",
    [
        pytest.param(lambda: (an_action_restarting(SOME_APPLICATION), None,
                              the_writes(restart=_a_restarter_whose_answer_was_lost())),
                     id="restart"),
        pytest.param(lambda: (_a_discard_of(SOME_APPLICATION, (SOME_CACHE_KEY,)), None,
                              the_writes(discard=_a_discard_whose_answer_was_lost())),
                     id="discard"),
        pytest.param(lambda: (_a_rollback_of(SOME_APPLICATION),
                              a_plan_of(_a_rollback_descriptor_for(SOME_APPLICATION)),
                              the_writes(roll_back=_a_roller_whose_answer_was_lost())),
                     id="rollback-on-its-plan")
    ]
)
def test_an_action_lost_after_it_was_sent_is_raised_to_the_walk_and_tells_of_no_change(
        an_action_lost_after_it_was_sent: Callable[
            [], tuple[Action, Planned[Any] | None, PerformingWrites]
        ]) -> None:
    # The tier was asked and never answered: a call asking again could do
    # twice, or one asked again that got no answer either - so nothing can say
    # whether the change was made. Not an outcome: every verdict this could
    # come to says something about the change, and nothing is known of it.
    # Raised, ahead of the broad case that would read it as a write that failed
    # - "not performed" - and before anything is told as made, for the walk to
    # record the claim as nobody can say and hand the incident over.
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            the_attempt := an_action_lost_after_it_was_sent()
        ) \
        .when(attempting(
            lambda: take_action(
                an_admission_of(the_attempt[0]),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=the_attempt[1],
                # Never watched: the answer is lost before the wait begins.
                acted_from=_CLAIMED_AT,
                writes=the_attempt[2],
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                change_made=_each_change_kept_in(happened)
            )
        )) \
        .then(all_of(
            an_error_was_raised(LostAfterSending),
            _no_change_was_told(happened)
        ))


@pytest.mark.unit
def test_a_withdrawn_wait_ends_at_its_next_look_rather_than_at_the_deadline() -> None:
    # The window is minutes long and this loop wakes every ten seconds anyway,
    # so the check costs nothing and the wait ends within one interval of the
    # withdrawal instead of at the end of a window nobody is waiting for.
    Scenario() \
        .given(
            some_old_state := False,
            fetch_metrics := _metrics_that_never_recover()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=fetch_metrics,
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=nobody_wants_it_after_the_first_look(),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            _the_service_was_looked_at(fetch_metrics, times=1)
        )


@pytest.mark.unit
def test_a_wait_withdrawn_before_its_first_look_announces_nothing_and_looks_at_nothing() -> None:
    # The person who said stop has been answered. A wait announced after that,
    # and posted to Slack, tells them Argus is still at it.
    Scenario() \
        .given(
            some_old_state := False,
            fetch_metrics := _metrics_that_never_recover(),
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=fetch_metrics,
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=nobody_wants_it_any_more(),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _the_service_was_looked_at(fetch_metrics, times=0),
            _the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_wait_withdrawn_while_the_service_is_being_read_says_nothing_about_the_wait() -> None:
    # A read on a fast clock is long enough for the stop to land inside it, and
    # asked only before the read, the wait was announced and its first look
    # said after the person who stopped it had been answered.
    Scenario() \
        .given(
            the_stop := _AStopDuringALook(),
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=the_stop.while_reading_the_service(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=the_stop.still_wanted,
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _nothing_about_the_wait_was_said(published)
        ))


@pytest.mark.unit
def test_a_wait_withdrawn_while_the_rule_is_being_read_says_nothing_about_the_wait() -> None:
    # The rule is read after the service, so a stop can land in it with the
    # service's read already back.
    Scenario() \
        .given(
            the_stop := _AStopDuringALook(),
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=the_stop.still_wanted,
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                rule=SOME_RULE,
                read_rule=the_stop.while_reading_the_rule(_a_rule_standing(
                    is_normal=False, evaluated_at=ACTION_TIME + _A_MINUTE
                )),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _nothing_about_the_wait_was_said(published)
        ))


@pytest.mark.unit
def test_a_withdrawn_action_is_left_where_it_is_carrying_its_undo() -> None:
    # Not undone here. Putting it back is the withdrawal's own job, done once
    # for every action the incident took and only where the flag still holds
    # what Argus wrote - a second undo in this function would be a second
    # opinion about that.
    some_flag = "monthly-spend-feature"

    Scenario() \
        .given(
            some_old_state := False,
            some_plan := a_plan_of(an_undo_descriptor_for(some_flag, was_enabled=some_old_state)),
            set_state := _a_flag_setter_changing_from(some_flag, was_enabled=some_old_state)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=some_plan,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=nobody_wants_it_any_more(),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            _the_flag_was_written_from(set_state, some_plan, enabled=(not some_old_state)),
            _the_undo_carried_is(an_undo_descriptor_for(some_flag, was_enabled=some_old_state))
        ))


@pytest.mark.unit
def test_the_verdict_waits_for_a_minute_that_began_after_the_action() -> None:
    # The newest bucket covers the minute in progress, aggregated over the
    # seconds elapsed so far - mostly pre-action seconds. A verdict read off
    # that minute describes the incident, not the mitigation.
    Scenario() \
        .given(
            some_old_state := False,
            fetch_metrics := _metrics_recovering_only_after_the_action()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=fetch_metrics,
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            _the_service_was_looked_at(fetch_metrics, times=2),
            the_verdict_is(Verdict.CONFIRMED)
        ))


@pytest.mark.unit
def test_a_look_with_no_minute_since_the_action_says_it_saw_none() -> None:
    # Nothing has answered yet, so the look has no level to report - "still at
    # the incident's level" said there states what nothing measured.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=_metrics_recovering_only_after_the_action(),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                publisher=published.append
            )
        ) \
        .then(
            _the_looks_saw_no_minute(published, expected=(True, False))
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_old_state", [False, True])
def test_a_refuted_action_is_undone_in_whichever_direction_it_went(
        *, some_old_state: bool) -> None:
    # The flag was not the cause, so leaving it changed means production state
    # was altered for nothing and the next person to look finds an environment
    # Argus quietly changed. Undoing a switch-off means switching it back off.
    some_flag = "monthly-spend-feature"

    Scenario() \
        .given(
            some_old_state,
            set_state := _a_flag_setter_changing_from(some_flag, was_enabled=some_old_state)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(
            _the_flag_was_set_to(set_state, some_flag, enabled=some_old_state)
        )


@pytest.mark.unit
def test_a_confirmed_action_is_left_in_place() -> None:
    Scenario() \
        .given(
            some_old_state := False,
            set_state := _a_flag_setter_changing_from(
                DONT_CARE_FLAG, was_enabled=some_old_state)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_flag_was_written_to(set_state, times=1)
        ))


@pytest.mark.unit
def test_an_undo_that_fails_escalates_carrying_both_facts() -> None:
    # An environment left in a state Argus cannot account for is precisely
    # what a human needs paging for - and the page has to say both what was
    # changed and that putting it back did not work.
    some_flag = "monthly-spend-feature"
    some_undo_failure = f"flag [{some_flag}] was accepted as on but still reads off"

    Scenario() \
        .given(
            set_state := _a_flag_setter_that_cannot_put_it_back(some_flag, some_undo_failure)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(some_flag, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_detail_mentions(some_flag),
            _the_detail_mentions(some_undo_failure),
            _putting_it_back_is_carried_as(Undone.NOT_ESTABLISHED, some_undo_failure)
        ))


@pytest.mark.unit
def test_a_flag_changed_from_outside_is_left_as_found() -> None:
    # Somebody changed the flag after Argus did. Putting it back would replace
    # a deliberate human change with a state nobody chose - and would do it
    # while claiming to be tidying up after itself.
    some_flag = "monthly-spend-feature"

    Scenario() \
        .given(
            some_old_state := False,
            some_plan := a_plan_of(an_undo_descriptor_for(some_flag, was_enabled=some_old_state)),
            set_state := _a_flag_setter_changing_from(some_flag, was_enabled=some_old_state)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=some_plan,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, somebody_changed_it())
            )
        ) \
        .then(all_of(
            # Once, and that once the action's own write: nothing was put back.
            _the_flag_was_written_to(set_state, times=1),
            _the_flag_was_written_from(set_state, some_plan, enabled=(not some_old_state))
        ))


@pytest.mark.unit
def test_a_flag_changed_from_outside_is_reported_rather_than_restored() -> None:
    # The verdict is still refuted - the service did not recover - but what was
    # left behind is different, and only the detail can say so.
    some_flag = "monthly-spend-feature"

    Scenario() \
        .given(
            some_old_state := False
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=(set_state := _a_flag_setter_changing_from(
                        some_flag, was_enabled=some_old_state
                    ))
                ),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, somebody_changed_it())
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_detail_mentions(some_flag),
            _the_detail_mentions("changed"),
            _the_detail_mentions(f"and [{some_flag}] was left as found"),
            _putting_it_back_is_carried_as(Undone.LEFT_AS_FOUND, "was left as found")
        ))


@pytest.mark.unit
def test_a_change_left_standing_escalates_carrying_what_the_undo_said() -> None:
    # Somebody made the subject theirs while the reconciliation Argus suspended
    # still stands, and resuming it would overwrite them. The service did not
    # recover, but a refutation would close the attempt with Argus's suspension
    # in place and nobody asked about it - so a person is paged to decide it,
    # and told why in the undo's own words.
    some_left_standing = (
        "was left as they set it - the reconciliation Argus suspended still stands"
    )
    undo: MagicMock = create_autospec(UndoChange, instance=True)
    undo.return_value = UndoAttempt(subject=DONT_CARE_FLAG, outcome=Undone.LEFT_STANDING,
                                    detail=some_left_standing)

    Scenario() \
        .given(undo) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=undo,
                kinds=_every_action_is(
                    _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
                )
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_detail_mentions(some_left_standing),
            _putting_it_back_is_carried_as(Undone.LEFT_STANDING, some_left_standing)
        ))


@pytest.mark.unit
def test_a_record_that_cannot_be_read_is_not_written_over() -> None:
    # Not established is not the same as unchanged. Writing on a reading that
    # never came back is the blind restore this check exists to prevent.
    some_flag = "monthly-spend-feature"

    Scenario() \
        .given(
            some_old_state := False,
            set_state := _a_flag_setter_changing_from(some_flag, was_enabled=some_old_state)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_can_say())
            )
        ) \
        .then(all_of(
            _the_flag_was_written_to(set_state, times=1),
            the_verdict_is(Verdict.ESCALATED)
        ))


@pytest.mark.unit
def test_an_action_that_could_not_be_taken_escalates_without_a_verdict() -> None:
    # Nothing was changed, so there is nothing to judge and nothing to undo. A
    # verdict formed here would describe an experiment that never ran.
    dont_care_failure = "the provider could not be reached"

    Scenario() \
        .given(
            set_state := _a_flag_setter_that_cannot_write(dont_care_failure)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_flag_was_written_to(set_state, times=1)
        ))


@pytest.mark.unit
def test_a_refuted_action_is_put_back_by_the_undo_it_was_given() -> None:
    # Taking an action decides *that* a refuted change is put back; how one is
    # put back belongs to `undo_change` and is tested there. Reaching for it
    # directly is what makes a verdict here depend on the provider's world -
    # and is why the check this call carries is never consulted: the undo it
    # was given brought its own.
    some_flag = "monthly-spend-feature"

    Scenario() \
        .given(
            some_old_state := False,
            undo := _an_undo_that_restores(some_flag)
        ) \
        .when(lambda: take_action(
            an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
            settings=_some_mitigation_settings(),
            thresholds=_some_thresholds(),
            plan=DONT_CARE_PLAN,
            acted_from=_CLAIMED_AT,
            writes=the_writes(
                set_state=_a_flag_setter_changing_from(
                    some_flag, was_enabled=some_old_state
                )
            ),
            fetch_metrics=metrics_reading(a_still_failing_window()),
            now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
            sleep=dont_care_sleep,
            undo=undo
        )) \
        .then(all_of(
            _the_change_was_put_back_through(undo),
            the_verdict_is(Verdict.REFUTED),
            _putting_it_back_is_carried_as(Undone.RESTORED,
                                           f"flag [{some_flag}] was put back")
        ))


@pytest.mark.unit
def test_a_confirmed_action_is_said_as_its_kind_said_it() -> None:
    # Which write an action makes, and the words for what it did, are its kind's.
    # What taking it owes is to hand the kind this action, the plan it was
    # handed and these writes, and to open the account of a confirmed attempt
    # with the kind's own sentence - so the sentence here is a stand-in, and any
    # other would do.
    some_said = "did some-thing to [some-service]"
    some_action = an_action_setting(DONT_CARE_FLAG, enabled=True)
    some_plan = a_plan_of(an_undo_descriptor_for(DONT_CARE_FLAG))
    some_writes = the_writes()

    Scenario() \
        .given(
            the_kind := _a_kind_that_did(some_said, an_undo_descriptor_for(DONT_CARE_FLAG))
        ) \
        .when(
            lambda: take_action(
                an_admission_of(some_action),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=some_plan,
                acted_from=_CLAIMED_AT,
                writes=some_writes,
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                kinds=_every_action_is(the_kind)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_kind_performed(the_kind, some_action, some_plan, some_writes),
            _the_detail_opens_with(f"{some_said} and ")
        ))


@pytest.mark.unit
def test_a_refuted_change_put_back_ends_as_its_kind_says_it_was_put_back() -> None:
    # A flag is put back *on*, a deployment *to* a revision, and the kind that
    # puts the change back knows which. What taking the action owes is to ask
    # that kind about the change the action left, and end the sentence with its
    # answer.
    some_ending = "to some-state it was in"
    what_it_left = an_undo_descriptor_for(DONT_CARE_FLAG)

    Scenario() \
        .given(
            the_kind_undoing_it := _a_kind_putting_it_back_as(some_ending)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG),
                kinds=_every_action_is(
                    _a_kind_that_did(DONT_CARE_WHAT_IT_DID, what_it_left)
                ),
                undoing_kinds=_every_change_is(the_kind_undoing_it)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_kind_was_asked_how_it_put_back(the_kind_undoing_it, what_it_left),
            _the_detail_closes_with(f"so it was put back {some_ending}")
        ))


@pytest.mark.unit
def test_a_refuted_change_put_back_as_its_undo_told_it_ends_as_the_undo_said() -> None:
    # A scale-out whose count an autoscaler sets was not put back to any count:
    # the count was left to the controller. The kind's usual ending would name
    # a number nobody wrote, so where the undo tells how it was put back, that
    # is how the sentence ends.
    some_telling = "its count was left to its autoscaler"
    what_it_left = an_undo_descriptor_for(DONT_CARE_FLAG)

    Scenario() \
        .given(
            the_kind_undoing_it := _a_kind_putting_it_back_as(DONT_CARE_HOW_IT_IS_PUT_BACK)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=lambda dont_care_descriptor, **dont_care: UndoAttempt(
                    subject=DONT_CARE_FLAG, outcome=Undone.RESTORED,
                    detail=DONT_CARE_WHAT_THE_UNDO_FOUND, said_as=some_telling
                ),
                kinds=_every_action_is(
                    _a_kind_that_did(DONT_CARE_WHAT_IT_DID, what_it_left)
                ),
                undoing_kinds=_every_change_is(the_kind_undoing_it)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_detail_closes_with(f"so {some_telling}")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("undone", list(Undone))
@pytest.mark.parametrize("sync_put_back", [True, False],
                         ids=["its-sync-came-back", "its-sync-did-not"])
def test_whether_a_refuted_change_s_sync_came_back_travels_on_the_outcome(
    undone: Undone, *, sync_put_back: bool
) -> None:
    # Two halves put back, and either failing is not established - which alone
    # cannot say whether the sync Argus suspended is still suspended. The row
    # keeps what the undo said of it, so the account of the incident does not
    # name a stopped sync that was resumed.
    Scenario() \
        .given(
            undo := _an_undo_answering(undone, automated_sync_put_back=sync_put_back)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=undo,
                kinds=_every_action_is(
                    _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
                )
            )
        ) \
        .then(
            _whether_its_sync_came_back_is_carried_as(expected=sync_put_back)
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("a_window", "a_clock", "an_undo", "verdict"),
    [
        pytest.param(a_recovered_window, a_clock_frozen_at, an_undo_nobody_calls,
                     Verdict.CONFIRMED, id="confirmed"),
        pytest.param(a_still_failing_window, a_clock_that_runs_out_after_one_look,
                     an_undo_that_put_it_back, Verdict.REFUTED, id="refuted-and-put-back"),
        pytest.param(a_still_failing_window, a_clock_that_runs_out_after_one_look,
                     lambda: _an_undo_answering(Undone.LEFT_AS_FOUND), Verdict.REFUTED,
                     id="refuted-and-left-as-found"),
        pytest.param(a_still_failing_window, a_clock_that_runs_out_after_one_look,
                     lambda: _an_undo_answering(Undone.NOT_ESTABLISHED), Verdict.ESCALATED,
                     id="escalated-after-the-undo-failed"),
        pytest.param(a_still_failing_window, a_clock_that_runs_out_after_one_look,
                     lambda: _an_undo_answering(Undone.LEFT_STANDING), Verdict.ESCALATED,
                     id="escalated-after-the-change-was-left-standing")
    ]
)
def test_the_change_s_way_back_travels_on_the_outcome_whatever_the_verdict(
    a_window: Callable[[], list[MetricBucket]],
    a_clock: Callable[[datetime], Callable[[], datetime]],
    an_undo: Callable[[], MagicMock],
    verdict: Verdict
) -> None:
    # The walk writes this descriptor to the action's row, and a withdrawal
    # hours later puts the change back from it. Carried whether the change was
    # kept, put back, left as somebody else found it, or could not be put back:
    # what the row records is what was changed, not what became of it, and an
    # outcome that dropped it on any one verdict is a change nobody can find.
    #
    # The verdict is asserted too, so each case is the branch it is named for.
    Scenario() \
        .given(
            the_kind := _a_kind_that_did(
                DONT_CARE_WHAT_IT_DID,
                what_it_left := an_undo_descriptor_for(DONT_CARE_FLAG)
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_window()),
                now=a_clock(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo(),
                kinds=_every_action_is(the_kind)
            )
        ) \
        .then(all_of(
            the_verdict_is(verdict),
            _the_undo_carried_is(what_it_left)
        ))


@pytest.mark.unit
def test_the_wait_is_announced_before_a_verdict_is_reached() -> None:
    # Production is in its new state by this point and nothing further is
    # decided until a whole minute has passed and been judged. A page that said
    # nothing until the verdict arrived would leave a reader unable to tell a
    # slow verification from a stuck one. Said on the first reading, which is
    # the earliest the figure it carries is known - the other side of that is
    # `test_the_wait_is_announced_once_the_service_has_been_read`.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: _an_action_is_taken(
                publisher=published.append, metrics=a_recovered_window()
            )
        ) \
        .then(
            _the_wait_was_announced(published, times=1)
        )


@pytest.mark.unit
def test_the_wait_says_which_minute_it_will_judge_from() -> None:
    # Not the minute the action fell inside: that one is aggregated over
    # seconds either side of the change and can only blur the two states
    # together. Saying which minute counts is what makes the wait checkable.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: _an_action_is_taken(
                publisher=published.append, metrics=a_recovered_window()
            )
        ) \
        .then(
            _the_wait_will_judge_from(published, _THE_FIRST_WHOLE_MINUTE_AFTER)
        )


@pytest.mark.unit
def test_each_look_at_the_service_is_published_with_what_it_saw() -> None:
    # The narration of a wait is the looking, not the waiting - a line per
    # check is what turns a blank two minutes into a page that is visibly
    # working.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: _an_action_is_taken(
                publisher=published.append, metrics=a_recovered_window()
            )
        ) \
        .then(
            _each_look_reported(published, recoveries=(True,))
        )


@dataclass(frozen=True)
class _Said:
    """One line of a wait's narration, kept as far as its order needs: which
    line it was, and what tells two lines of one kind apart."""

    kind: type[object]
    until_read_again: bool = False
    read_again: bool = False
    what_was_asked: str | None = None


# The lines a wait can say. A wait for a level and a wait for readings to
# return are one kind of line, told apart by what it waits for; so are a look
# and the look that saw a blind spot's rows back. What an unanswered read was
# asked for is quoted in the watch's own words, since it is what tells the
# service's read from the rule's.
_THE_WAIT = _Said(AwaitingRecovery)
_THE_WAIT_FOR_ITS_READINGS = _Said(AwaitingRecovery, until_read_again=True)
_A_LOOK = _Said(RecoveryChecked)
_THE_LOOK_THAT_READ_IT_AGAIN = _Said(RecoveryChecked, read_again=True)
_THE_METRICS_UNANSWERED = _Said(RetrievalUnanswered, what_was_asked="the service's metrics")
_THE_RULE_UNANSWERED = _Said(RetrievalUnanswered, what_was_asked="the alert rule that fired")
_NOTHING_SAID: tuple[_Said, ...] = ()

# Somewhere the narration lands, and one action watched with it.
type _Publish = Callable[[IncidentEvent], None]
type _Watched = Callable[[_Publish], Outcome]


def _a_flag_reverted(publish: _Publish,
                     fetch_metrics: MetricsFetcher,
                     onset: datetime | None = None,
                     read_rule: RuleReader | None = None) -> Outcome:
    """One flag revert on the incident, watched on a clock that never runs
    out - so the looks the metrics and the rule allow are the looks taken -
    and judged by `SOME_RULE` where `read_rule` is given. With none, no rule
    is named either, as for an alert about no rule."""
    return take_action(
        an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
        settings=_some_mitigation_settings(),
        thresholds=_some_thresholds(),
        incident_id=_SOME_INCIDENT_ID,
        plan=DONT_CARE_PLAN,
        acted_from=_CLAIMED_AT,
        writes=the_writes(
            set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
        ),
        fetch_metrics=fetch_metrics,
        now=a_clock_frozen_at(ACTION_TIME),
        sleep=dont_care_sleep,
        undo=an_undo_that_put_it_back(DONT_CARE_FLAG),
        onset=onset,
        publisher=publish,
        rule=SOME_RULE if read_rule is not None else None,
        read_rule=read_rule
    )


def _judged_on_its_levels(publish: _Publish) -> Outcome:
    """A first look with no minute since the action, and a second that has
    one and finds the service recovered."""
    return _a_flag_reverted(publish, _metrics_recovering_only_after_the_action())


def _judged_on_its_sight(publish: _Publish) -> Outcome:
    """A blind spot whose rows come back in the action's own minute, and are
    read again on the second look."""
    return _a_flag_reverted(publish, _metrics_whose_rows_return_in_the_actions_own_minute(),
                            onset=THE_ONSET)


def _judged_on_its_receipt(publish: _Publish) -> Outcome:
    """A discard on a service that publishes nothing, settled by what the
    store says it removed."""
    dont_care_count = 1

    return take_action(
        an_admission_of(_a_discard_of(SOME_APPLICATION, (SOME_CACHE_KEY,))),
        settings=_some_mitigation_settings(),
        thresholds=_some_thresholds(),
        incident_id=_SOME_INCIDENT_ID,
        plan=None,
        acted_from=_CLAIMED_AT,
        writes=the_writes(discard=a_discard_removing(dont_care_count)),
        fetch_metrics=metrics_reading([]),
        now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
        sleep=dont_care_sleep,
        undo=an_undo_nobody_calls(),
        onset=THE_ONSET,
        publisher=publish
    )


def _refuted_for_never_departing(publish: _Publish) -> Outcome:
    """A restart on a service whose window never departed."""
    return take_action(
        an_admission_of(an_action_restarting(SOME_APPLICATION)),
        settings=_some_mitigation_settings(),
        thresholds=_some_thresholds(),
        incident_id=_SOME_INCIDENT_ID,
        plan=None,
        acted_from=_CLAIMED_AT,
        writes=the_writes(restart=_a_restarter_bringing_up(SOME_APPLICATION)),
        fetch_metrics=metrics_reading(a_window_that_never_departed()),
        now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
        sleep=dont_care_sleep,
        undo=an_undo_nobody_calls(),
        publisher=publish
    )


def _the_rule_stopped_firing() -> RuleReader:
    return _a_rule_reading(_a_rule_standing(is_normal=True,
                                            evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE))


def _judged_by_the_rule(publish: _Publish) -> Outcome:
    """The rule read once, stopped firing over minutes since the change."""
    return _a_flag_reverted(publish, metrics_reading(a_recovered_window()),
                            read_rule=_the_rule_stopped_firing())


def _read_again_after_its_metrics_went_unanswered(publish: _Publish) -> Outcome:
    """The service's read failing once, and answering recovered on the next."""
    return _a_flag_reverted(publish, _a_read_that_fails_once_then_answers(a_recovered_window()))


def _judged_by_the_rule_after_it_went_unanswered(publish: _Publish) -> Outcome:
    """The rule's read failing once, and answering stopped on the next."""
    stopped = _a_rule_standing(is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE)

    return _a_flag_reverted(publish, metrics_reading(a_recovered_window()),
                            read_rule=_a_rule_reading_in_turn(
                                McpToolError(DONT_CARE_RULE_FAILURE), stopped))


def _judged_by_the_rule_with_its_metrics_unanswered(publish: _Publish) -> Outcome:
    """The service never read, and the rule stopped on the first pass - which
    the rule's path judges all the same, the window only dating the recovery."""
    return _a_flag_reverted(publish, _a_read_that_never_answers(),
                            read_rule=_the_rule_stopped_firing())


@pytest.mark.unit
@pytest.mark.parametrize(("watched", "said"), [
    (_judged_on_its_levels, (_THE_WAIT, _A_LOOK, _A_LOOK)),
    (_judged_on_its_sight, (_THE_WAIT_FOR_ITS_READINGS, _A_LOOK, _THE_LOOK_THAT_READ_IT_AGAIN)),
    (_judged_on_its_receipt, _NOTHING_SAID),
    (_refuted_for_never_departing, _NOTHING_SAID),
    (_judged_by_the_rule, (_THE_WAIT, _A_LOOK)),
    (_read_again_after_its_metrics_went_unanswered, (_THE_METRICS_UNANSWERED, _THE_WAIT, _A_LOOK)),
    (_judged_by_the_rule_after_it_went_unanswered, (_THE_RULE_UNANSWERED, _THE_WAIT, _A_LOOK)),
    (_judged_by_the_rule_with_its_metrics_unanswered,
     (_THE_METRICS_UNANSWERED, _THE_WAIT, _A_LOOK))
], ids=["levels", "sight", "receipt", "never-departed", "rule", "metrics-unanswered",
        "rule-unanswered", "rule-with-its-metrics-unanswered"])
def test_each_way_a_wait_is_judged_says_its_lines_in_order(watched: _Watched,
                                                           said: tuple[_Said, ...]) -> None:
    # The page and the Slack thread show these lines as they come, and the
    # postmortem numbers them, so their order is part of what a wait says - a
    # wait announced after the look that settled it read as Argus announcing
    # a verdict it had already reached. The cases beside this one count each
    # kind; this holds the order, for every way a wait can be judged.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: watched(published.append)
        ) \
        .then(
            _the_wait_said(published, said)
        )


@pytest.mark.unit
def test_a_read_that_could_not_be_answered_costs_one_pass_and_not_the_incident() -> None:
    # The verification loop is a poll with a deadline, and a read that raises
    # inside it used to end the incident rather than the pass: nothing catches
    # it, so `take_action` never returns, no verdict is recorded, and the walk
    # leaves the incident wherever it was. Twice observed against the real
    # stack, both times a metrics read timing out seconds after a flag was
    # reverted, and both times the shop had in fact recovered - so the incident
    # that was stranded was one whose mitigation had worked.
    #
    # Two claims, and they belong together because either alone is the wrong
    # behaviour. The pass is *said*, so a person reading the incident can see
    # why the verdict took longer than the window; and the loop carries on, so
    # the reading it could not take costs one pass of a poll that already has a
    # deadline. Carrying on silently would be the same incident with a gap
    # nobody can account for.
    #
    # Deliberately not a verdict of its own. The action here worked - the next
    # read finds the service recovered - and a loop that gave up on the first
    # unreadable pass would report a working mitigation as refuted, which is
    # worse than the stranding it replaced.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=True
                    )
                ),
                fetch_metrics=_a_read_that_fails_once_then_answers(
                    a_recovered_window()
                ),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_unanswered_read_was_said(
                published, _THE_FIRST_WHOLE_MINUTE_AFTER
            ),
            _each_look_reported(published, recoveries=(True,))
        ))


@pytest.mark.unit
def test_a_wait_that_never_read_the_service_reaches_no_verdict() -> None:
    # A verdict is a measurement, and here there is none. Every read failing is
    # not a rare shape: the load that makes the read tier time out is the
    # polling that feeds this loop, so it lasts as long as the window does, and
    # the window can run out with not one reading taken in it.
    #
    # Not `REFUTED`, and not only because the word is wrong. `REFUTED` marks the
    # hypothesis tested, puts the change back and hands the walk to the next
    # candidate - so a mitigation that worked is undone, the shop is broken
    # again, and the explanation that was right is struck off, all on nothing
    # anybody measured. Both times this was seen against the real stack the
    # service had in fact recovered.
    #
    # `ESCALATED` already means what happened: no verdict was reached at all.
    # The change stays where the action left it, carrying what would put it
    # back, exactly as a withdrawn action's does - because what to do about a
    # service nobody could read is a person's decision, and the one thing that
    # must not happen is Argus making it by default.
    some_flag = "monthly-spend-feature"

    Scenario() \
        .given(
            some_old_state := False,
            set_state := _a_flag_setter_changing_from(some_flag, was_enabled=some_old_state),
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=_a_read_that_never_answers(),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=undo
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=True),
            _nothing_was_put_back_through(undo),
            _the_undo_carried_is(an_undo_descriptor_for(some_flag, was_enabled=some_old_state))
        ))


@pytest.mark.unit
def test_a_change_the_platform_stopped_applying_reaches_no_verdict() -> None:
    # The other way no verdict is reached, and it is not the one above. There the
    # service could not be read; here it was readable throughout and the *change*
    # never landed - a rolling update the platform is holding, so the revision the
    # action asked for never reached a replica.
    #
    # Why that is not a refutation. Every minute since the action is a minute the
    # old code was serving, so nothing about this hypothesis was tested at all.
    # `REFUTED` would mark it tested, put the change back and strike the
    # explanation off, which is three wrong things done on no measurement - and
    # the explanation may well have been right, since it never had its chance.
    #
    # Why it does not wait for the window to run out either. Nothing is going to
    # change: the platform has stopped converging this deployment, which is a
    # state it reports rather than a duration anybody has to judge. Polling to the
    # deadline would spend the whole verification window learning what the first
    # look already said.
    #
    # The change stays where the action left it, carrying what would put it back,
    # exactly as the unread-service escalation does and for the same reason -
    # nobody knows whether it helped, so the decision is a person's.
    some_flag = "monthly-spend-feature"

    Scenario() \
        .given(
            some_old_state := False,
            set_state := _a_flag_setter_changing_from(some_flag, was_enabled=some_old_state),
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                arrivals=lambda _action, **dont_care: _a_platform_that_has_stopped_applying_it(),
                undo=undo
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _the_detail_mentions("never applied"),
            _nothing_was_put_back_through(undo),
            _the_undo_carried_is(an_undo_descriptor_for(some_flag, was_enabled=some_old_state))
        ))


@pytest.mark.unit
def test_a_change_still_arriving_is_not_judged_until_it_has() -> None:
    # The wait this introduces, and the reason the escalation above is reachable
    # at all. A rollback is accepted long before every replica is running the
    # revision it returned to, so the minutes in between describe the code being
    # replaced - and a verdict read off them is a verdict about the wrong
    # deployment, which is how a mitigation that worked gets refuted.
    #
    # So nothing is judged while the change is still arriving: no look is
    # published, and the recovered window below is not consulted until the
    # platform says every replica has it. The clock is frozen, so what is being
    # claimed here is the ordering and not any duration.
    #
    # Two passes of still-arriving rather than one, because one would be satisfied
    # by a loop that happened to check arrival before its first read and never
    # again.
    Scenario() \
        .given(
            published := _a_page_listening(),
            some_old_state := False
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                arrivals=lambda _action, **dont_care: (
                    _a_platform_that_takes_two_passes_to_apply_it()),
                incident_id=_SOME_INCIDENT_ID,
                publisher=published.append,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_looks_published_number(published, 1)
        ))


@pytest.mark.unit
def test_the_wait_lasts_as_long_as_the_recovery_it_waits_for_must_hold() -> None:
    # How long to watch was the one figure in the recovery path that was picked
    # rather than measured, and a constant is wrong in the direction that costs
    # most: a service failing one minute in five has to hold five clear minutes
    # before anybody may say it recovered, and three minutes of watching cannot
    # see them. The wait ran out first every time, so the verdict was reached
    # before the evidence that would decide it could exist.
    #
    # So the wait ends where the rule it is waiting on says it may: the moment
    # the last minute a recovery could be shown in has finished. This window's
    # rhythm asks for five clear minutes from 11:11, which ends at 11:16, where
    # the configured three minutes ended at 11:13:30.
    #
    # The claim is the second look. Its reading is taken at 11:14 - past the
    # constant, inside what the rhythm asks for - and a wait still bounded by the
    # setting would have refuted before taking it. The service never does
    # recover, so the verdict is the same word either way; what changed is when
    # it was reached, which is the whole of the defect.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_service_keeps_flapping := a_window_that_keeps_flapping(),
            past_the_configured_wait := A_SHORT_WAIT_IN_SECONDS + 30,
            past_the_wait_its_rhythm_asks_for := A_SHORT_WAIT_IN_SECONDS * 4,
            # 11:10:30 to 11:11 is thirty seconds, and the five clear minutes
            # this window asks for end at 11:16.
            the_wait_the_flap_earns := 30 + 5 * 60
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                publisher=published.append,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=(set_state := _a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=True
                    ))
                ),
                fetch_metrics=metrics_reading(the_service_keeps_flapping),
                now=a_clock_reading_at(
                    ACTION_TIME,
                    past_the_configured_wait,
                    past_the_wait_its_rhythm_asks_for
                ),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_looks_published_number(published, 2),
            _the_wait_allowed(published, the_wait_the_flap_earns)
        ))


@pytest.mark.unit
def test_an_incident_with_no_rhythm_is_given_the_one_clear_minute_it_needs() -> None:
    # The same derivation in the other direction, and the one nearly every
    # incident takes: a departure that persisted and was acted on asks for a
    # single clear minute, so the wait ends when that minute has finished -
    # ninety seconds from an action at 11:10:30, where the constant said a
    # hundred and eighty.
    #
    # Worth a test of its own because it is the half that pays for itself. Every
    # refuted candidate in every walk waited out the whole constant, and the
    # ordinary case is now bounded by the minute the verdict is read off rather
    # than by a figure sized for the worst case anybody imagined.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_service_never_recovers := a_still_failing_window(),
            # 11:10:30 to 11:11 is thirty seconds, and the one clear minute this
            # window asks for ends at 11:12.
            the_wait_a_step_incident_earns := 30 + 60
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                publisher=published.append,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=(set_state := _a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=True
                    ))
                ),
                fetch_metrics=metrics_reading(the_service_never_recovers),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait_a_step_incident_earns)
        ))


@pytest.mark.unit
def test_a_source_that_reports_a_minute_late_is_waited_for_a_minute_longer() -> None:
    # A source that reports a minute only once it has ended - Prometheus, read
    # at the end of each minute - hands over the minute a recovery shows in a
    # minute after it happened. A wait ending as that minute ends would end
    # before the reading that decides it could arrive, and refute the action
    # that worked: which is what the first run against such a source did to a
    # rollback. So the wait allows the lag on top of what the recovery needs.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_service_never_recovers := a_still_failing_window(),
            a_source_a_minute_late := 1,
            # 11:10:30 to 11:11 is thirty seconds, the one clear minute ends at
            # 11:12, and its reading arrives a minute after that.
            the_wait_a_late_reading_earns := 30 + 60 + 60
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(reporting_lag_minutes=a_source_a_minute_late),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                publisher=published.append,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=(set_state := _a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=True
                    ))
                ),
                fetch_metrics=metrics_reading(the_service_never_recovers),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait_a_late_reading_earns)
        ))


@pytest.mark.unit
def test_the_minute_a_verdict_is_read_from_follows_the_change_arriving() -> None:
    # Which minute the verdict is read off is the action's own question, and the
    # action is not in force when the tier acknowledges it. A rollback is
    # accepted long before every replica carries the revision, so the minute
    # after the *acknowledgement* can be a minute the old code was serving -
    # which is the wrong deployment, judged.
    #
    # So the minute is taken from the arrival rather than from the call. The
    # change lands here at 11:11:10, ten seconds into the minute after the
    # action's own, and the first minute it was wholly in force for is therefore
    # 11:12 - one minute later than the acknowledgement would have said.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_change_lands_in_the_minute_after := 40
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                publisher=published.append,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=True
                    )
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_reading_at(
                    ACTION_TIME, the_change_lands_in_the_minute_after
                ),
                sleep=dont_care_sleep,
                arrivals=lambda _action, **dont_care: (
                    _a_platform_that_takes_two_passes_to_apply_it()),
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_wait_will_judge_from(published, to_iso_minute(
                ACTION_TIME + timedelta(seconds=the_change_lands_in_the_minute_after) + _A_MINUTE
            ))
        ))


@pytest.mark.unit
def test_the_wait_is_announced_once_the_service_has_been_read() -> None:
    # The figure the announcement carries is measured off the service's own
    # window, so it cannot be said before the window has been read: said first
    # it is a guess, and the page would carry a number the wait does not keep.
    #
    # A wait whose reads never answer therefore announces nothing, and that is
    # the shape this asserts because it is the only one where the ordering shows.
    # The page does not go quiet: the unanswered reads are said instead, each one
    # a line, which is what the announcement was there to prevent. An
    # announcement with no reading behind it would be the one line on the page
    # nothing measured.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                publisher=published.append,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=True
                    )
                ),
                fetch_metrics=_a_read_that_never_answers(),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_service_that_has_not_recovered_yet_is_published_as_not_recovered() -> None:
    # "Checked, and it is still bad" is the ordinary case for most of a wait,
    # and reporting only recovery would make a refuted action's whole
    # verification invisible.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: _an_action_is_taken(
                publisher=published.append,
                metrics=a_still_failing_window(),
                clock=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            )
        ) \
        .then(
            _each_look_reported(published, recoveries=(False,))
        )


@pytest.mark.unit
def test_a_service_that_came_back_before_the_action_is_recorded_at_that_minute() -> None:
    # The minute recorded is a fact about the service, so it is neither the
    # minute Argus acted in nor the minute it stopped watching. Here the shop
    # came back at 11:08 on its own and the action followed at 11:10:30, so a
    # record reading 11:11 would credit the action with a recovery that preceded
    # it - the false attribution nothing in the account can show today.
    the_minute_it_came_back = _the_first_calm_minute_after_the_failure(
        a_window_recovered_before_the_action()
    )

    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: _an_action_is_taken(
                publisher=published.append,
                metrics=a_window_recovered_before_the_action()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_recovery_is_recorded_after_the_minute_the_incident_began() -> None:
    # On a service that flapped before this incident, the first persisted run in
    # the window is the earlier episode, and its end is a recovery from an
    # incident that had not yet begun - credited to an action taken minutes
    # later. Where the incident began was decided by the investigation, and the
    # recovery is looked for after it.
    window = _a_window_that_flapped_before_the_incident()
    the_incident_began = window[_THE_INCIDENTS_FIRST_MINUTE].bucket_id
    the_minute_it_came_back = window[_THE_INCIDENTS_FIRST_MINUTE + 3].bucket_id

    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(window),
                now=a_clock_frozen_at(_ACTED_IN_THE_INCIDENTS_LAST_MINUTE),
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG),
                publisher=published.append,
                incident_began=the_incident_began
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_recovery_the_rule_confirmed_is_recorded_after_the_minute_the_incident_began() -> None:
    # The same where the rule that paged is what confirms the action: the minute
    # recorded is still read off the metrics, and still after the incident began.
    window = _a_window_that_flapped_before_the_incident()
    the_incident_began = window[_THE_INCIDENTS_FIRST_MINUTE].bucket_id
    the_minute_it_came_back = window[_THE_INCIDENTS_FIRST_MINUTE + 3].bucket_id
    # Any span long enough for a one-minute evaluation to follow the change.
    some_time_later = 3 * _A_MINUTE
    the_rule_was_normal_at = _ACTED_IN_THE_INCIDENTS_LAST_MINUTE + some_time_later

    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(window),
                now=a_clock_frozen_at(_ACTED_IN_THE_INCIDENTS_LAST_MINUTE),
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG),
                publisher=published.append,
                rule=SOME_RULE,
                read_rule=_a_rule_reading(
                    _a_rule_standing(is_normal=True, evaluated_at=the_rule_was_normal_at)
                ),
                incident_began=the_incident_began
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


def _the_first_calm_minute_after_the_failure(window: list[MetricBucket]) -> str:
    """The minute a window's service came back: the first back at the calm rate
    once it had left it."""
    failing_from = next(
        offset for offset, bucket in enumerate(window) if bucket.error_rate != CALM_RATE
    )

    return next(
        bucket.bucket_id for bucket in window[failing_from:] if bucket.error_rate == CALM_RATE
    )


def _a_window_that_flapped_before_the_incident() -> list[MetricBucket]:
    """Calm, an earlier episode - higher than this incident, and over - calm
    again, then the incident, then calm from the action on."""
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES
        + [CALM_RATE * 9, CALM_RATE * 18, CALM_RATE * 18]
        + [CALM_RATE] * 4
        + [CALM_RATE * 4] * 3
        + [CALM_RATE] * 6
    )


@pytest.mark.unit
def test_an_action_taken_outside_an_incident_narrates_nothing() -> None:
    # `Action` is not incident-scoped and nor is this call. An action taken
    # without one is not an error; it is an action with nothing to attribute
    # its story to, and inventing an incident to hang it on would be worse.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: _an_action_is_taken(
                publisher=published.append,
                metrics=a_recovered_window(),
                incident_id=None
            )
        ) \
        .then(
            _nothing_was_narrated(published)
        )


@pytest.mark.unit
def test_the_verdict_is_the_same_whether_or_not_anybody_is_listening() -> None:
    # The account is never part of the work, here as everywhere else.
    Scenario() \
        .given(
            unheard := _an_action_is_taken(metrics=a_recovered_window())
        ) \
        .when(
            lambda: _an_action_is_taken(
                publisher=_a_page_listening().append, metrics=a_recovered_window()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_verdict_matches(unheard)
        ))


@pytest.mark.unit
def test_a_service_whose_memory_was_reclaimed_confirms_the_restart() -> None:
    # Both halves of the answer. Either alone is ambiguous: traffic moving on
    # eases the symptoms of a service nothing was done to, and a heap that fell
    # says only that a process restarted, not that the incident is over.
    some_leaking_service = "kuki-service"

    Scenario() \
        .given(
            the_heap_came_back_down := a_window_where_memory_was_reclaimed()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_restarting(some_leaking_service)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    restart=_a_restarter_bringing_up(some_leaking_service)
                ),
                fetch_metrics=metrics_reading(the_heap_came_back_down),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_restart_whose_memory_never_fell_is_refuted_though_the_symptoms_eased() -> None:
    # The case the recovery check grew a third signal for. On latency and
    # errors alone this confirms the moment the failing traffic moves on - with
    # the heap still where the leak left it, and the process that has been
    # accumulating since before the incident still the one serving.
    some_leaking_service = "kuki-service"

    Scenario() \
        .given(
            the_heap_stayed_up := a_window_where_memory_never_fell()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_restarting(some_leaking_service)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    restart=_a_restarter_bringing_up(some_leaking_service)
                ),
                fetch_metrics=metrics_reading(the_heap_stayed_up),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_restart_that_could_not_be_taken_escalates_without_a_verdict() -> None:
    # Nothing was done to the service, so there is nothing to judge. A verdict
    # here would read a leak still climbing as evidence that restarting a
    # leaking service does not work.
    # The words for what it would have done are the kind's, and stood in here:
    # what this case is about is that they and the failure both reach the page.
    some_intent = "restart [kuki-service]"
    some_failure = "the platform refused the action"

    Scenario() \
        .given(
            restart_could_not_be_taken := _a_kind_that_cannot(
                RuntimeError(some_failure), intent=some_intent
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_restarting(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_window_where_memory_was_reclaimed()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                kinds=_every_action_is(restart_could_not_be_taken)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_detail_mentions(f"could not {some_intent}"),
            _the_detail_mentions(some_failure)
        ))


@pytest.mark.unit
def test_a_refuted_restart_puts_nothing_back_and_says_so() -> None:
    # Not "the undo failed", and not silence. A restart that did not help is a
    # hypothesis refuted cleanly, and a reader has to be able to tell that from
    # a flag Argus could not put back.
    some_leaking_service = "kuki-service"

    Scenario() \
        .given(
            nothing_was_ever_written := _a_flag_setter_changing_from(
                DONT_CARE_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_restarting(some_leaking_service)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=nothing_was_ever_written,
                    restart=_a_restarter_bringing_up(some_leaking_service)
                ),
                fetch_metrics=metrics_reading(a_window_where_memory_never_fell()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_flag_was_written_to(nothing_was_ever_written, times=0),
            _the_detail_mentions("nothing to put back"),
            _there_is_nothing_to_put_back()
        ))


@pytest.mark.unit
def test_a_deployment_that_recovered_after_a_rollback_confirms_it() -> None:
    dont_care_service = "dont-care-service"

    Scenario() \
        .given(_a_roller_returning(SOME_APPLICATION)) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    restart=_a_restarter_bringing_up(dont_care_service),
                    roll_back=_a_roller_returning(SOME_APPLICATION)
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_scale_out_at_the_ceiling_reaches_the_walk_as_the_refusal_it_is() -> None:
    # An escalation with the bound's own sentence on it. Nothing was changed, so
    # there is no verdict to reach - but the reason matters more here than for
    # any other failure to act: "Argus has run out of room to grow this
    # deployment" is a sentence somebody can do something about, where a bare
    # escalation reads as a platform that could not be reached.
    some_intent = f"scale [{SOME_APPLICATION}] out"

    Scenario() \
        .given(
            the_deployment_is_as_large_as_it_may_get := _a_kind_that_cannot(
                RuntimeError(THE_CEILING_REFUSED), intent=some_intent
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_scale_out_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                kinds=_every_action_is(the_deployment_is_as_large_as_it_may_get)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_detail_mentions(f"could not {some_intent}"),
            _the_detail_mentions(THE_CEILING_REFUSED),
            _there_is_nothing_to_put_back(),
            _why_it_was_not_performed_is(THE_CEILING_REFUSED)
        ))


@pytest.mark.unit
def test_an_autoscaler_with_no_room_left_is_not_attempted_rather_than_escalated() -> None:
    # The verdict that exists so a bound Argus holds does not wake anybody. The
    # tier was reached, it answered, and its answer is that a floor already meets
    # its ceiling - nothing is wrong, nothing was changed, and the walk has other
    # candidates. Escalating here ends a walk whose next candidate might be a flag
    # revert that takes seconds.
    #
    # Not `REFUTED` either, and that is the trap the assertion below is really
    # about: `REFUTED` says an explanation was tested and did not hold, where
    # nothing was tested - a record carrying it would have the postmortem report
    # that the evidence ruled a cause out when nothing ruled it out.
    some_intent = f"stop [{SOME_APPLICATION}]'s autoscaler scaling it down"

    Scenario() \
        .given(
            the_autoscaler_is_already_held_still := _a_kind_that_cannot(
                ActionExhausted(an_exhausted_action(THE_AUTOSCALER_HAS_NO_ROOM_LEFT).words),
                intent=some_intent
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_pin_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                kinds=_every_action_is(the_autoscaler_is_already_held_still)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.NOT_ATTEMPTED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=False),
            _the_detail_mentions(f"did not {some_intent} - "),
            _the_detail_mentions(THE_AUTOSCALER_HAS_NO_ROOM_LEFT),
            _there_is_nothing_to_put_back(),
            _what_it_left_is_known(expected=True),
            _why_it_was_not_performed_is(THE_AUTOSCALER_HAS_NO_ROOM_LEFT)
        ))


@pytest.mark.unit
def test_a_pin_refused_otherwise_than_as_exhausted_still_escalates() -> None:
    # The half that matters, and the one a single catch in the wrong order gets
    # wrong. `ActionExhausted` is an `McpToolError` like any other, so the broad
    # handler reached first swallows the exhausted case into an escalation - which
    # is the failure this pair is written around. This case is the other
    # direction: an ordinary refusal must *not* become the new verdict.
    #
    # The distinction is not a taxonomy. The tier raises both, and only the one
    # that changed nothing is refused as exhausted: a refused patch can fire
    # after sync was already suspended, so the estate is in a state nobody can
    # name and a human has to look. Reading that as "nothing left to do" would
    # move the walk on from a deployment it has half-changed.
    some_intent = f"stop [{SOME_APPLICATION}]'s autoscaler scaling it down"

    Scenario() \
        .given(
            the_platform_would_not_patch_it := _a_kind_that_cannot(
                McpToolError(THE_PATCH_WAS_REFUSED), intent=some_intent
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_pin_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                kinds=_every_action_is(the_platform_would_not_patch_it)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=False),
            _the_detail_mentions(f"could not {some_intent}: "),
            _the_detail_mentions(THE_PATCH_WAS_REFUSED),
            _there_is_nothing_to_put_back()
        ))


@pytest.mark.unit
def test_a_rollback_whose_platform_was_not_there_is_neither_escalated_nor_exhausted() -> None:
    # The third thing a write can come back with, and the one that is never about
    # the action asked for. Five of the seven generic mitigations reach the estate
    # through this platform, so a platform that is not answering has taken five
    # away at once - and what the walk does about that is pass over the other
    # four and reach for whatever acts through something else.
    #
    # Not `ESCALATED`, for the reason an exhausted action is not: escalating here
    # ends a walk whose next candidate is a flag revert on a provider that is
    # still answering. Not `NOT_ATTEMPTED` either, and that distinction is the
    # subtle one - that verdict says the tier answered and had nowhere left to
    # go, where this says it could not ask at all. A record carrying it would
    # report a bound that was never reached.
    Scenario() \
        .given(
            the_platform_was_not_answering := _a_roller_that_cannot_reach_the_platform(
                THE_PLATFORM_DID_NOT_ANSWER
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=the_platform_was_not_answering),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.PLATFORM_UNREACHABLE),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=False),
            _the_detail_mentions(THE_PLATFORM_DID_NOT_ANSWER),
            _there_is_nothing_to_put_back(),
            _what_it_left_is_known(expected=True),
            # Named with the platform, as the tier names it to whoever reads it.
            _why_it_was_not_performed_is(f"{DEPLOYMENT_PLATFORM} {THE_PLATFORM_DID_NOT_ANSWER}")
        ))


@pytest.mark.unit
def test_a_rollback_refused_by_a_platform_that_answered_still_escalates() -> None:
    # The half that decides whether the test above is worth having, and the one a
    # single catch in the wrong order gets wrong in the other direction. A tier
    # that read every refusal as an unreachable platform would satisfy the case
    # above and have the walk write off four actions whenever one call was merely
    # rejected - and a rollback can be rejected *after* reconciliation was
    # suspended, which leaves the estate in a state nobody can name.
    Scenario() \
        .given(
            the_platform_refused_it := _a_roller_that_cannot(THE_ROLLBACK_WAS_REFUSED)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=the_platform_refused_it),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_detail_mentions(THE_ROLLBACK_WAS_REFUSED),
            _there_is_nothing_to_put_back(),
            _what_it_left_is_known(expected=False)
        ))


@pytest.mark.unit
def test_a_rollback_refused_before_anything_changed_says_nothing_was_changed() -> None:
    # The tier said it had asked for no change. The escalation still stands - a
    # person has to look at why it refused - and the record can say the estate
    # is as it was.
    Scenario() \
        .given(
            the_platform_refused_it := _a_roller_refusing_saying_what_it_left(
                THE_ROLLBACK_WAS_REFUSED, None
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=the_platform_refused_it),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_it_was_performed(expected=False),
            _what_it_left_is_known(expected=True),
            _there_is_nothing_to_put_back(),
            _the_detail_mentions(THE_ROLLBACK_WAS_REFUSED)
        ))


@pytest.mark.unit
def test_a_rollback_refused_after_the_suspension_carries_what_it_left() -> None:
    # The suspension the refusal carries is the one record of an application
    # sitting un-reconciled, and the outcome is where the walk's row reads it
    # from.
    Scenario() \
        .given(
            the_platform_refused_it := _a_roller_refusing_saying_what_it_left(
                THE_ROLLBACK_WAS_REFUSED, WHAT_THE_ROLLBACK_LEFT
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=the_platform_refused_it),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _what_it_left_is_known(expected=True),
            _it_carries_back(WHAT_THE_ROLLBACK_LEFT),
            _the_detail_mentions(THE_ROLLBACK_WAS_REFUSED)
        ))


@pytest.mark.unit
def test_a_rollback_whose_answer_was_lost_carries_the_suspension_and_is_not_known() -> None:
    # The revision may be moving: what is carried is what the earlier calls
    # answered for, and the record must not say that is all.
    Scenario() \
        .given(
            the_answer_was_lost := _a_roller_failing_with_what_it_left(
                THE_ROLLBACK_WAS_REFUSED, WHAT_THE_ROLLBACK_LEFT
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=the_answer_was_lost),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _what_it_left_is_known(expected=False),
            _it_carries_back(WHAT_THE_ROLLBACK_LEFT)
        ))


@pytest.mark.unit
def test_a_write_that_failed_outside_the_tier_is_not_known_to_have_changed_nothing() -> None:
    # Not a tool's answer at all - a failure between the agent and the tier -
    # so nobody said what the estate was left as.
    dont_care_failure = "the session dropped"
    roll_back = create_autospec(DeploymentRoller, instance=True)
    roll_back.side_effect = RuntimeError(dont_care_failure)

    Scenario() \
        .given(roll_back) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=roll_back),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _what_it_left_is_known(expected=False),
            _there_is_nothing_to_put_back()
        ))


@pytest.mark.unit
def test_a_pin_whose_platform_was_not_there_is_reported_the_same_way() -> None:
    # One kind is not the claim. What the walk narrows itself on is that every
    # action through this platform comes back the same way, so a second kind is
    # what says the verdict belongs to the platform rather than to the rollback -
    # and the pin is the one whose own tier already has two failure branches of
    # its own to be confused with.
    Scenario() \
        .given(
            the_platform_was_not_answering := _a_pinner_that_cannot_reach_the_platform(
                THE_PLATFORM_DID_NOT_ANSWER
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_pin_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(pin=the_platform_was_not_answering),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.PLATFORM_UNREACHABLE),
            _the_detail_mentions(THE_PLATFORM_DID_NOT_ANSWER),
            _there_is_nothing_to_put_back()
        ))


@pytest.mark.unit
def test_a_platform_lost_after_the_suspension_still_narrows_and_says_what_it_left() -> None:
    # Both facts, because a walk needs both. The platform is gone, so the other
    # three actions through it are unavailable however far into this one the
    # outage arrived - and an application is sitting un-reconciled, which nothing
    # else records.
    #
    # The alternative was to escalate here, and it is wrong for the reason this
    # whole change exists: it would narrow the walk or not depending on which
    # call the outage happened to land on. A rollback suspends reconciliation
    # first because the platform refuses otherwise, so "after the first write" is
    # an ordinary place for an outage to arrive, not an exotic one.
    Scenario() \
        .given(
            the_platform_went_mid_rollback := _a_roller_that_lost_the_platform_mid_action(
                THE_PLATFORM_DID_NOT_ANSWER
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=the_platform_went_mid_rollback),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.PLATFORM_UNREACHABLE),
            _it_carries_back(WHAT_THE_ROLLBACK_LEFT)
        ))


@pytest.mark.unit
def test_what_a_person_reads_of_a_lost_platform_is_the_refusal_s_words() -> None:
    # The descriptor rides on the same failure the detail is built from, and the
    # detail is what appears in the timeline, the postmortem and a Slack line. It
    # ends with the refusal's own words and nothing after them: a JSON object in
    # a sentence tells a reader nothing the verdict beside it has not already
    # said.
    Scenario() \
        .given(
            the_platform_went_mid_rollback := _a_roller_that_lost_the_platform_mid_action(
                THE_PLATFORM_DID_NOT_ANSWER
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=the_platform_went_mid_rollback),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            _the_detail_closes_with(f"{DEPLOYMENT_PLATFORM} {THE_PLATFORM_DID_NOT_ANSWER}"),
            _why_it_was_not_performed_is(f"{DEPLOYMENT_PLATFORM} {THE_PLATFORM_DID_NOT_ANSWER}")
        ))


# ---- the plan, and a change made since it ----


@pytest.mark.unit
def test_a_planned_action_is_written_from_the_plan_it_was_handed() -> None:
    # The plan the claim carries, and no other. It was worked out before the
    # claim and written onto it, and the write compares the estate with it
    # before it changes anything - so a plan worked out again here would be one
    # nothing recorded, compared against a state nobody wrote down.
    Scenario() \
        .given(
            some_plan := a_plan_of(_a_rollback_descriptor_for(SOME_APPLICATION)),
            roll_back := _a_roller_returning(SOME_APPLICATION)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_rollback_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=some_plan,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=roll_back),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            _the_write_was_handed(roll_back, some_plan)
        )


@pytest.mark.unit
def test_a_change_made_since_the_plan_escalates_without_a_verdict() -> None:
    # Somebody is acting on this service now: the estate is neither as the plan
    # found it nor as this claim's own write would have left it. Argus hands it
    # to a person rather than act beside them - not passed over as spent, which
    # would have the walk try its next candidate on a service somebody else is
    # changing, and not refuted, since nothing was tested.
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            somebody_scaled_it := _a_scaler_finding_it_changed_since(SOMEBODY_SCALED_IT),
            fetch_metrics := _metrics_that_never_recover(),
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_scale_out_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(scale_out=somebody_scaled_it),
                fetch_metrics=fetch_metrics,
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=undo,
                change_made=_each_change_kept_in(happened)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=False),
            _what_it_left_is_known(expected=True),
            _there_is_nothing_to_put_back(),
            _why_it_was_not_performed_is(SOMEBODY_SCALED_IT),
            _the_detail_mentions(SOMEBODY_SCALED_IT),
            _no_change_was_told(happened),
            _the_service_was_looked_at(fetch_metrics, times=0),
            _nothing_was_put_back_through(undo)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("performed", [False, True], ids=["not-landed", "landed"])
def test_what_a_person_reads_of_a_change_made_since_is_the_refusal_s_words(
    *, performed: bool
) -> None:
    # The refusal's kind classified it, and the descriptor and whether this
    # claim's own change landed ride on the same failure: none of them belongs
    # in the sentence the timeline, the postmortem and a Slack line carry, which
    # ends with the refusal's own words and nothing after them - whether or not
    # the change landed.
    Scenario() \
        .given(
            somebody_scaled_it := _a_scaler_finding_it_changed_since(
                SOMEBODY_SCALED_IT, left_behind=_a_resize_descriptor_for(SOME_APPLICATION),
                performed=performed
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_scale_out_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(scale_out=somebody_scaled_it),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            _the_detail_closes_with(SOMEBODY_SCALED_IT),
            _why_it_was_not_performed_is(None if performed else SOMEBODY_SCALED_IT)
        ))


@pytest.mark.unit
def test_a_change_made_since_with_only_this_claims_suspension_standing_carries_it() -> None:
    # An earlier asking of this claim suspended the sync and never wrote the
    # count, and somebody has changed the count since. The action was not
    # performed - but the suspension is Argus's and still stands, and the row
    # this outcome writes is the only record of it a withdrawal will ever read.
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            what_an_earlier_asking_left := _a_resize_descriptor_for(SOME_APPLICATION),
            somebody_scaled_it := _a_scaler_finding_it_changed_since(
                SOMEBODY_SCALED_IT, left_behind=what_an_earlier_asking_left
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_scale_out_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(scale_out=somebody_scaled_it),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                change_made=_each_change_kept_in(happened)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_it_was_performed(expected=False),
            _what_it_left_is_known(expected=True),
            _it_carries_back(what_an_earlier_asking_left),
            _no_change_was_told(happened)
        ))


@pytest.mark.unit
def test_a_change_made_since_this_claims_own_change_landed_is_recorded_as_performed() -> None:
    # The value an earlier asking of this claim wrote did land - its mark says
    # so, and the refusal says it outright, carrying what puts it back - and
    # somebody has changed the service since. Argus's change was made, so the
    # candidate was tried and the change is told as made, with what puts it
    # back; and it escalates unwatched and not put back, because what the
    # service does now is no longer Argus's change alone to answer for.
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            what_an_earlier_asking_left := _a_resize_descriptor_for(SOME_APPLICATION),
            somebody_moved_it_after := _a_scaler_finding_it_changed_since(
                SOMEBODY_SCALED_IT, left_behind=what_an_earlier_asking_left, performed=True
            ),
            fetch_metrics := _metrics_that_never_recover(),
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_scale_out_of(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(scale_out=somebody_moved_it_after),
                fetch_metrics=fetch_metrics,
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=undo,
                change_made=_each_change_kept_in(happened)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=True),
            _what_it_left_is_known(expected=True),
            _it_carries_back(what_an_earlier_asking_left),
            _why_it_was_not_performed_is(None),
            _the_change_was_told_once_as_made(happened, what_an_earlier_asking_left),
            _the_service_was_looked_at(fetch_metrics, times=0),
            _nothing_was_put_back_through(undo)
        ))


@pytest.mark.unit
def test_an_undoable_action_is_planned_by_its_kind_through_the_write_tier() -> None:
    # The plan is asked before the claim, and what the tier answers is what the
    # claim carries and the write is later handed back. Nothing about it is
    # worked out here.
    Scenario() \
        .given(
            some_plan := a_plan_of(_a_resize_descriptor_for(SOME_APPLICATION)),
            planning := _a_scale_out_planner_answering(some_plan)
        ) \
        .when(
            lambda: plan_action(
                _a_scale_out_of(SOME_APPLICATION),
                writes=the_writes(plan_scale_out=planning)
            )
        ) \
        .then(all_of(
            _the_plan_is(some_plan),
            _the_write_was_handed(planning, SOME_APPLICATION)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("an_action", [
    pytest.param(lambda: an_action_restarting(SOME_APPLICATION), id="restart"),
    pytest.param(lambda: _a_discard_of(SOME_APPLICATION, (SOME_CACHE_KEY,)), id="discard")
])
def test_an_action_that_leaves_nothing_to_put_back_has_no_plan(
    an_action: Callable[[], Action]
) -> None:
    # A restart changes nothing that outlives it, and a discard's figures are
    # not Argus's to write back - so there is nothing for a write to compare
    # the estate with, and the claim carries no plan.
    Scenario() \
        .given(action := an_action()) \
        .when(
            lambda: plan_action(action, writes=the_writes())
        ) \
        .then(
            _the_plan_is(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("an_action", "planner", "spec", "refusal", "intent"), [
    pytest.param(lambda: _a_scale_out_of(SOME_APPLICATION), "plan_scale_out", ScaleOutPlanner,
                 THE_CEILING_REFUSED, f"scale [{SOME_APPLICATION}] out", id="at-the-ceiling"),
    pytest.param(lambda: an_action_setting(DONT_CARE_FLAG, enabled=True), "plan_flag",
                 FlagPlanner, THE_FLAG_IS_ALREADY_AS_ASKED, f"set flag [{DONT_CARE_FLAG}] ON",
                 id="flag-already-as-asked")
])
def test_a_plan_refused_as_spent_is_not_attempted_as_a_spent_write_was(
    an_action: Callable[[], Action], planner: str, spec: type, refusal: str, intent: str
) -> None:
    # The bounds that used to refuse the write now refuse the plan, before
    # anything is claimed or touched - and the walk has to read them exactly as
    # it read the write's: a bound Argus holds is a reason to try the next
    # candidate, never to wake somebody, and never a refutation of anything.
    Scenario() \
        .given(
            nothing_left_to_do := _a_collaborator_raising(
                spec, ActionExhausted(an_exhausted_action(refusal).words)
            )
        ) \
        .when(
            lambda: plan_action(an_action(), writes=the_writes(**{planner: nothing_left_to_do}))
        ) \
        .then(all_of(
            _the_plan_was_refused(),
            the_verdict_is(Verdict.NOT_ATTEMPTED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=False),
            _what_it_left_is_known(expected=True),
            _there_is_nothing_to_put_back(),
            _why_it_was_not_performed_is(refusal),
            _the_detail_mentions(f"did not {intent} - ")
        ))


@pytest.mark.unit
def test_a_plan_whose_platform_was_not_there_narrows_the_walk_as_a_write_s_did() -> None:
    # Every action through the platform is as unavailable to plan as to write,
    # so the walk passes over them all and reaches for whatever acts through
    # something else.
    Scenario() \
        .given(
            the_platform_was_not_answering := _a_collaborator_raising(
                RollbackPlanner,
                PlatformUnreachable(
                    an_unreachable_platform(DEPLOYMENT_PLATFORM, THE_PLATFORM_DID_NOT_ANSWER).words
                )
            )
        ) \
        .when(
            lambda: plan_action(
                _a_rollback_of(SOME_APPLICATION),
                writes=the_writes(plan_rollback=the_platform_was_not_answering)
            )
        ) \
        .then(all_of(
            _the_plan_was_refused(),
            the_verdict_is(Verdict.PLATFORM_UNREACHABLE),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=False),
            _there_is_nothing_to_put_back(),
            _why_it_was_not_performed_is(f"{DEPLOYMENT_PLATFORM} {THE_PLATFORM_DID_NOT_ANSWER}")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    pytest.param(McpToolError(THE_ROLLBACK_WAS_REFUSED), id="refused-without-saying-what-it-left"),
    pytest.param(RuntimeError(THE_ROLLBACK_WAS_REFUSED), id="failed-outside-the-tier")
])
def test_a_plan_that_failed_otherwise_escalates_knowing_it_left_nothing(
    failure: Exception
) -> None:
    # Escalated, as a write that failed for no reason it could name is. But
    # unlike that write, whatever stopped a plan left nothing behind: a plan
    # changes nothing however far it got, so the record can say the estate is
    # as Argus found it.
    Scenario() \
        .given(
            the_plan_failed := _a_collaborator_raising(RollbackPlanner, failure)
        ) \
        .when(
            lambda: plan_action(
                _a_rollback_of(SOME_APPLICATION),
                writes=the_writes(plan_rollback=the_plan_failed)
            )
        ) \
        .then(all_of(
            _the_plan_was_refused(),
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=False),
            _what_it_left_is_known(expected=True),
            _there_is_nothing_to_put_back(),
            _the_detail_mentions(THE_ROLLBACK_WAS_REFUSED)
        ))


@pytest.mark.unit
def test_a_service_nobody_could_see_is_refuted_when_the_readings_never_return() -> None:
    # Nothing was seen between the onset and the action, and nothing is seen after
    # it either. The action did not restore the sight, which is what it was for, so
    # it is refuted on a measurement rather than on silence: the window was read
    # every pass and carried no minute of the incident at all.
    Scenario() \
        .given(
            some_old_state := False,
            the_readings_never_come_back := a_window_that_stops_at_the_onset()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=(set_state := _a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    ))
                ),
                fetch_metrics=metrics_reading(the_readings_never_come_back),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_blind_spot_is_not_refuted_before_the_readings_have_had_a_chance() -> None:
    # The first pass of every blind spot, and the one the suite never covered.
    # The minute a verdict is read from is the minute *after* the change arrived,
    # and on the first look that minute has not finished - so the rule that
    # confirms a restored sight cannot answer yet, whatever the action achieved.
    #
    # What must not happen is that the wait settles anyway. A departure is a fact
    # about levels, and this window has none to be about: its minutes are absent
    # rather than calm, which is the whole of what the mode is. Refuting here
    # undoes the revert, blinds the shop again, and strikes off the one cause
    # that was right - on the strength of a window that could not have shown
    # anything yet.
    #
    # Asserted three ways, because the verdict alone would not say which rule
    # reached it. The service is looked at twice, so the loop went round rather
    # than settling; the detail names the sight returning; and it does not name
    # the departure rule, which is the one that must not have decided this.
    Scenario() \
        .given(
            some_old_state := False,
            the_readings_come_back_late := (
                _metrics_whose_readings_return_on_the_second_look()
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=the_readings_come_back_late,
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_readings_come_back_late, times=2),
            _the_detail_mentions("could be read again"),
            _the_detail_does_not_mention("ever departed")
        ))


@pytest.mark.unit
def test_a_look_answering_after_the_deadline_it_was_asked_before_is_not_the_last() -> None:
    # What CI met on a monitoring blind spot. The shop was slow to answer the
    # first look after the rollback, and the answer came back past the deadline.
    # The window it carried was the shop as it stood when it was asked, before
    # the minute a verdict is read from had begun - so judged by when it
    # arrived, the rollback was refuted on a window that could not yet have
    # shown it working, and put back.
    Scenario() \
        .given(
            some_old_state := False,
            the_reads := _ReadsThatTakeAnHour(ACTION_TIME),
            the_readings_come_back_slowly := the_reads.reading_the_service(
                a_window_that_stops_at_the_onset(),
                a_window_whose_readings_return_at(CALM_RATE)
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=the_readings_come_back_slowly,
                now=the_reads.now,
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_readings_come_back_slowly, times=2)
        ))


@pytest.mark.unit
def test_a_read_failing_after_the_deadline_it_was_asked_before_is_not_the_last_look() -> None:
    # A failed read costs its pass and nothing more, and a pass asked in time is
    # one the wait was owed. Judged by when the failure came back, a read that
    # timed out across the deadline ended the wait, and the look after it was
    # never taken.
    dont_care_failure = "the service could not be read"

    Scenario() \
        .given(
            some_old_state := False,
            the_reads := _ReadsThatTakeAnHour(ACTION_TIME),
            the_first_read_fails_slowly := the_reads.reading_the_service(
                McpToolError(dont_care_failure),
                a_recovered_window()
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=the_first_read_fails_slowly,
                now=the_reads.now,
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_first_read_fails_slowly, times=2)
        ))


@pytest.mark.unit
def test_a_look_failing_at_the_deadline_is_taken_again_and_the_one_that_lands_decides() -> None:
    # The deadline is where the minutes a recovery would show in have all been
    # reported, so a look before it that finds the service still failing is too
    # early to rule a recovery out. A look that timed out at the deadline left
    # only those, and the wait refuted on the last of them - putting back a
    # change whose recovery the next look read. A look at the deadline is owed,
    # and one that fails is taken again.
    some_seconds_in = 10
    the_deadline = _THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            some_old_state := False,
            the_reads := _the_service_read_in_turn(
                a_still_failing_window(),
                McpToolError(DONT_CARE_READ_FAILURE),
                a_recovered_window()
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=the_reads,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + some_seconds_in),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_reads, times=3)
        ))


@pytest.mark.unit
def test_a_service_unread_from_its_deadline_as_long_as_a_read_may_wait_is_not_refuted() -> None:
    # The look owed at the deadline never landed, so nothing measured the
    # minutes a recovery would show in - and the looks before it were too early
    # to rule one out. Refuting puts back a change that may have worked on a
    # measurement nobody took, so this is no verdict, as a wait that never read
    # the service at all is: the change stays where the action left it, carrying
    # what would put it back. How long a read may go unanswered is the
    # configured wait, the one bound there is for a service that will not answer.
    some_seconds_in = 10
    the_deadline = _THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            some_old_state := False,
            set_state := _a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=some_old_state),
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=_the_service_read_in_turn(
                    a_still_failing_window(),
                    McpToolError(DONT_CARE_READ_FAILURE)
                ),
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS),
                sleep=dont_care_sleep,
                undo=undo
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _the_detail_mentions("could not be read once the time allowed had run out"),
            _nothing_was_put_back_through(undo),
            _the_undo_carried_is(an_undo_descriptor_for(DONT_CARE_FLAG,
                                                        was_enabled=some_old_state))
        ))


@pytest.mark.unit
def test_a_change_whose_arrival_cannot_be_read_is_asked_about_again() -> None:
    # A read of the platform that timed out while a rollback was arriving
    # ended the walk: nothing caught it, the run failed mid-action, and the
    # worker put the change back and handed the incident to a person - a
    # rollback undone on no measurement. It costs its pass, as a read of the
    # service does.
    Scenario() \
        .given(
            some_old_state := False
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                arrivals=lambda _action, **dont_care: (
                    _a_platform_unreadable_once_then_applying_it()),
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_change_whose_arrival_could_not_be_read_by_the_deadline_reaches_no_verdict() -> None:
    # Not a change that had not arrived: nobody could say whether it had. No
    # verdict either way, and the change left where the action put it.
    Scenario() \
        .given(
            some_old_state := False,
            set_state := _a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=some_old_state),
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                arrivals=lambda _action, **dont_care: _a_platform_nobody_can_read(),
                undo=undo
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _the_detail_mentions("whether the change had reached the service could not be read"),
            _nothing_was_put_back_through(undo),
            _the_undo_carried_is(an_undo_descriptor_for(DONT_CARE_FLAG,
                                                        was_enabled=some_old_state))
        ))


@pytest.mark.unit
def test_the_minute_the_action_fell_inside_is_not_evidence_the_sight_was_there() -> None:
    # Whether this incident's own minutes were ever published is measured over
    # the span from the onset to the action, and this is the case that says where
    # the span ends. The rollback restores the reporting, so the minute it landed
    # in is the first to carry a row again - and that row exists *because* the
    # action worked. Counted as evidence the sight was never absent, it overturns
    # the measurement with the action's own effect and the incident is then judged
    # on levels it does not have.
    #
    # Asserted as which rule answered rather than as the verdict alone, because
    # the verdict here is reachable two ways: the rows come back calm, so a window
    # read a minute later would also confirm on levels. A case that asserted
    # `CONFIRMED` and nothing else would go green down that road while the span
    # was still measured wrongly, which is how this survived an e2e suite.
    Scenario() \
        .given(
            some_old_state := False,
            the_rows_return_as_the_action_lands := (
                _metrics_whose_rows_return_in_the_actions_own_minute()
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=the_rows_return_as_the_action_lands,
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_rows_return_as_the_action_lands, times=2),
            _the_detail_mentions("could be read again"),
            _the_detail_does_not_mention("ever departed"),
            _the_detail_does_not_mention("no longer at the incident's level")
        ))


@pytest.mark.unit
def test_rows_restored_in_the_minute_before_the_write_answered_are_not_evidence_the_sight_was_there(
) -> None:
    # What CI met. The action was claimed in the minute the shop then rolled back
    # in, and the shop restarts its rows from that minute - but the write's
    # answer came back in the next one. Dated by the answer, the restored minute
    # sat before the action, read as the sight being there, and the rollback was
    # refuted on its first look for a window that never departed. Dated from the
    # claim, written before the write was sent, it is the action's own.
    the_rows_return_from_the_claim_s_minute = _metrics_whose_rows_return_from_the_claim_s_minute()

    Scenario() \
        .given(
            some_old_state := False,
            the_rows_return_from_the_claim_s_minute
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_LATE_IN_A_MINUTE,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=the_rows_return_from_the_claim_s_minute,
                now=a_clock_frozen_at(_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S),
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_rows_return_from_the_claim_s_minute, times=2),
            _the_detail_mentions("could be read again"),
            _the_detail_does_not_mention("ever departed")
        ))


@pytest.mark.unit
def test_a_resumed_watch_does_not_take_rows_restored_before_the_write_answered_as_the_sight(
) -> None:
    # The same minute, for a change an earlier worker made and this one watches:
    # the watch dates the action's minute by what it is handed, not by when it
    # began watching - which, on a resumed walk, is minutes after the write.
    the_rows_return_from_the_claim_s_minute = _metrics_whose_rows_return_from_the_claim_s_minute()

    Scenario() \
        .given(the_rows_return_from_the_claim_s_minute) \
        .when(lambda: watch_what_was_performed(
            an_action_setting(DONT_CARE_FLAG, enabled=True),
            Performed(said=DONT_CARE_WHAT_IT_DID,
                      undo_descriptor=an_undo_descriptor_for(DONT_CARE_FLAG)),
            settings=_some_mitigation_settings(),
            thresholds=_some_thresholds(),
            onset=THE_ONSET,
            acted_from=_CLAIMED_LATE_IN_A_MINUTE,
            fetch_metrics=the_rows_return_from_the_claim_s_minute,
            now=a_clock_frozen_at(_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S),
            sleep=dont_care_sleep,
            undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
        )) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_rows_return_from_the_claim_s_minute, times=2),
            _the_detail_mentions("could be read again"),
            _the_detail_does_not_mention("ever departed")
        ))


@pytest.mark.unit
def test_rows_between_the_onset_and_the_minute_the_action_is_dated_from_are_the_sight_there(
) -> None:
    # The other side of the line above: dating the action from its claim moves
    # where the span ends, not whether it is asked. A row inside it is the
    # incident being watched, so a window that never departed is refuted on its
    # first look, as it always was.
    the_sight_was_there = _metrics_read_after_the_onset_and_before_the_claim_s_minute()

    Scenario() \
        .given(
            some_old_state := False,
            the_sight_was_there
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_LATE_IN_A_MINUTE,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=the_sight_was_there,
                # One look and no more: a wait that took this window for a blind
                # spot would otherwise wait on it for ever.
                now=a_clock_that_runs_out_after_one_look(_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S),
                sleep=dont_care_sleep,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_service_was_looked_at(the_sight_was_there, times=1),
            _the_detail_mentions("ever departed")
        ))


@pytest.mark.unit
def test_the_look_that_sees_a_blind_spot_read_again_is_said_with_when_its_rows_resumed() -> None:
    # The look that confirmed was the one look never said: the page went from
    # "no new minute read yet" straight to the verdict, and nothing recorded which
    # minute came back - though the rows coming back are this incident's recovery.
    # Dated by the first row after the onset, which is 11:10, the minute the
    # rollback fell inside, and not 11:11, the minute the verdict is read from:
    # when the rows returned is a fact about the service.
    the_minute_the_rows_resumed = to_iso_minute(ACTION_TIME)

    Scenario() \
        .given(
            published := _a_page_listening(),
            some_old_state := False
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=_metrics_whose_rows_return_in_the_actions_own_minute(),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                incident_id=_SOME_INCIDENT_ID,
                publisher=published.append,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _each_look_reported(published, recoveries=(False, True)),
            _the_last_look_saw_the_rows_back_at(published, the_minute_the_rows_resumed)
        ))


@pytest.mark.unit
def test_the_wait_on_a_blind_spot_waits_for_its_metrics_to_be_read_again() -> None:
    # No level was read while its minutes were missing, so none is left to be
    # still at: said as one, the wait promised a reading nobody took, and the
    # look that settles it asks whether the metrics can be read again.
    Scenario() \
        .given(
            published := _a_page_listening(),
            some_old_state := False
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=_metrics_whose_rows_return_in_the_actions_own_minute(),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                incident_id=_SOME_INCIDENT_ID,
                publisher=published.append,
                undo=an_undo_that_put_it_back(DONT_CARE_FLAG)
            )
        ) \
        .then(
            _the_wait_waits_for_its_metrics_to_be_read_again(published, expected=True)
        )


@pytest.mark.unit
def test_the_wait_on_a_service_that_was_watched_waits_for_a_level() -> None:
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: _an_action_is_taken(
                publisher=published.append, metrics=a_recovered_window()
            )
        ) \
        .then(
            _the_wait_waits_for_its_metrics_to_be_read_again(published, expected=False)
        )


@pytest.mark.unit
def test_readings_returning_confirms_the_action_that_restored_them() -> None:
    # The sight came back, which is the whole of what the action was for. Confirmed
    # on the minutes existing rather than on their levels - they happen to be calm
    # here, and the next case is the one that proves the levels are not what
    # decided it. Calm, they are no finding, and none is reported.
    no_departure_is_reported = "depart from the service's baseline"

    Scenario() \
        .given(
            some_old_state := False,
            the_readings_come_back := a_window_whose_readings_return_at(CALM_RATE)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=metrics_reading(the_readings_come_back),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_detail_does_not_mention(no_departure_is_reported)
        ))


@pytest.mark.unit
def test_readings_that_return_unwell_still_confirm_the_sight_was_restored() -> None:
    # The case the levels rule gets wrong. The minutes came back departed - the
    # shop is unwell for some reason nobody could have seen until now, because
    # until now nobody could see anything. Judged on levels this refutes, which
    # undoes the revert, blinds the shop again, and strikes off the one cause that
    # was right. What was mitigated was the blindness, and the blindness is over.
    #
    # Confirmed, and the departure said beside it rather than swallowed: the
    # first anybody has seen of those minutes is this walk, so a verdict that
    # stayed silent about them would close the incident on a shop still unwell.
    the_departure_is_reported = "depart from the service's baseline"

    Scenario() \
        .given(
            some_old_state := False,
            the_readings_come_back_bad := a_window_whose_readings_return_at(
                FAILING_RATE
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=metrics_reading(the_readings_come_back_bad),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_detail_mentions(the_departure_is_reported)
        ))


@pytest.mark.unit
def test_a_departure_from_before_the_blind_spot_is_not_reported_as_what_the_sight_came_back_to(
) -> None:
    # The service wobbled for two minutes long before the blind spot began, and
    # came back calm. The only departure in the window is that old one, and it
    # says nothing about the minutes the sight returned to - so the verdict
    # carries no finding about them.
    no_departure_is_reported = "depart from the service's baseline"
    a_wobble_begins = 2
    a_wobble_lasts = _some_thresholds().persistence_minutes
    returned = CALM_MINUTES + FAILING_MINUTES
    the_calm_minutes_before = {minute: CALM_RATE for minute in range(CALM_MINUTES)}
    the_wobble = {minute: FAILING_RATE
                  for minute in range(a_wobble_begins, a_wobble_begins + a_wobble_lasts)}

    Scenario() \
        .given(
            some_old_state := False,
            the_readings_come_back_calm := a_window_of_minutes(
                the_calm_minutes_before | the_wobble
                | {returned: CALM_RATE, returned + 1: CALM_RATE}
            )
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                fetch_metrics=metrics_reading(the_readings_come_back_calm),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_detail_does_not_mention(no_departure_is_reported)
        ))


@pytest.mark.unit
def test_an_onset_whose_minutes_were_all_read_is_judged_on_the_levels_as_before() -> None:
    # The guard that keeps the rule vacuous everywhere else. An incident may carry
    # a stated onset and still have been watched throughout - silent data
    # corruption is exactly that, a window with every minute present and flat - and
    # such an incident is judged on its levels as it always was. What selects the
    # new rule is the minutes being missing, never the onset being stated.
    Scenario() \
        .given(
            some_old_state := False,
            the_service_never_recovers := a_still_failing_window()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                onset=THE_ONSET,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=(set_state := _a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    ))
                ),
                fetch_metrics=metrics_reading(the_service_never_recovers),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


def _a_platform_that_has_stopped_applying_it() -> Callable[[], Arrival]:
    """A platform reporting, every time it is asked, that it is not converging
    this change.

    Every time rather than once, because the claim is that the loop stops on the
    answer rather than that it happened to be asked at the right moment.
    """
    return lambda: Arrival.WILL_NOT_ARRIVE


def _a_platform_that_takes_two_passes_to_apply_it() -> Callable[[], Arrival]:
    """Still arriving, still arriving, then arrived - and arrived from then on."""
    answers = iter([Arrival.STILL_ARRIVING, Arrival.STILL_ARRIVING])

    return lambda: next(answers, Arrival.ARRIVED)


def _a_platform_unreadable_once_then_applying_it() -> Callable[[], Arrival]:
    """A read of the rollout that fails once - the read tier timing out on the
    platform - and answers arrived from then on."""
    failures = iter([McpToolError(DONT_CARE_ARRIVAL_FAILURE)])

    def arrival() -> Arrival:
        failure = next(failures, None)

        if failure is not None:
            raise failure

        return Arrival.ARRIVED

    return arrival


def _a_platform_nobody_can_read() -> Callable[[], Arrival]:
    """A read of the rollout that fails every time it is asked."""
    def arrival() -> Arrival:
        raise McpToolError(DONT_CARE_ARRIVAL_FAILURE)

    return arrival


def _the_service_read_in_turn(*answers: list[MetricBucket] | Exception) -> MagicMock:
    """The service read once per answer, in order, sticking at the last - as the
    clocks here stick - and raising an answer that is a failure."""
    remaining = list(answers)

    def read(*, rule: str | None) -> list[MetricBucket]:
        answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

        if isinstance(answer, Exception):
            raise answer

        return answer

    fetch_metrics: MagicMock = create_autospec(MetricsFetcher, instance=True, side_effect=read)

    return fetch_metrics


def _the_looks_published_number(published: list[IncidentEvent],
                                expected: int) -> Assertion[Outcome]:
    """That exactly this many looks at the service were published.

    The ordering assertion, counted rather than inspected: a loop that judged
    while the change was still arriving would publish a look per pass, so the
    count is what says the passes before arrival took none.
    """
    def assertion(_outcome: Outcome) -> bool:
        looks = [event for event in published if isinstance(event, RecoveryChecked)]
        if len(looks) != expected:
            raise AssertionError(
                f"Expected [{expected}] looks at the service, got [{len(looks)}]."
            )

        return True

    return assertion


def _an_action_is_taken(metrics: list[MetricBucket],
                        publisher: Any = None,
                        clock: Callable[[], datetime] | None = None,
                        incident_id: str | None = _SOME_INCIDENT_ID) -> Outcome:
    """One action taken, with only the narration left to vary.

    The publisher is passed only when a test supplies one, so that the default
    - narrating to nobody - is the real default rather than one this rewrites.
    """
    keywords = {"publisher": publisher} if publisher is not None else {}

    return take_action(
        an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
        settings=_some_mitigation_settings(),
        thresholds=_some_thresholds(),
        incident_id=incident_id,
        plan=DONT_CARE_PLAN,
        acted_from=_CLAIMED_AT,
        writes=the_writes(
            set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
        ),
        fetch_metrics=metrics_reading(metrics),
        now=clock or a_clock_frozen_at(ACTION_TIME),
        sleep=dont_care_sleep,
        undo=an_undo_that_put_it_back(DONT_CARE_FLAG),
        **keywords
    )


def _a_restarter_bringing_up(service: str) -> MagicMock:
    """Answers as the real restarter does - with the process that came up.

    The start time it reports is arbitrary here: what makes a restart checkable
    is that it *moved*, and the tier that performed it is the only thing in a
    position to have waited for that. By the time an outcome is being judged,
    the question is what the service did next.
    """
    dont_care_start_time = 1_756_000_600.0
    restart: MagicMock = create_autospec(ServiceRestarter, instance=True)
    restart.return_value = RestartedService(
        service=service, process_start_time_seconds=dont_care_start_time
    )

    return restart


def _a_flag_setter_changing_from(flag: str, *, was_enabled: bool) -> MagicMock:
    """Answers as the real write does - with the descriptor that would put the
    change back."""
    set_state: MagicMock = create_autospec(PlannedFlagSetter, instance=True)
    set_state.return_value = an_undo_descriptor_for(flag, was_enabled=was_enabled)

    return set_state


def _a_flag_setter_that_cannot_write(failure: str) -> MagicMock:
    """The provider refuses the write, so the flag never moved."""
    set_state: MagicMock = create_autospec(PlannedFlagSetter, instance=True)
    set_state.side_effect = RuntimeError(failure)

    return set_state


def _a_restarter_whose_answer_was_lost() -> MagicMock:
    """The tier was asked to restart and never answered, and the transport
    would not ask a second time."""
    restart: MagicMock = create_autospec(ServiceRestarter, instance=True)
    restart.side_effect = LostAfterSending(DONT_CARE_WHAT_THE_TRANSPORT_SAID)

    return restart


def _a_discard_whose_answer_was_lost() -> MagicMock:
    """The tier was asked to discard and never answered, and the transport
    would not ask a second time."""
    discarding: MagicMock = create_autospec(CacheEntryDiscarder, instance=True)
    discarding.side_effect = LostAfterSending(DONT_CARE_WHAT_THE_TRANSPORT_SAID)

    return discarding


def _a_roller_whose_answer_was_lost() -> MagicMock:
    """The tier was asked to roll back and never answered, and the transport's
    second asking got no answer either."""
    roll_back: MagicMock = create_autospec(DeploymentRoller, instance=True)
    roll_back.side_effect = LostAfterSending(DONT_CARE_WHAT_THE_TRANSPORT_SAID)

    return roll_back


def _a_flag_setter_told_the_run_was_lost() -> MagicMock:
    """The write tier refuses the write: the run is a newer claim's."""
    set_state: MagicMock = create_autospec(PlannedFlagSetter, instance=True)
    set_state.side_effect = RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN)

    return set_state


def _a_flag_setter_that_cannot_put_it_back(flag: str, failure: str) -> MagicMock:
    """Setting the flag works; putting it back is what fails."""
    set_state: MagicMock = create_autospec(PlannedFlagSetter, instance=True)
    set_state.side_effect = [an_undo_descriptor_for(flag), RuntimeError(failure)]

    return set_state


def _an_undo_that_restores(flag: str) -> MagicMock:
    undo: MagicMock = create_autospec(UndoChange, instance=True)
    undo.return_value = UndoAttempt(
        subject=flag, outcome=Undone.RESTORED, detail=f"flag [{flag}] was put back"
    )

    return undo


def _an_undo_answering(outcome: Undone,
                       *, automated_sync_put_back: bool | None = None) -> MagicMock:
    """An undo that found this, about a change whose subject nothing reads."""
    undo: MagicMock = create_autospec(UndoChange, instance=True)
    undo.return_value = UndoAttempt(
        subject=DONT_CARE_FLAG, outcome=outcome, detail="dont care what it found",
        automated_sync_put_back=automated_sync_put_back
    )

    return undo


def _metrics_that_never_recover() -> MagicMock:
    """A reader that would go on answering "still failing" for as long as it
    is asked - so what a test measures is how many times it was asked."""
    fetch_metrics: MagicMock = create_autospec(MetricsFetcher, instance=True)
    fetch_metrics.side_effect = [a_still_failing_window(), a_still_failing_window()]

    return fetch_metrics


def _metrics_whose_rows_return_in_the_actions_own_minute() -> MagicMock:
    """The one window the existing blind-spot cases cannot express.

    `a_window_whose_readings_return_at` restores its rows at the first whole
    minute and the one after it, so the minute the action fell inside stays
    absent and the span that measures whether anything was ever seen never
    contains it. Here it does: the rollback lands mid-minute and that minute is
    the first to carry a row again, which is what actually happens when the thing
    being restored is the reporting itself.

    Two looks, because the first cannot settle anything. A row in the action's own
    minute is aggregated over seconds either side of the change, so it is evidence
    about neither state and the wait has to go round again - and the second look
    is where the first whole minute finally exists.
    """
    the_blind_minutes = {minute: CALM_RATE for minute in range(CALM_MINUTES)}
    # Offsets rather than instants, and these two are the whole of the case. 10 is
    # the minute `ACTION_TIME` falls inside, 11 is the first that wholly follows
    # it. Derived from the window's own shape so they move with it.
    acted_in = CALM_MINUTES + FAILING_MINUTES - 1
    first_whole = acted_in + 1

    fetch_metrics: MagicMock = create_autospec(MetricsFetcher, instance=True)
    fetch_metrics.side_effect = [
        a_window_of_minutes(the_blind_minutes | {acted_in: CALM_RATE}),
        a_window_of_minutes(
            the_blind_minutes | {acted_in: CALM_RATE, first_whole: CALM_RATE}
        )
    ]

    return fetch_metrics


def _metrics_whose_rows_return_from_the_claim_s_minute() -> MagicMock:
    """A blind spot whose rows come back from the minute the action was claimed
    in, though the write answered in the next.

    The first look carries the claim's minute and nothing after it: whatever it
    holds, the minute a verdict is read from - the first that wholly followed
    the answer - is not there yet. The second carries the answer's minute and
    that one.
    """
    the_blind_minutes = {minute: CALM_RATE for minute in range(CALM_MINUTES)}
    # Offsets rather than instants, derived from the window's shape so they move
    # with it: the minute ACTION_TIME falls inside, which is the claim's, the one
    # the answer came back in, and the first that wholly followed the answer.
    claimed_in = CALM_MINUTES + FAILING_MINUTES - 1
    answered_in = claimed_in + 1
    first_whole = answered_in + 1

    fetch_metrics: MagicMock = create_autospec(MetricsFetcher, instance=True)
    fetch_metrics.side_effect = [
        a_window_of_minutes(the_blind_minutes | {claimed_in: CALM_RATE}),
        a_window_of_minutes(the_blind_minutes | {claimed_in: CALM_RATE,
                                                 answered_in: CALM_RATE,
                                                 first_whole: CALM_RATE})
    ]

    return fetch_metrics


def _metrics_read_after_the_onset_and_before_the_claim_s_minute() -> MagicMock:
    """A window the incident was watched through, never departing: a calm row
    after the onset and before the minute the action was claimed in, and the
    claim's minute itself."""
    the_calm_minutes = {minute: CALM_RATE for minute in range(CALM_MINUTES)}
    # The minute after the onset's, and the claim's.
    watched_in = CALM_MINUTES + 1
    claimed_in = CALM_MINUTES + FAILING_MINUTES - 1

    fetch_metrics: MagicMock = create_autospec(MetricsFetcher, instance=True)
    fetch_metrics.side_effect = [
        a_window_of_minutes(the_calm_minutes | {watched_in: CALM_RATE, claimed_in: CALM_RATE})
    ]

    return fetch_metrics


def _metrics_recovering_only_after_the_action() -> MagicMock:
    """The first look ends at the action, so no whole minute has followed it
    yet; the second carries one, and only then can a verdict be read."""
    fetch_metrics: MagicMock = create_autospec(MetricsFetcher, instance=True)
    fetch_metrics.side_effect = [a_window_ending_at_the_action(), a_recovered_window()]

    return fetch_metrics


def _metrics_whose_readings_return_on_the_second_look() -> MagicMock:
    """A blind spot on its first pass, and the rows back on its second.

    The first look carries nothing from the onset onwards, the action included,
    so the minute a verdict would be read from does not exist yet - which is
    every blind spot's first pass and not an edge of one. The second carries the
    minutes that returned.

    Two looks rather than one, because what the case is about is the pass in
    between: the wait has to still be waiting after the first. A single-window
    reader cannot tell a loop that kept watching from one that settled, since
    both would answer the same thing however many times they were asked.
    """
    fetch_metrics: MagicMock = create_autospec(MetricsFetcher, instance=True)
    fetch_metrics.side_effect = [
        a_window_that_stops_at_the_onset(),
        a_window_whose_readings_return_at(CALM_RATE)
    ]

    return fetch_metrics


def _a_page_listening() -> list[IncidentEvent]:
    """Somewhere for the narration to land, so a test can read it back."""
    return []


def _the_verdict_matches(other: Outcome) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome.verdict is not other.verdict:
            raise AssertionError(
                f"Expected the same verdict either way, got [{outcome.verdict}] "
                f"with a listener and [{other.verdict}] without."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_discard_is_confirmed_by_its_receipt_where_no_series_ever_moved() -> None:
    # The third way an attempt is settled, and the only one available here. No
    # series departed, so there is nothing to have recovered from and nothing a
    # level could show coming back down - and the store's own count is a
    # statement about the world rather than a platform's acknowledgement.
    #
    # The clock is frozen on purpose: a receipt is in hand the moment the action
    # returns, so a verdict that needed the wait to run out would be waiting on a
    # window that can never answer.
    some_keys = (SOME_CACHE_KEY, "io-shop:summary:shopper-7")

    Scenario() \
        .given(
            the_store_found_both_of_them := a_discard_removing(len(some_keys))
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_discard_of(SOME_APPLICATION, some_keys)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(discard=the_store_found_both_of_them),
                fetch_metrics=metrics_reading(a_window_that_never_departed()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_detail_does_not_mention("no longer at the incident's level")
        ))


@pytest.mark.unit
def test_a_discard_is_confirmed_by_its_receipt_where_nothing_is_published() -> None:
    # The case above asked this of a window whose series were flat. This asks it
    # of the window a service in this state actually serves: none at all. An
    # incident that moves no series is an incident nothing publishes minutes
    # about, and a window with no minutes in it is not a window that disagrees -
    # it is a window with nothing to say.
    #
    # Read as disagreement, it refuted the one kind of action whose own answer
    # settles it. The slice from the onset up to the action is empty, so the
    # sight read as absent for a service that is fully observed, and the receipt
    # sat behind that measurement and was never reached. The onset is stated
    # because stating it is what makes the slice askable at all: an undated
    # incident takes the other path, which is why five discard cases and a green
    # suite never saw this.
    some_keys = (SOME_CACHE_KEY, "io-shop:summary:shopper-7")

    Scenario() \
        .given(
            the_store_found_both_of_them := a_discard_removing(len(some_keys))
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_discard_of(SOME_APPLICATION, some_keys)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(discard=the_store_found_both_of_them),
                fetch_metrics=metrics_reading([]),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                onset=THE_ONSET
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            # What confirmed it, and not merely that something did. Every minute
            # of a window holding no departure counts as recovered, so the
            # recovery rule reaches CONFIRMED here too - a case asserting the
            # verdict alone would stay green with the receipt still gated, which
            # is the hole this closes rather than the one it reports.
            _the_detail_mentions("the store reported what it removed"),
            _the_detail_does_not_mention("no longer at the incident's level")
        ))


@pytest.mark.unit
def test_a_restart_is_not_confirmed_by_a_window_nobody_published() -> None:
    # The guard on the case above, and why its rule still asks about the
    # departure instead of dropping the question. A restart reports that a
    # request was taken and nothing about what changed, so an empty window owes
    # it nothing: there is no receipt to settle it and no level to settle it
    # with, and confirming it would close an incident on no evidence at all.
    #
    # Asserted as "not confirmed" rather than as a verdict of its own, because
    # which of the other two it should be is a separate question about a window
    # that answered and said nothing - and pinning one here would make this case
    # fail when that question is answered.
    Scenario() \
        .given(
            dont_care_undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_restarting(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    restart=_a_restarter_bringing_up(SOME_APPLICATION)
                ),
                fetch_metrics=metrics_reading([]),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=dont_care_undo,
                onset=THE_ONSET
            )
        ) \
        .then(all_of(
            _the_verdict_is_not(Verdict.CONFIRMED),
            _the_detail_does_not_mention("the store reported what it removed")
        ))


@pytest.mark.unit
def test_a_refuted_discard_puts_nothing_back_and_says_no_undo_was_owed() -> None:
    # The third silence, and it means what neither of the others does. A restart
    # puts nothing back because it changed nothing to put back; a rollback puts
    # something back because what it replaced is worth restoring. This changed
    # something real - figures are gone from the store - and still owes no undo,
    # because the figures were a copy of records it never touched.
    #
    # So the restart's words are false here, which is the whole of what this
    # pins. "There was nothing to put back" tells a reader the action was inert,
    # and the next person deciding whether to look at the cache would be told
    # Argus had never been in it.
    #
    # Refuted rather than confirmed from the receipt, because this window
    # departed. A discard is settled by its own answer only where no series ever
    # moved; where one moved and did not come back, the discard is an
    # explanation the evidence has not borne out, like any other.
    dont_care_count = 1

    Scenario() \
        .given(
            nothing_was_put_back := an_undo_nobody_calls()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_discard_of(SOME_APPLICATION, (SOME_CACHE_KEY,))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(discard=a_discard_removing(dont_care_count)),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=nothing_was_put_back
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _no_undo_was_asked_for(nothing_was_put_back),
            _there_is_nothing_to_put_back(),
            _the_detail_mentions("no undo was owed"),
            _the_detail_does_not_mention("nothing to put back")
        ))


@pytest.mark.unit
def test_a_restart_is_not_confirmed_by_a_window_that_never_departed() -> None:
    # The hole this whole change exists to close, and the one outcome worse than
    # escalating. A walk that read this incident as a leak restarts the shop,
    # reads a window that never departed, and - because every minute of such a
    # window counts as recovered - closes it `MITIGATED` with every page still
    # wrong. The restart reports nothing about what it changed, so there is no
    # receipt to settle it either, and the honest answer is that nothing here
    # confirms anything.
    Scenario() \
        .given(
            the_shop_was_restarted := _a_restarter_bringing_up(SOME_APPLICATION)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_restarting(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(restart=the_shop_was_restarted),
                fetch_metrics=metrics_reading(a_window_that_never_departed()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            _the_verdict_is_not(Verdict.CONFIRMED),
            _the_detail_does_not_mention("no longer at the incident's level"),
            _the_detail_does_not_mention("answer")
        ))


@pytest.mark.unit
def test_a_verdict_reached_on_the_actions_own_receipt_announces_no_wait() -> None:
    # The receipt settles the action on the first window that comes back, and
    # reads no minute to do it. Announced, the page said it was waiting "from
    # 15:04 - up to 104s" and gave the verdict 44 ms later, judged from no minute
    # at all.
    dont_care_count = 1

    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(_a_discard_of(SOME_APPLICATION, (SOME_CACHE_KEY,))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(discard=a_discard_removing(dont_care_count)),
                fetch_metrics=metrics_reading([]),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                onset=THE_ONSET,
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_verdict_on_a_window_that_never_departed_announces_no_wait() -> None:
    # The other verdict that reads no minute since the action: nothing departed,
    # so nothing could come back, and no wait was ever under way.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_restarting(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(restart=_a_restarter_bringing_up(SOME_APPLICATION)),
                fetch_metrics=metrics_reading(a_window_that_never_departed()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_measured_onset_is_still_judged_on_the_levels_it_always_was() -> None:
    # The half that must not move. Everything above is about a window with no
    # departure in it; this is a window with one, and asking whether it holds a
    # departure changes nothing about how it is judged - the service left its
    # baseline, came back, and the verdict is read off that as it always was.
    Scenario() \
        .given(
            the_shop_was_restarted := _a_restarter_bringing_up(SOME_APPLICATION)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_restarting(SOME_APPLICATION)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=None,
                acted_from=_CLAIMED_AT,
                writes=the_writes(restart=the_shop_was_restarted),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_detail_mentions("the service was no longer at the incident's level"),
            _the_detail_does_not_mention("baseline"),
            _the_reason_is("the service was no longer at the incident's level")
        ))


def _every_action_is(kind: ActionKind[Any, Any]) -> KindOf:
    """Whichever action is taken, this kind takes it - so a case about what
    taking an action does with a kind need not depend on how a real one words
    anything."""
    def kinds(action: Action, /) -> ActionKind[Any, Any]:
        return kind

    return kinds


def _every_change_is(kind: UndoableKind[Any]) -> UndoingKindOf:
    """Whichever change was made, this kind puts it back - `_every_action_is`,
    for the other seam."""
    def undoing_kinds(descriptor: UndoDescriptor, /) -> UndoableKind[Any]:
        return kind

    return undoing_kinds


def _a_kind_that_did(said: str, undo_descriptor: UndoDescriptor | None) -> MagicMock:
    """A kind whose write went through, answering with these words for it."""
    kind: MagicMock = create_autospec(ActionKind, instance=True)
    kind.perform.return_value = Performed(said=said, undo_descriptor=undo_descriptor)

    return kind


def _a_kind_putting_it_back_as(ending: str) -> MagicMock:
    """A kind that ends the sentence of a change put back with these words."""
    kind: MagicMock = create_autospec(UndoableKind, instance=True)
    kind.put_back_as.return_value = ending

    return kind


def _a_kind_that_cannot(failure: Exception, intent: str) -> MagicMock:
    """A kind whose write raised `failure`, as the tier raised it, and these words
    for what it would have done."""
    kind: MagicMock = create_autospec(ActionKind, instance=True)
    kind.perform.side_effect = failure
    kind.intent.return_value = intent

    return kind


def _the_kind_performed(kind: MagicMock,
                        action: Action,
                        plan: Planned[Any] | None,
                        writes: PerformingWrites) -> Assertion[Outcome]:
    def assertion(dont_care_outcome: Outcome) -> bool:
        if kind.perform.call_args_list != [call(action, plan, writes)]:
            raise AssertionError(
                f"Expected the kind to perform [{action}] once from the plan and over "
                f"the writes it was handed, got {kind.perform.call_args_list}"
            )

        return True

    return assertion


def _the_kind_was_asked_how_it_put_back(kind: MagicMock,
                                        undo_descriptor: UndoDescriptor) -> Assertion[Outcome]:
    def assertion(dont_care_outcome: Outcome) -> bool:
        if kind.put_back_as.call_args_list != [call(undo_descriptor)]:
            raise AssertionError(
                f"Expected the kind to be asked once how [{undo_descriptor}] was put "
                f"back, got {kind.put_back_as.call_args_list}"
            )

        return True

    return assertion


def _the_detail_opens_with(expected: str) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if not outcome.detail.startswith(expected):
            raise AssertionError(
                f"Expected the detail to open with [{expected}], got [{outcome.detail}]."
            )

        return True

    return assertion


def _the_detail_closes_with(expected: str) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if not outcome.detail.endswith(expected):
            raise AssertionError(
                f"Expected the detail to close with [{expected}], got [{outcome.detail}]."
            )

        return True

    return assertion


def _there_is_nothing_to_put_back() -> Assertion[Outcome]:
    """No descriptor at all, rather than one nobody can act on.

    A withdrawal hours later reads this field and does what it says. An empty
    descriptor would be a hole every reader had to interpret; an absent one
    cannot be misread.
    """
    def assertion(outcome: Outcome) -> bool:
        if outcome.undo_descriptor is not None:
            raise AssertionError(
                f"Expected the outcome to carry no way back, and it carried "
                f"[{outcome.undo_descriptor}]."
            )

        return True

    return assertion


def _no_undo_was_asked_for(undo: MagicMock) -> Assertion[Outcome]:
    """The undo seam never reached, where the action owes no undo.

    Distinct from a change left in place because nothing was measured, which is
    what `_nothing_was_put_back_through` is about. Here the service was read and
    the hypothesis was refuted, and the undo is still not called - not because
    Argus cannot put this change back safely, but because putting it back would
    mean writing the stale figures in again, which is recreating the incident.
    """
    def assertion(_outcome: Outcome) -> bool:
        if undo.call_count != 0:
            raise AssertionError(
                f"Expected a refuted action owing no undo to ask for none, and "
                f"the undo was called [{undo.call_count}] times."
            )

        return True

    return assertion


def _the_flag_was_set_to(set_state: MagicMock,
                         flag: str,
                         *, enabled: bool) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        (planned,) = set_state.call_args.args
        written = set_state.call_args.kwargs["enabled"]

        if (planned.descriptor.flag, written) != (flag, enabled):
            raise AssertionError(
                f"Expected flag [{flag}] to be set to [{enabled}], "
                f"got {set_state.call_args}."
            )

        return True

    return assertion


def _the_flag_was_written_from(set_state: MagicMock,
                               plan: Planned[Any],
                               *, enabled: bool) -> Assertion[Outcome]:
    """The action's own write, last: handed the plan the claim carries and the
    state asked for - where `_the_flag_was_set_to` is a put-back, handed a plan
    of the flag worked out as it is put back, and the state it is put back to."""
    def assertion(_outcome: Outcome) -> bool:
        if set_state.call_args != call(plan, enabled=enabled):
            raise AssertionError(
                f"Expected the flag written from [{plan}] to [{enabled}], "
                f"got {set_state.call_args}."
            )

        return True

    return assertion


def _the_flag_was_written_to(set_state: MagicMock, times: int) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if set_state.call_count != times:
            raise AssertionError(
                f"Expected the flag to be written [{times}] times, "
                f"got [{set_state.call_count}]."
            )

        return True

    return assertion


def _the_undo_carried_is(expected: UndoDescriptor) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome.undo_descriptor != expected:
            raise AssertionError(
                f"Expected the outcome to carry [{expected}], "
                f"got [{outcome.undo_descriptor}]."
            )

        return True

    return assertion


def _the_change_was_put_back_through(undo: MagicMock) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if undo.call_count != 1:
            raise AssertionError(
                f"Expected the refuted change to be put back once through the "
                f"undo given, got [{undo.call_count}] calls."
            )

        return True

    return assertion


def _the_detail_mentions(expected: str) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if expected not in outcome.detail:
            raise AssertionError(
                f"Expected the detail to mention [{expected}], "
                f"got [{outcome.detail}]."
            )

        return True

    return assertion


def _why_it_was_not_performed_is(expected: str | None) -> Assertion[Outcome]:
    """The tier's own sentence for an attempt that ended before its write,
    carried apart from the sentence that says it - for the candidate's row and
    the line, which keep the reason and not the rest."""
    def assertion(outcome: Outcome) -> bool:
        if outcome.not_performed_because != expected:
            raise AssertionError(
                f"Expected the outcome to say it was not performed because "
                f"[{expected}], got [{outcome.not_performed_because}]."
            )

        return True

    return assertion


def _putting_it_back_is_carried_as(expected: Undone,
                                   said: str) -> Assertion[Outcome]:
    """What the undo did, and its own words for it, carried apart from the
    detail - for the action's row and the verdict's line."""
    def assertion(outcome: Outcome) -> bool:
        if outcome.undone is not expected or said not in (outcome.undone_detail or ""):
            raise AssertionError(
                f"Expected the outcome to carry the undo as [{expected}] saying "
                f"[{said}], got [{outcome.undone}] saying [{outcome.undone_detail}]."
            )

        return True

    return assertion


def _whether_its_sync_came_back_is_carried_as(*, expected: bool | None) -> Assertion[Outcome]:
    """What the undo said of the sync Argus suspended, carried for the action's
    row, which keeps which half of a put-back came back."""
    def assertion(outcome: Outcome) -> bool:
        if outcome.automated_sync_put_back is not expected:
            raise AssertionError(
                f"Expected the outcome to carry whether its sync was put back as "
                f"[{expected}], got [{outcome.automated_sync_put_back}]."
            )

        return True

    return assertion


def _the_reason_is(expected: str | None) -> Assertion[Outcome]:
    """What the verification wait judged, carried apart from the sentence that
    says it - for a later round, which is told the reason and not the rest."""
    def assertion(outcome: Outcome) -> bool:
        if outcome.because != expected:
            raise AssertionError(
                f"Expected the outcome to carry the reason [{expected}], "
                f"got [{outcome.because}]."
            )

        return True

    return assertion


def _the_detail_does_not_mention(forbidden: str) -> Assertion[Outcome]:
    """What a reader must not be shown, asserted rather than assumed.

    A detail reaches a timeline, a postmortem and a Slack line, and words there
    saying what the outcome does not are read by a person as having happened.
    """
    def assertion(outcome: Outcome) -> bool:
        if forbidden in outcome.detail:
            raise AssertionError(
                f"Expected the detail not to mention [{forbidden}], "
                f"got [{outcome.detail}]."
            )

        return True

    return assertion


def _the_service_was_looked_at(fetch_metrics: MagicMock, times: int) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if fetch_metrics.call_count != times:
            raise AssertionError(
                f"Expected the service to be looked at [{times}] times, "
                f"got [{fetch_metrics.call_count}]."
            )

        return True

    return assertion


def _the_wait_was_announced(published: list[IncidentEvent], times: int) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        announced = [event for event in published if isinstance(event, AwaitingRecovery)]
        if len(announced) != times:
            raise AssertionError(
                f"Expected [{times}] announcements of the wait, got [{len(announced)}]."
            )

        return True

    return assertion


class _AStopDuringALook:
    """A person stopping the walk while one of its looks is being taken -
    wanted until the read given here begins, and withdrawn from then on."""

    def __init__(self) -> None:
        self._landed = False

    def still_wanted(self) -> bool:
        return not self._landed

    def while_reading_the_service(self, window: list[MetricBucket]) -> MetricsFetcher:
        def read(*, rule: str | None) -> list[MetricBucket]:
            self._landed = True
            return window

        return read

    def while_reading_the_rule(self, standing: AlertRuleStanding) -> RuleReader:
        def read(dont_care_rule: str, /) -> AlertRuleStanding:
            self._landed = True
            return standing

        return read


class _ReadsThatTakeAnHour:
    """A clock that moves only while the service or its rule is being read, and
    an hour each time - past any deadline a sane configuration allows.

    What the clocks above cannot say. A clock read in turn answers the same
    whether the wait read it before a look or after one, and that difference is
    the whole of the cases using this: a look asked before the deadline and
    answered after it was asked in time.
    """

    def __init__(self, start: datetime) -> None:
        self._moment = start

    def now(self) -> datetime:
        return self._moment

    def reading_the_service(self, *answers: list[MetricBucket] | Exception) -> MagicMock:
        """The service read once per answer, in order, sticking at the last."""
        remaining = list(answers)

        def read(*, rule: str | None) -> list[MetricBucket]:
            self._moment += timedelta(hours=1)
            answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

            if isinstance(answer, Exception):
                raise answer

            return answer

        fetch_metrics: MagicMock = create_autospec(
            MetricsFetcher, instance=True, side_effect=read
        )

        return fetch_metrics

    def reading_the_rule(self, *answers: AlertRuleStanding | Exception) -> RuleReader:
        """The rule read once per answer, in order, sticking at the last."""
        remaining = list(answers)

        def read(dont_care_rule: str, /) -> AlertRuleStanding:
            self._moment += timedelta(hours=1)
            answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

            if isinstance(answer, Exception):
                raise answer

            return answer

        return cast(RuleReader, create_autospec(RuleReader, side_effect=read))


def _nothing_about_the_wait_was_said(published: list[IncidentEvent]) -> Assertion[Outcome]:
    """No announcement of the wait and no look's finding - what the page and
    the thread are told while a wait is under way."""
    def assertion(_outcome: Outcome) -> bool:
        said = [type(event).__name__ for event in published
                if isinstance(event, AwaitingRecovery | RecoveryChecked)]

        if said:
            raise AssertionError(
                f"Expected nothing said about the wait once it was withdrawn, and "
                f"it said {said}."
            )

        return True

    return assertion


def _the_wait_will_judge_from(published: list[IncidentEvent],
                              minute: str) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        announced = next(
            event for event in published if isinstance(event, AwaitingRecovery)
        )
        if announced.from_minute != minute:
            raise AssertionError(
                f"Expected the wait to judge from [{minute}], "
                f"got [{announced.from_minute}]."
            )

        return True

    return assertion


def _the_wait_allowed(published: list[IncidentEvent],
                      seconds: float) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        announced = next(
            event for event in published if isinstance(event, AwaitingRecovery)
        )
        if announced.seconds_allowed != seconds:
            raise AssertionError(
                f"Expected the wait to allow [{seconds}]s, "
                f"got [{announced.seconds_allowed}]s."
            )

        return True

    return assertion


def _the_wait_waits_for_its_metrics_to_be_read_again(published: list[IncidentEvent],
                                                    *, expected: bool) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        announced = next(
            event for event in published if isinstance(event, AwaitingRecovery)
        )
        if announced.until_read_again != expected:
            raise AssertionError(
                f"Expected the wait to wait for the metrics to be read again to be "
                f"[{expected}], got [{announced.until_read_again}]."
            )

        return True

    return assertion


def _said_of(event: IncidentEvent) -> _Said | None:
    """The line `event` is in a wait's narration, or `None` for an event that
    is not one."""
    match event:
        case AwaitingRecovery():
            return _Said(AwaitingRecovery, until_read_again=event.until_read_again)
        case RecoveryChecked():
            return _Said(RecoveryChecked, read_again=event.read_again)
        case RetrievalUnanswered():
            return _Said(RetrievalUnanswered, what_was_asked=event.what_was_asked)
        case _:
            return None


def _the_wait_said(published: list[IncidentEvent],
                   expected: tuple[_Said, ...]) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        said = tuple(line for line in (_said_of(event) for event in published)
                     if line is not None)

        if said != expected:
            raise AssertionError(
                f"Expected the wait to say {expected}, in that order, and it said {said}"
            )

        return True

    return assertion


def _each_look_reported(published: list[IncidentEvent],
                        *, recoveries: tuple[bool, ...]) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        checked = [event for event in published if isinstance(event, RecoveryChecked)]
        reported = tuple(event.recovered for event in checked)

        if reported != recoveries:
            raise AssertionError(
                f"Expected the looks to report {recoveries}, got {reported}."
            )

        return True

    return assertion


def _the_looks_saw_no_minute(published: list[IncidentEvent],
                             *, expected: tuple[bool, ...]) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        saw = tuple(event.saw_no_minute for event in published
                    if isinstance(event, RecoveryChecked))

        if saw != expected:
            raise AssertionError(
                f"Expected each look's having seen no minute to be {expected}, got {saw}."
            )

        return True

    return assertion


def _the_recovery_was_recorded_at(published: list[IncidentEvent],
                                  minute: str) -> Assertion[Outcome]:
    """The look that confirmed carries the minute the metrics say the service
    came back at.

    Asked of that look rather than of all of them, because it is the only one
    with a minute to carry: a look that found the service still failing has
    nothing to date, and one that answers a minute anyway is answering about a
    recovery it did not see.
    """
    def assertion(_outcome: Outcome) -> bool:
        confirmed = [
            event
            for event in published
            if isinstance(event, RecoveryChecked) and event.recovered
        ]

        if not confirmed:
            raise AssertionError(
                f"Expected a look reporting recovery at [{minute}], and no look "
                f"reported any."
            )

        if confirmed[-1].recovered_minute != minute:
            raise AssertionError(
                f"Expected the recovery to be recorded at [{minute}], got "
                f"[{confirmed[-1].recovered_minute}]."
            )

        return True

    return assertion


def _the_last_look_saw_the_rows_back_at(published: list[IncidentEvent],
                                        minute: str) -> Assertion[Outcome]:
    """The last look found a blind spot's minutes published again, dated by the
    first of them."""
    def assertion(_outcome: Outcome) -> bool:
        looks = [event for event in published if isinstance(event, RecoveryChecked)]

        if not looks or not looks[-1].read_again:
            raise AssertionError(
                f"Expected the last look to find the rows back, got {looks}."
            )

        if looks[-1].recovered_minute != minute:
            raise AssertionError(
                f"Expected the rows to be found back at [{minute}], got "
                f"[{looks[-1].recovered_minute}]."
            )

        return True

    return assertion


def _nothing_was_narrated(published: list[IncidentEvent]) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if published:
            raise AssertionError(
                f"Expected nothing to be narrated, got {published}."
            )

        return True

    return assertion


def _some_mitigation_settings(reporting_lag_minutes: int = 0) -> MitigationSettings:
    """How Mitigation behaves, as this suite sets it.

    The lookback is named because the window tests turn on it; the wait is
    named because the expiry tests do. The cap is named only
    because the slice requires one - how many attempts a subject is allowed is
    the gate's question, and nothing taken here ever asks it twice. The
    reporting lag is 0 unless a test names it: a source that reports the minute
    in progress, which is what every other case here reads.
    """
    return MitigationSettings(
        mitigation_change_lookback_minutes=60,
        mitigation_verification_timeout_seconds=A_SHORT_WAIT_IN_SECONDS,
        mitigation_attempts_per_subject=1,
        metrics_reporting_lag_minutes=reporting_lag_minutes
    )


def _some_thresholds() -> AnomalyThresholds:
    """Where recovery is judged from - the defaults, stated rather than read."""
    return AnomalyThresholds(
        deviations_from_baseline=3.0,
        persistence_minutes=2,
        recovery_fraction_of_the_rise=0.8
    )


def _a_rollback_of(application: str) -> RollBackDeployment:
    return RollBackDeployment(application=application)


def _a_rollback_descriptor_for(application: str,
                               *, was_syncing_itself: bool = True) -> DeploymentRollbackUndo:
    return DeploymentRollbackUndo(
        application=application,
        was_on_history_id=2,
        was_on_revision=THE_REVISION_IT_WAS_ON,
        was_syncing_itself=was_syncing_itself
    )


def _a_roller_returning(application: str) -> MagicMock:
    """Answers as the real roller does - with the descriptor recording both
    things it changed.

    Both, because rolling a deployment back means suspending the platform's
    own reconciliation first: it refuses otherwise, and would re-apply the
    revision being rolled away from at the next pass.
    """
    roll_back: MagicMock = create_autospec(DeploymentRoller, instance=True)
    roll_back.return_value = _a_rollback_descriptor_for(application)

    return roll_back


def _a_roller_that_cannot_reach_the_platform(failure: str) -> MagicMock:
    """Answers as the tier does when the platform was not there to be asked.

    `PlatformUnreachable` rather than a bare error, because that is what the
    transport raises when a tool refuses as a platform that did not answer - a
    case raising anything else would exercise a failure production cannot
    produce. In the words of the refusal the tier builds rather than words
    written out here, so this stays true if how those words are said changes.
    """
    roll_back: MagicMock = create_autospec(DeploymentRoller, instance=True)
    roll_back.side_effect = PlatformUnreachable(
        an_unreachable_platform(DEPLOYMENT_PLATFORM, failure).words
    )

    return roll_back


def _a_roller_that_cannot(failure: str) -> MagicMock:
    """Answers as the tier does when the rollback itself was refused.

    An ordinary refusal, which is the whole of what it stands for: the same tier
    raises this and an unreachable platform, and only the one that means every
    action through the platform is unavailable is refused as that.
    """
    roll_back: MagicMock = create_autospec(DeploymentRoller, instance=True)
    roll_back.side_effect = McpToolError(failure)

    return roll_back


def _a_pinner_that_cannot_reach_the_platform(failure: str) -> MagicMock:
    """The pin's version of `_a_roller_that_cannot_reach_the_platform`."""
    pin: MagicMock = create_autospec(AutoscalerPinner, instance=True)
    pin.side_effect = PlatformUnreachable(
        an_unreachable_platform(DEPLOYMENT_PLATFORM, failure).words
    )

    return pin


def _a_scale_out_of(application: str) -> ScaleOut:
    return ScaleOut(application=application)


def _a_resize_descriptor_for(application: str) -> ReplicaUndo:
    return ReplicaUndo(
        application=application,
        was_replicas=3,
        replicas_asked_for=6,
        was_syncing_itself=True
    )


def _a_scale_out_planner_answering(plan: Planned[ReplicaUndo]) -> MagicMock:
    planning: MagicMock = create_autospec(ScaleOutPlanner, instance=True)
    planning.return_value = plan

    return planning


def _a_scaler_finding_it_changed_since(finding: str,
                                       left_behind: UndoDescriptor | None = None,
                                       *, performed: bool = False) -> MagicMock:
    """Answers as the transport does when the write tier found the estate
    changed since the plan: its own exception, carrying what this claim's marks
    show already landed - `None` where nothing of this claim's did - and
    whether this claim's own change was among it.

    In the words of the refusal the tier builds rather than words written out
    here, so this stays true if how those words are said changes."""
    scale_out: MagicMock = create_autospec(DeploymentScaler, instance=True)
    scale_out.side_effect = ChangedSince(
        a_change_made_since(finding, left_behind, performed=performed).words, left_behind,
        performed=performed
    )

    return scale_out


def _a_collaborator_raising(spec: type, failure: Exception) -> MagicMock:
    """`spec`, raising `failure` however it is asked."""
    collaborator: MagicMock = create_autospec(spec, instance=True)
    collaborator.side_effect = failure

    return collaborator


def _the_write_was_handed(write: MagicMock, *expected: object) -> Assertion[object]:
    """`call_args_list` compared directly rather than `assert_called_once_with`:
    an autospec of a `Protocol` keeps `self` in its signature, and the assertion
    methods then fail on calls that print identically."""
    def assertion(dont_care_answer: object) -> bool:
        if write.call_args_list != [call(*expected)]:
            raise AssertionError(
                f"Expected it to be asked once for {list(expected)}, got "
                f"{write.call_args_list}"
            )

        return True

    return assertion


def _the_plan_is(expected: Planned[Any] | None) -> Assertion[Planned[Any] | Outcome | None]:
    def assertion(planned: Planned[Any] | Outcome | None) -> bool:
        if planned != expected:
            raise AssertionError(f"Expected the plan [{expected}], got [{planned}].")

        return True

    return assertion


def _the_plan_was_refused() -> Assertion[Planned[Any] | Outcome | None]:
    """An outcome to record in place of the action, rather than a plan to write
    from - or nothing, which would have the walk claim and take an action the
    tier had already refused."""
    def assertion(planned: Planned[Any] | Outcome | None) -> bool:
        if not isinstance(planned, Outcome):
            raise AssertionError(
                f"Expected the plan refused, answered with an outcome, got [{planned}]."
            )

        return True

    return assertion


def _the_change_was_told_once_as_made(happened: list[tuple[str, UndoDescriptor | None]],
                                      undo_descriptor: UndoDescriptor) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        told = [entry for entry in happened if entry[0] == _MADE]
        if told != [(_MADE, undo_descriptor)]:
            raise AssertionError(f"Expected the change told as made once, with "
                                 f"[{undo_descriptor}], got {told}.")

        return True

    return assertion


def _it_carries_nothing_to_put_back() -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome.undo_descriptor is not None:
            raise AssertionError(
                f"Expected an action that was never taken to leave nothing to put "
                f"back, and it carried [{outcome.undo_descriptor}]."
            )

        return True

    return assertion


def _the_flag_was_never_set(set_state: MagicMock) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if set_state.called:
            raise AssertionError(
                f"Expected no flag to be set for an incident nobody wanted any "
                f"more, got {set_state.call_args_list}."
            )

        return True

    return assertion


def _a_pin_of(application: str) -> PinAutoscaler:
    return PinAutoscaler(application=application)


def _a_pinner_with_no_room_left(refusal: str) -> MagicMock:
    """Answers as the tier does when there is nothing left to hold still.

    `ActionExhausted` rather than a bare error, because that is what the transport
    raises when a tool refuses an action as exhausted - a case raising anything
    else would be exercising a failure production cannot produce. In the words of
    the refusal the tier builds rather than words written out here, so this stays
    true if how those words are said changes.
    """
    pin: MagicMock = create_autospec(AutoscalerPinner, instance=True)
    pin.side_effect = ActionExhausted(an_exhausted_action(refusal).words)

    return pin


def _a_roller_that_lost_the_platform_mid_action(failure: str) -> MagicMock:
    """The platform went after reconciliation was suspended.

    The half of the rollback that changed something. What it left behind is one
    boolean, this tier put it there, and the descriptor that puts it back travels
    on the failure - so the caller is told both that the platform is gone and
    that an application is sitting un-reconciled.
    """
    roll_back: MagicMock = create_autospec(DeploymentRoller, instance=True)
    roll_back.side_effect = PlatformUnreachable(
        an_unreachable_platform(
            DEPLOYMENT_PLATFORM, failure, undo_descriptor=WHAT_THE_ROLLBACK_LEFT
        ).words,
        WHAT_THE_ROLLBACK_LEFT
    )

    return roll_back


def _a_roller_refusing_saying_what_it_left(
    failure: str, left_behind: UndoDescriptor | None
) -> MagicMock:
    """Answers as the tier does when the platform said no and the tier can say
    what it left: built as the transport builds it from that refusal."""
    roll_back: MagicMock = create_autospec(DeploymentRoller, instance=True)
    roll_back.side_effect = McpToolError(
        a_refusal_saying_what_it_left(failure, left_behind).words,
        undo_descriptor=left_behind,
        left_behind_known=True
    )

    return roll_back


def _a_roller_failing_with_what_it_left(failure: str,
                                        left_behind: UndoDescriptor) -> MagicMock:
    """Answers as the tier does when a change request's answer was lost after an
    earlier change landed: what it knows it left, and not that it is all."""
    roll_back: MagicMock = create_autospec(DeploymentRoller, instance=True)
    roll_back.side_effect = McpToolError(
        with_what_it_left(failure, left_behind).words,
        undo_descriptor=left_behind,
        left_behind_known=False
    )

    return roll_back


def _what_it_left_is_known(*, expected: bool) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome.left_behind_known is not expected:
            raise AssertionError(
                f"Expected the outcome to say what the attempt left behind is "
                f"{'known' if expected else 'not known'}, and it said "
                f"left_behind_known={outcome.left_behind_known}: [{outcome.detail}]."
            )

        return True

    return assertion


def _it_carries_back(expected: UndoDescriptor) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome.undo_descriptor != expected:
            raise AssertionError(
                f"Expected the outcome to carry {expected!r} as what has to be "
                f"put back, it carried {outcome.undo_descriptor!r}."
            )

        return True

    return assertion


def _a_read_that_fails_once_then_answers(
    window: list[MetricBucket]
) -> MetricsFetcher:
    """A metrics read that raises the first time and answers after.

    The real failure this stands for is a read tier whose tool executed and
    timed out - `McpToolError`, not a refused connection, which is the one the
    transport already retries. Raised as that type rather than a bare
    `Exception` so the test fails if the loop is narrowed to catch something
    else and this stops being the shape that reaches it.
    """
    answered = False

    def read(*, rule: str | None) -> list[MetricBucket]:
        nonlocal answered

        if answered:
            return window

        answered = True
        raise McpToolError(
            "MCP tool call [get_metrics_summary] failed: timed out"
        )

    return read


def _the_unanswered_read_was_said(published: list[IncidentEvent],
                                  minute: str) -> Assertion[Outcome]:
    """One line saying the shop could not be read, for the minute being judged.

    The minute is the point of it. "A read failed" is a fact about Argus's
    plumbing; "the shop could not be read for the minute this action is being
    judged on" is a fact about the verdict, and it is the second that tells a
    person why a confirmation took longer than the window it was measured over.

    Exactly one, because the pass that failed is one pass. A loop that said it
    every pass after the first would report a single unreadable minute as a
    service nobody could read at all.
    """
    def assertion(_outcome: Outcome) -> bool:
        said = [
            event for event in published
            if isinstance(event, RetrievalUnanswered)
        ]

        if len(said) != 1:
            raise AssertionError(
                f"Expected one line about a read that went unanswered, and "
                f"{len(said)} were published - so either the failed pass is "
                f"invisible, or every later pass is repeating it."
            )

        if said[0].minute != minute:
            raise AssertionError(
                f"Expected the unanswered read to name minute [{minute}], the "
                f"one this action is being judged on, and it names "
                f"[{said[0].minute}]."
            )

        return True

    return assertion


def _a_read_that_never_answers() -> MetricsFetcher:
    """A metrics read that fails every time it is asked.

    The shape of the failure, and what makes it a different case from the one
    above: a read tier under the load the polling itself creates does not
    recover between passes, so a window bought to measure recovery can run out
    with not one reading in it.
    """
    def read(*, rule: str | None) -> list[MetricBucket]:
        raise McpToolError("MCP tool call [get_metrics_summary] failed: timed out")

    return read


def _nothing_was_put_back_through(undo: MagicMock) -> Assertion[Outcome]:
    """The change left exactly where the action put it.

    The half of this that costs something. `REFUTED` puts the change back, and a
    mitigation whose every read failed is the one most likely to have worked -
    both times this was seen against the real stack the shop had in fact
    recovered - so refuting it here would restore the fault to a service that was
    well again, and call the grounds for doing so a measurement.
    """
    def assertion(_outcome: Outcome) -> bool:
        if undo.call_count != 0:
            raise AssertionError(
                f"Expected nothing to be put back where nothing was measured, "
                f"and the undo was called [{undo.call_count}] times."
            )

        return True

    return assertion


def _it_says_it_was_performed(*, expected: bool) -> Assertion[Outcome]:
    """Whether the action was performed - what says a candidate was tried where
    nothing was judged. A person's ending stops a test before the write and
    during the wait alike, and only the second tried the candidate."""
    def assertion(outcome: Outcome) -> bool:
        if outcome.performed != expected:
            raise AssertionError(
                f"Expected the outcome to say the action was "
                f"{'performed' if expected else 'never performed'}, and it says "
                f"[{outcome.performed}].")

        return True

    return assertion


def _each_change_kept_in(happened: list[tuple[str, UndoDescriptor | None]]) -> ChangeMade:
    """Keeps each change told as made, with what would put it back, in the
    order it was told among everything else kept beside it."""
    def change_made(undo_descriptor: UndoDescriptor | None) -> None:
        happened.append((_MADE, undo_descriptor))

    return change_made


def _each_look_kept_in(happened: list[tuple[str, UndoDescriptor | None]],
                       read: MetricsFetcher) -> MetricsFetcher:
    """A read of the service that keeps each look it is asked for beside the
    changes told, so the two can be put in order."""
    def looked(*, rule: str | None) -> list[MetricBucket]:
        happened.append((_LOOKED, None))

        return read(rule=rule)

    return looked


def _it_was_told_once_before_the_first_look(
        happened: list[tuple[str, UndoDescriptor | None]],
        undo_descriptor: UndoDescriptor) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        told = [entry for entry in happened if entry[0] == _MADE]
        if told != [(_MADE, undo_descriptor)]:
            raise AssertionError(f"Expected the change told as made once, with "
                                 f"[{undo_descriptor}], got {told}.")

        if happened[0] != (_MADE, undo_descriptor):
            raise AssertionError(f"Expected the change told as made before the service "
                                 f"was first looked at, got {[kind for kind, _ in happened]}.")

        return True

    return assertion


def _no_change_was_told(happened: list[tuple[str, UndoDescriptor | None]]
                        ) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if happened:
            raise AssertionError(f"Expected no change told as made, got {happened}.")

        return True

    return assertion


def _it_says_nothing_was_judged() -> Assertion[Outcome]:
    """The outcome carrying the one fact its verdict cannot.

    `ESCALATED` arrives from two opposite places. One is a refutation whose undo
    could not be established - the service *was* watched, and a candidate that
    stopped being marked tested there would lose a real experiment. The other is
    this: an action taken and never looked at. The verdict is the same word for
    both, so the thing a candidate's row has to be decided on is said beside it
    rather than read out of it.
    """
    def assertion(outcome: Outcome) -> bool:
        if outcome.judged:
            raise AssertionError(
                "Expected the outcome to say nothing was judged, and it "
                "claims the action was - so the candidate will be marked "
                "tested by an experiment that reached no verdict."
            )

        return True

    return assertion


def _a_discard_of(service: str, keys: tuple[str, ...]) -> DiscardCacheEntries:
    return DiscardCacheEntries(service=service, keys=keys)


def _the_verdict_is_not(forbidden: Verdict) -> Assertion[Outcome]:
    """Any verdict but this one.

    Written as a refusal rather than as the verdict expected, because what is
    being claimed is that one answer may not be reached - and naming a
    replacement would turn a test about an unsafe confirmation into a test about
    which safe answer was chosen instead, which is a different decision and not
    this one's to pin.
    """
    def assertion(outcome: Outcome) -> bool:
        if outcome.verdict is forbidden:
            raise AssertionError(
                f"Expected any verdict but [{forbidden}], and the attempt "
                f"settled on it anyway: [{outcome.detail}]."
            )

        return True

    return assertion



@pytest.mark.unit
def test_a_rule_that_stopped_firing_after_the_action_confirms_it() -> None:
    # Confirmed on the rule even where the metrics window still reads the
    # incident: whether the service is acceptable again is the rule's to say.
    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_resolved,
                metrics=a_still_failing_window(),
                clock=a_clock_frozen_at(ACTION_TIME)
            )
        ) \
        .then(
            all_of(
                # A rule fires; a person is paged - one word for each.
                the_verdict_is(Verdict.CONFIRMED),
                _the_detail_mentions("the rule that fired stopped firing")
            )
        )


@pytest.mark.unit
def test_a_rule_still_firing_when_the_time_runs_out_refutes_the_action() -> None:
    # The defect this closes: a flap with no rhythm hands the metrics a clear
    # minute and they confirm on it. A rule watching long enough to see the flap
    # goes on firing, and that is what refutes.
    Scenario() \
        .given(
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                is_normal=False, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_still_fires,
                metrics=a_recovered_window(),
                clock=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_detail_mentions("the rule that fired was still firing"),
            _the_detail_does_not_mention("did not recover"),
            _the_reason_is("the rule that fired was still firing when the time it allows ran out")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("is_normal", [False, True], ids=["firing", "quiet"])
def test_a_rule_evaluated_only_over_minutes_before_the_action_reaches_no_verdict(
        *, is_normal: bool) -> None:
    # An evaluation whose range began before the action says nothing about the
    # action. A quiet one may have gone quiet in a lull the action had no part
    # in, and a firing one may be firing on minutes the action never touched. A
    # wait that read nothing else measured nothing, and refuting on it put back
    # a revert that had worked.
    Scenario() \
        .given(
            the_rule_judged_nothing_since := _a_rule_reading(_a_rule_standing(
                is_normal=is_normal, evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_judged_nothing_since,
                metrics=a_recovered_window(),
                clock=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_detail_mentions("no evaluation of the rule that fired")
        ))


@pytest.mark.unit
def test_the_wait_is_read_off_the_rule() -> None:
    # The rule's range, plus one evaluation of its group, plus how long it keeps
    # firing, plus the metrics source's lag - two minutes, one, thirty seconds and
    # one minute - takes an action at 11:10:30 to 11:15:00, itself an evaluation,
    # so the wait runs to the next one, 330 seconds. Watched that long rather than
    # for the configured wait - still firing at 200 seconds is looked at again,
    # and refuted at 330.
    some_range_seconds = 2 * _A_MINUTE_IN_SECONDS
    some_keep_firing_for_seconds = _A_MINUTE_IN_SECONDS // 2
    some_lag_minutes = 1
    # The four terms land on 11:15:00, which is itself an evaluation, so the wait
    # runs to the one after it.
    the_terms_end_at = ACTION_TIME + timedelta(
        seconds=some_range_seconds + _A_MINUTE_IN_SECONDS + some_keep_firing_for_seconds,
        minutes=some_lag_minutes
    )
    the_wait = (the_terms_end_at + _A_MINUTE - ACTION_TIME).total_seconds()

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                is_normal=False,
                evaluated_at=_THE_EVALUATION_AFTER_THAT,
                range_seconds=some_range_seconds,
                interval_seconds=_A_MINUTE_IN_SECONDS,
                keep_firing_for_seconds=some_keep_firing_for_seconds
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_still_fires,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, _A_LOOK_PAST_THE_CONFIGURED_WAIT, the_wait),
                publisher=published.append,
                reporting_lag_minutes=some_lag_minutes
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait),
            _each_look_reported(published, recoveries=(False, False))
        ))


@pytest.mark.unit
def test_the_wait_ends_at_the_rules_next_evaluation_after_it() -> None:
    # The range and one evaluation take an action at 11:10:30 to 11:13:30, and the
    # rule evaluates on whole minutes - so the wait runs to 11:14:00, 210 seconds.
    # Still firing at 200 seconds is looked at again, and refuted at 210.
    some_range_seconds = 2 * _A_MINUTE_IN_SECONDS
    # The range and one evaluation end half way through a minute, so the wait
    # runs to the whole minute after.
    the_terms_end_at = ACTION_TIME + timedelta(seconds=some_range_seconds + _A_MINUTE_IN_SECONDS)
    the_wait = (the_terms_end_at.replace(second=0) + _A_MINUTE - ACTION_TIME).total_seconds()

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                is_normal=False,
                evaluated_at=_THE_EVALUATION_AFTER_THAT,
                range_seconds=some_range_seconds
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_still_fires,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, _A_LOOK_PAST_THE_CONFIGURED_WAIT, the_wait),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait)
        ))


@pytest.mark.unit
def test_a_rule_with_no_interval_is_waited_on_without_being_carried_to_an_evaluation() -> None:
    # Nothing to carry the wait to, and no evaluation to add: the range alone, 120 seconds.
    some_range_seconds = 2 * _A_MINUTE_IN_SECONDS
    no_interval = 0

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                is_normal=False,
                evaluated_at=_THE_EVALUATION_AFTER_THAT,
                range_seconds=some_range_seconds,
                interval_seconds=no_interval
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_still_fires,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, some_range_seconds),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, some_range_seconds)
        ))


@pytest.mark.unit
def test_a_rule_confirming_the_action_still_records_the_minute_the_metrics_date() -> None:
    # The rule decides the verdict, not the minute. When the service came back is
    # a fact the metrics hold, and the write-up reads it.
    the_minute_it_came_back = _the_first_calm_minute_after_the_failure(
        a_window_recovered_before_the_action()
    )

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_resolved,
                metrics=a_window_recovered_before_the_action(),
                clock=a_clock_frozen_at(ACTION_TIME),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_rule_that_could_never_be_read_reaches_no_verdict() -> None:
    # Not refuted: nothing said the rule was still firing. Refuting would put a
    # change back on a measurement nobody took.
    Scenario() \
        .given(
            nobody_can_read_the_rule := _a_rule_nobody_can_read()
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                nobody_can_read_the_rule,
                metrics=a_recovered_window(),
                clock=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            )
        ) \
        .then(
            all_of(
                the_verdict_is(Verdict.ESCALATED),
                _the_detail_mentions("the rule that fired could not be read")
            )
        )


@pytest.mark.unit
def test_a_window_that_never_departed_does_not_refute_an_action_the_rule_judges() -> None:
    # The metrics get no verdict of their own on an action the rule judges. A
    # window with nothing departed in it says nothing the rule has not, and
    # refuting on it would put back a change the rule found had worked.
    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_resolved,
                metrics=a_window_that_never_departed(),
                clock=a_clock_frozen_at(ACTION_TIME)
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_metrics_that_cannot_be_read_do_not_keep_the_rule_from_judging() -> None:
    # On the rule's path the window is read only to date the recovery, so a
    # window that cannot be read costs that date and nothing more: the rule
    # still says whether the action held.
    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=_a_read_that_never_answers(),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                rule=SOME_RULE,
                read_rule=the_rule_resolved
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_the_service_is_re_read_for_the_rule_that_paged() -> None:
    # On the rule's path the window dates the recovery, and the minute it should
    # date is the one the rule's own series came back in. Read without the rule,
    # the window carries the five fixed series alone, and on an incident only
    # that series departed in the minute recorded is one nothing was wrong in.
    fetch_metrics: MagicMock = create_autospec(
        MetricsFetcher, instance=True, return_value=a_still_failing_window()
    )

    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=fetch_metrics,
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                rule=SOME_RULE,
                read_rule=the_rule_resolved
            )
        ) \
        .then(
            _the_service_was_read_for(fetch_metrics, SOME_RULE)
        )


@pytest.mark.unit
def test_a_rule_still_firing_is_read_again_until_it_stops() -> None:
    # Polled, not read once: a rule firing inside its deadline is asked again,
    # and the evaluation that reads it normal confirms.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_stops_firing := _a_rule_reading_in_turn(
                _a_rule_standing(
                    is_normal=False, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
                ),
                _a_rule_standing(is_normal=True, evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_stops_firing,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, _A_MINUTE_IN_SECONDS,
                                         2 * _A_MINUTE_IN_SECONDS),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _each_look_reported(published, recoveries=(False, True))
        ))


@pytest.mark.unit
@pytest.mark.parametrize("is_normal", [False, True], ids=["firing", "quiet"])
def test_a_rule_evaluated_over_minutes_before_the_change_is_said_to_have_read_none_since(
        *, is_normal: bool) -> None:
    # A look a second after a revert said the service was "still at the
    # incident's level", and write-ups read it as a verdict reached too soon.
    # The rule's evaluation still spanned minutes from before the change, so it
    # judged nothing the change did - firing or quiet.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_stops_firing := _a_rule_reading_in_turn(
                _a_rule_standing(
                    is_normal=is_normal, evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
                ),
                _a_rule_standing(
                    is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
                )
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_stops_firing,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, _A_MINUTE_IN_SECONDS,
                                         2 * _A_MINUTE_IN_SECONDS),
                publisher=published.append
            )
        ) \
        .then(
            _the_looks_saw_no_minute(published, expected=(True, False))
        )


@pytest.mark.unit
def test_an_evaluation_whose_range_begins_as_the_change_arrived_confirms_it() -> None:
    # The boundary: a range that starts at the very instant the change was in
    # force covers no minute before it.
    some_range_seconds = 60

    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                is_normal=True,
                evaluated_at=ACTION_TIME + timedelta(seconds=some_range_seconds),
                range_seconds=some_range_seconds
            ))
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_resolved,
                metrics=a_still_failing_window(),
                clock=a_clock_frozen_at(ACTION_TIME)
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_change_arriving_as_a_minute_turns_is_watched_past_the_first_evaluation_of_it() -> None:
    # The rule judges a change only by an evaluation whose whole range followed
    # it, and it evaluates on its own interval - so a change arriving a tenth of
    # a second after a minute turned is first judged a whole interval after its
    # range has passed. A wait ending there left its looks a tenth of a second to
    # read that evaluation, the one look left read the evaluation before, and a
    # revert that had worked was put back.
    a_tenth_of_a_second = timedelta(milliseconds=100)
    just_after_a_minute = _THE_ACTIONS_MINUTE + a_tenth_of_a_second
    some_range_seconds = 2 * _A_MINUTE_IN_SECONDS
    # The evaluation whose range began a tenth of a second too early, and the
    # first whose whole range followed the change - one interval later.
    the_evaluation_that_just_misses_it = _THE_ACTIONS_MINUTE + timedelta(seconds=some_range_seconds)
    the_first_evaluation_of_it = the_evaluation_that_just_misses_it + _A_MINUTE
    # The first look lands two tenths after the range and one interval have
    # passed since the change - the moment a wait ending there would have
    # ended; two tenths is not a relation, only "just after".
    a_look_just_after_the_old_deadline = (
        some_range_seconds + _A_MINUTE_IN_SECONDS + 2 * a_tenth_of_a_second.total_seconds()
    )

    Scenario() \
        .given(
            the_rule_judges_it_late := _a_rule_reading_in_turn(
                _a_rule_standing(
                    is_normal=False,
                    evaluated_at=the_evaluation_that_just_misses_it,
                    range_seconds=some_range_seconds
                ),
                _a_rule_standing(
                    is_normal=True,
                    evaluated_at=the_first_evaluation_of_it,
                    range_seconds=some_range_seconds
                )
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_judges_it_late,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(just_after_a_minute, a_look_just_after_the_old_deadline,
                                         _A_LOOK_PAST_THE_CONFIGURED_WAIT)
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_unreadable_at_first_is_judged_once_it_can_be_read() -> None:
    # Two looks well inside the wait, the second reading the rule again.
    some_seconds_between_looks = 10

    Scenario() \
        .given(
            the_rule_answers_late := _a_rule_reading_in_turn(
                McpToolError(DONT_CARE_RULE_FAILURE),
                _a_rule_standing(is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE)
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_answers_late,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(
                    ACTION_TIME, some_seconds_between_looks, 2 * some_seconds_between_looks
                )
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_read_firing_and_unreadable_at_its_deadline_is_read_again() -> None:
    # The levels' defect on the rule's path. The deadline is the evaluation from
    # which a rule still firing rules its stopping out, so an evaluation read
    # before it firing was too early to rule that out - and refuted on it, a
    # revert whose rule stopped at the deadline was put back.
    some_seconds_in = 10
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            the_rule_stops_after_a_failed_read := _a_rule_reading_in_turn(
                _a_rule_standing(is_normal=False, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                McpToolError(DONT_CARE_RULE_FAILURE),
                _a_rule_standing(is_normal=True, evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_stops_after_a_failed_read,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                         the_deadline + some_seconds_in)
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_read_firing_and_unreadable_past_its_deadline_reaches_no_verdict() -> None:
    # Unlike a rule never read, its last word was that it was firing - but
    # said too early to rule its stopping out, and nothing from the deadline on
    # was ever read.
    # Nothing measured it, as nothing measures a service unread past its
    # deadline, so nothing is put back.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_goes_quiet_firing := _a_rule_reading_in_turn(
                _a_rule_standing(is_normal=False, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                McpToolError(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_goes_quiet_firing,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, some_seconds_in, _AN_HOUR_IN_SECONDS)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _the_detail_mentions("could not be read once the time it allows had run out")
        ))


@pytest.mark.unit
def test_a_rule_unreadable_at_its_deadline_and_never_read_since_the_change_escalates() -> None:
    # Unlike a rule read firing since the change: the last thing it said was
    # about minutes from before it, so it never said the change had not helped.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_goes_quiet_unjudged := _a_rule_reading_in_turn(
                _a_rule_standing(
                    is_normal=False, evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
                ),
                McpToolError(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_goes_quiet_unjudged,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, some_seconds_in, _AN_HOUR_IN_SECONDS)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _the_detail_mentions("no evaluation of the rule that fired")
        ))


@pytest.mark.unit
def test_a_rule_read_answering_after_the_deadline_it_was_asked_before_is_read_again() -> None:
    # The rule's path has the levels' defect: its evaluation is the rule as it
    # stood when it was asked, so a read asked in time is a look the wait was
    # owed however late it answers.
    Scenario() \
        .given(
            the_reads := _ReadsThatTakeAnHour(ACTION_TIME),
            the_rule_answers_slowly := the_reads.reading_the_rule(
                _a_rule_standing(
                    is_normal=False, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
                ),
                _a_rule_standing(is_normal=True, evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_answers_slowly,
                metrics=a_still_failing_window(),
                clock=the_reads.now
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_read_failing_after_the_deadline_it_was_asked_before_is_not_the_last_look() -> None:
    Scenario() \
        .given(
            the_reads := _ReadsThatTakeAnHour(ACTION_TIME),
            the_rule_fails_slowly := the_reads.reading_the_rule(
                McpToolError(DONT_CARE_RULE_FAILURE),
                _a_rule_standing(is_normal=True, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE)
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_fails_slowly,
                metrics=a_still_failing_window(),
                clock=the_reads.now
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_that_cannot_be_read_is_said_to_have_gone_unanswered() -> None:
    Scenario() \
        .given(
            published := _a_page_listening(),
            nobody_can_read_the_rule := _a_rule_nobody_can_read()
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                nobody_can_read_the_rule,
                metrics=a_recovered_window(),
                clock=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                publisher=published.append
            )
        ) \
        .then(
            _the_rule_read_was_said_unanswered(published)
        )


@pytest.mark.unit
def test_an_incident_withdrawn_while_its_rule_is_watched_is_withdrawn() -> None:
    Scenario() \
        .given(
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                is_normal=False, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                still_wanted=nobody_wants_it_any_more(),
                undo=an_undo_nobody_calls(),
                rule=SOME_RULE,
                read_rule=the_rule_still_fires
            )
        ) \
        .then(
            the_verdict_is(Verdict.STOPPED)
        )


@pytest.mark.unit
def test_an_action_on_an_alert_naming_no_rule_reads_no_rule() -> None:
    # The walk binds a way to read rules for every incident; an alert that named
    # none is judged without one.
    Scenario() \
        .given(
            dont_care_rules := create_autospec(RuleReader)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                incident_id=_SOME_INCIDENT_ID,
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                rule=None,
                read_rule=dont_care_rules
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_rule_was_never_read(dont_care_rules)
        ))


@pytest.mark.unit
def test_the_rules_deadline_is_read_off_its_first_reading() -> None:
    # Read once, as the levels' deadline is: a rule whose range a later read
    # reported wider does not move the time the action was given.
    some_seconds_in = 10
    # Past the 150 seconds the first reading allows and inside what the wider
    # one would; forty seconds past is not a relation, only "past it".
    a_look_past_the_first_readings_deadline = 190
    long_after_either_deadline = 2 * _AN_HOUR_IN_SECONDS

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_widens := _a_rule_reading_in_turn(
                _a_rule_standing(
                    is_normal=False,
                    evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE,
                    range_seconds=_A_MINUTE_IN_SECONDS
                ),
                _a_rule_standing(
                    is_normal=False,
                    evaluated_at=_THE_EVALUATION_AFTER_THAT,
                    range_seconds=_AN_HOUR_IN_SECONDS
                )
            )
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                the_rule_widens,
                metrics=a_still_failing_window(),
                clock=a_clock_reading_at(ACTION_TIME, some_seconds_in,
                                         a_look_past_the_first_readings_deadline,
                                         long_after_either_deadline),
                publisher=published.append
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _each_look_reported(published, recoveries=(False, False))
        ))


def _the_service_was_read_for(fetch_metrics: MagicMock, rule: str) -> Assertion[Outcome]:
    """That every read of the service was made for this rule."""
    def assertion(dont_care_outcome: Outcome) -> bool:
        asked = [read.kwargs for read in fetch_metrics.call_args_list]
        if not asked or any(keywords != {"rule": rule} for keywords in asked):
            raise AssertionError(
                f"Expected every read of the service to be made for the rule "
                f"[{rule}], and they were made as {asked}."
            )

        return True

    return assertion


def _an_action_judged_by_the_rule(read_rule: RuleReader,
                                  metrics: list[MetricBucket],
                                  clock: Callable[[], datetime],
                                  publisher: Any = None,
                                  reporting_lag_minutes: int = 0) -> Outcome:
    """One flag revert on an incident paged by `SOME_RULE`."""
    keywords = {"publisher": publisher} if publisher is not None else {}

    return take_action(
        an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
        settings=_some_mitigation_settings(reporting_lag_minutes),
        thresholds=_some_thresholds(),
        incident_id=_SOME_INCIDENT_ID,
        plan=DONT_CARE_PLAN,
        acted_from=_CLAIMED_AT,
        writes=the_writes(
            set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
        ),
        fetch_metrics=metrics_reading(metrics),
        now=clock,
        sleep=dont_care_sleep,
        undo=an_undo_that_put_it_back(DONT_CARE_FLAG),
        rule=SOME_RULE,
        read_rule=read_rule,
        **keywords
    )


def _a_rule_standing(*, is_normal: bool,
                     evaluated_at: datetime,
                     range_seconds: int = _A_MINUTE_IN_SECONDS,
                     interval_seconds: int = _A_MINUTE_IN_SECONDS,
                     keep_firing_for_seconds: int = 0) -> AlertRuleStanding:
    return AlertRuleStanding(
        rule=SOME_RULE,
        is_normal=is_normal,
        evaluated_at=evaluated_at,
        range_seconds=range_seconds,
        interval_seconds=interval_seconds,
        keep_firing_for_seconds=keep_firing_for_seconds,
        pending_seconds=0
    )


def _a_rule_reading(standing: AlertRuleStanding) -> RuleReader:
    read = create_autospec(RuleReader)
    read.return_value = standing

    return cast(RuleReader, read)


def _a_rule_nobody_can_read() -> RuleReader:
    read = create_autospec(RuleReader)
    read.side_effect = McpToolError(DONT_CARE_RULE_FAILURE)

    return cast(RuleReader, read)


def _a_rule_reading_in_turn(*answers: AlertRuleStanding | Exception) -> RuleReader:
    """A rule read once per answer, in order, sticking at the last - as the
    clocks here stick - so a loop that asks once more than expected is answered
    rather than handed a `StopIteration`."""
    remaining = list(answers)

    def read(rule: str, /) -> AlertRuleStanding:
        answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

        if isinstance(answer, Exception):
            raise answer

        return answer

    return cast(RuleReader, create_autospec(RuleReader, side_effect=read))


def _the_rule_read_was_said_unanswered(
    published: list[IncidentEvent]
) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        asked = [
            event.what_was_asked for event in published
            if isinstance(event, RetrievalUnanswered)
        ]

        if "the alert rule that fired" not in asked:
            raise AssertionError(
                f"Expected a read of the alert rule that fired to be said to have "
                f"gone unanswered, and the unanswered reads were {asked}."
            )

        return True

    return assertion


def _the_rule_was_never_read(read_rule: RuleReader) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        asked = cast(MagicMock, read_rule).call_count

        if asked:
            raise AssertionError(
                f"Expected no rule to be read for an alert that named none, and "
                f"one was read {asked} times."
            )

        return True

    return assertion


# ---- what it logs ----

# Where taking an action logs from. The verdict is the Orchestrator's line; these
# are the things that went wrong on the way to one.
THE_TRYING = "mitigation.trying"


@pytest.mark.unit
def test_an_action_withheld_because_nobody_wanted_it_is_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The one stop that changes nothing anywhere, so the only trace that the
    # walk chose an action and did not take it is this line.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            some_old_state := False
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=_a_flag_setter_changing_from(
                    DONT_CARE_FLAG, was_enabled=some_old_state
                )),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                still_wanted=nobody_wanted_it_before_it_was_taken(),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.INFO,
                                  "action not taken, incident no longer wanted")
        )


@pytest.mark.unit
def test_a_platform_that_was_not_there_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Five actions gone at once, which is worth a line to whoever runs the
    # platform even though the walk carries on to the other two.
    Scenario() \
        .given(
            a_rollback := _a_rollback_of(SOME_APPLICATION)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(a_rollback),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(roll_back=_a_roller_that_cannot_reach_the_platform(
                    THE_PLATFORM_DID_NOT_ANSWER
                )),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "deployment platform unreachable",
                                  values={"action_type": a_rollback.action_type})
        )


@pytest.mark.unit
def test_an_action_that_could_not_be_taken_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The broadest of the three refusals and the one most likely to be reached
    # by something nobody foresaw, so it carries the traceback.
    dont_care_failure = "the provider could not be reached"

    Scenario() \
        .given(
            an_action := an_action_setting(DONT_CARE_FLAG, enabled=False)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=_a_flag_setter_that_cannot_write(
                    dont_care_failure
                )),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "action could not be performed",
                                  values={"action_type": an_action.action_type},
                                  failure=RuntimeError)
        )


@pytest.mark.unit
def test_a_read_that_could_not_be_answered_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            reads := _a_read_that_fails_once_then_answers(a_recovered_window())
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=reads,
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "metrics could not be read", failure=McpToolError)
        )


@pytest.mark.unit
def test_a_wait_that_never_read_the_service_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change is left where it is with nobody knowing whether it helped,
    # which is what this line is there to say.
    Scenario() \
        .given(
            reads := _a_read_that_never_answers()
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=reads,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "nothing was measured before the deadline")
        )


@pytest.mark.unit
def test_a_service_unread_from_its_deadline_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change is left where it is with nobody knowing whether it helped, as
    # it is where the service was never read - but this wait did read it, and
    # the line says where the measurement went missing.
    some_seconds_in = 10
    the_deadline = _THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            reads := _the_service_read_in_turn(a_still_failing_window(),
                                               McpToolError(DONT_CARE_READ_FAILURE))
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=reads,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "nothing was measured after the deadline")
        )


@pytest.mark.unit
def test_a_rule_that_could_not_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            nobody_can_read_the_rule := _a_rule_nobody_can_read()
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                nobody_can_read_the_rule,
                metrics=a_recovered_window(),
                clock=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "alert rule could not be read", failure=McpToolError)
        )


@pytest.mark.unit
def test_a_rule_that_could_never_be_read_is_logged_as_nothing_measured(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The rule's path to the same ending as the metrics' above, and logged the
    # same way because it is the same fact about the change left in place.
    Scenario() \
        .given(
            nobody_can_read_the_rule := _a_rule_nobody_can_read()
        ) \
        .when(
            lambda: _an_action_judged_by_the_rule(
                nobody_can_read_the_rule,
                metrics=a_recovered_window(),
                clock=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "nothing was measured before the deadline")
        )


@pytest.mark.unit
def test_a_change_the_platform_stopped_applying_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Something a person can act on today: the platform has given up on a
    # rollout, and it will not pick it up again by itself.
    Scenario() \
        .given(
            the_platform_gave_up := (
                lambda _action, **dont_care: _a_platform_that_has_stopped_applying_it())
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                arrivals=the_platform_gave_up,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "change will not arrive")
        )


@pytest.mark.unit
def test_a_change_that_had_not_arrived_by_the_deadline_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Unlike the one above, this may still converge - which is why it is its
    # own line rather than that one's.
    Scenario() \
        .given(
            still_arriving := (lambda _action, **dont_care: lambda: Arrival.STILL_ARRIVING)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                arrivals=still_arriving,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "change did not arrive in time")
        )


@pytest.mark.unit
def test_an_arrival_that_could_not_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            unreadable_once := (
                lambda _action, **dont_care: _a_platform_unreadable_once_then_applying_it())
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                arrivals=unreadable_once,
                undo=an_undo_nobody_calls()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "arrival could not be read", failure=McpToolError)
        )


@pytest.mark.unit
def test_an_undo_that_failed_is_logged_as_an_error(caplog: pytest.LogCaptureFixture) -> None:
    # Production left changed for a cause that was not the cause, and somebody
    # has to go and put it back by hand.
    some_flag = "monthly-spend-feature"
    dont_care_failure = "the provider refused the write"

    Scenario() \
        .given(
            an_action := an_action_setting(some_flag, enabled=False),
            set_state := _a_flag_setter_that_cannot_put_it_back(some_flag, dont_care_failure)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(set_state=set_state),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_putting_flags_back(set_state, nobody_changed_it())
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.ERROR,
                                  "change could not be put back",
                                  values={"action_type": an_action.action_type})
        )


@pytest.mark.unit
def test_a_refuted_change_is_told_as_owed_back_with_what_the_watch_found_before_it_is_put_back(
) -> None:
    # Told before the put-back, so a worker that dies putting it back leaves a
    # row saying the change is owed back and why - which a resumed walk puts
    # back on, without watching it again.
    happened: list[tuple[str, str | None]] = []

    Scenario() \
        .given(
            undo := _an_undo_noting_in(happened)
        ) \
        .when(lambda: take_action(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            settings=_some_mitigation_settings(),
            thresholds=_some_thresholds(),
            plan=DONT_CARE_PLAN,
            acted_from=_CLAIMED_AT,
            writes=the_writes(),
            fetch_metrics=metrics_reading(a_still_failing_window()),
            now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
            sleep=dont_care_sleep,
            undo=undo,
            put_back_owed=_each_put_back_owed_kept_in(happened),
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
            )
        )) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _it_happened_in_order(happened, [(_OWED, THE_SERVICE_WAS_STILL_FAILING),
                                             (_PUT_BACK, None)])
        ))


@pytest.mark.unit
def test_a_refuted_change_the_incident_ended_before_it_was_put_back_stays_owed_and_is_said_so(
) -> None:
    # A person ended the incident between the refutation and the put-back.
    # Asked after the change is told as owed back, so the row says the put-back
    # never ran rather than reading as a refutation with nothing to put back -
    # and the verdict is the watch's, which finished: only the put-back was
    # prevented. The change is carried so a withdrawal puts it back.
    #
    # No undo answered, so there is no subject of one to quote: the sentence
    # names the change in the kind's own words for it, which say what it was
    # done to, and ends in the words the row's line carries after the subject.
    happened: list[tuple[str, str | None]] = []
    some_change = an_undo_descriptor_for(DONT_CARE_FLAG)
    some_words_for_the_change = f"set flag [{DONT_CARE_FLAG}] ON"

    Scenario() \
        .given(
            undo := _an_undo_noting_in(happened)
        ) \
        .when(lambda: take_action(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            settings=_some_mitigation_settings(),
            thresholds=_some_thresholds(),
            plan=DONT_CARE_PLAN,
            acted_from=_CLAIMED_AT,
            writes=the_writes(),
            fetch_metrics=metrics_reading(a_still_failing_window()),
            now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
            sleep=dont_care_sleep,
            still_wanted=_wanted_until_a_put_back_is_owed(happened),
            undo=undo,
            put_back_owed=_each_put_back_owed_kept_in(happened),
            kinds=_every_action_is(_a_kind_that_did(some_words_for_the_change, some_change))
        )) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_reason_is(THE_SERVICE_WAS_STILL_FAILING),
            _the_detail_is(f"{some_words_for_the_change}, but {THE_SERVICE_WAS_STILL_FAILING}, "
                           f"and it {IT_WAS_NOT_PUT_BACK}"),
            _nothing_was_put_back_through(undo),
            _it_was_not_put_back_and_says(IT_WAS_NOT_PUT_BACK),
            _it_carries_back(some_change),
            _it_says_it_was_performed(expected=True),
            _it_was_judged()
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("a_read", "a_clock", "still_wanted", "verdict"),
    [
        pytest.param(lambda: metrics_reading(a_recovered_window()), a_clock_frozen_at,
                     wanted_throughout, Verdict.CONFIRMED, id="confirmed"),
        pytest.param(lambda: metrics_reading(a_still_failing_window()), a_clock_frozen_at,
                     nobody_wants_it_any_more(), Verdict.STOPPED, id="stopped-while-watched"),
        pytest.param(lambda: _a_read_that_never_answers(), a_clock_that_runs_out_after_one_look,
                     wanted_throughout, Verdict.ESCALATED, id="nothing-measured")
    ]
)
def test_a_change_the_watch_did_not_refute_is_owed_back_by_nobody(
        a_read: Callable[[], MetricsFetcher],
        a_clock: Callable[[datetime], Callable[[], datetime]],
        still_wanted: StillWanted,
        verdict: Verdict) -> None:
    # Confirmed, it stands; stopped or never measured, what to do with it is a
    # person's - so nothing is told as owed back.
    happened: list[tuple[str, str | None]] = []

    Scenario() \
        .given(
            a_listener := _each_put_back_owed_kept_in(happened)
        ) \
        .when(lambda: take_action(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            settings=_some_mitigation_settings(),
            thresholds=_some_thresholds(),
            plan=DONT_CARE_PLAN,
            acted_from=_CLAIMED_AT,
            writes=the_writes(),
            fetch_metrics=a_read(),
            now=a_clock(ACTION_TIME),
            sleep=dont_care_sleep,
            still_wanted=still_wanted,
            undo=an_undo_nobody_calls(),
            put_back_owed=a_listener,
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
            )
        )) \
        .then(all_of(
            the_verdict_is(verdict),
            _it_happened_in_order(happened, [])
        ))


@pytest.mark.unit
def test_a_refuted_change_that_left_nothing_to_put_back_is_owed_back_by_nobody() -> None:
    # A restart leaves nothing behind, so its refutation owes no put-back and
    # asks nobody whether one is still wanted: an incident a person ended once
    # the watch had judged the restart still reads as refuted with nothing to
    # put back.
    happened: list[tuple[str, str | None]] = []

    Scenario() \
        .given(
            a_listener := _each_put_back_owed_kept_in(happened)
        ) \
        .when(lambda: take_action(
            an_admission_of(an_action_restarting(SOME_APPLICATION)),
            settings=_some_mitigation_settings(),
            thresholds=_some_thresholds(),
            plan=None,
            acted_from=_CLAIMED_AT,
            writes=the_writes(),
            fetch_metrics=metrics_reading(a_still_failing_window()),
            now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
            sleep=dont_care_sleep,
            still_wanted=_wanted_for(THE_QUESTIONS_A_ONE_LOOK_REFUTATION_ASKS),
            undo=an_undo_nobody_calls(),
            put_back_owed=a_listener,
            kinds=_every_action_is(_a_kind_that_did(DONT_CARE_WHAT_IT_DID, None))
        )) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_detail_closes_with("there was nothing to put back"),
            _it_happened_in_order(happened, [])
        ))


@pytest.mark.unit
def test_a_change_already_made_is_watched_and_judged_as_one_just_made_is() -> None:
    # The chain entered after the write, as a resumed walk enters it for a
    # change an earlier worker made: watched, judged, and not made again.
    Scenario() \
        .given(
            the_change_made := an_undo_descriptor_for(DONT_CARE_FLAG)
        ) \
        .when(lambda: watch_what_was_performed(
            an_action_setting(DONT_CARE_FLAG, enabled=True),
            Performed(said=DONT_CARE_WHAT_IT_DID, undo_descriptor=the_change_made),
            settings=_some_mitigation_settings(),
            thresholds=_some_thresholds(),
            acted_from=_CLAIMED_AT,
            fetch_metrics=metrics_reading(a_recovered_window()),
            now=a_clock_frozen_at(ACTION_TIME),
            sleep=dont_care_sleep,
            undo=an_undo_nobody_calls()
        )) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_refutation_owed_back_is_settled_on_its_own_as_the_whole_attempt_settles_it() -> None:
    # The chain entered at the put-back, as a resumed walk enters it for a
    # change owed back: asked whether it is still wanted, put back, and said
    # in the same words.
    some_change = an_undo_descriptor_for(DONT_CARE_FLAG)

    Scenario() \
        .given(
            undo := an_undo_that_put_it_back()
        ) \
        .when(lambda: settle_the_refutation(
            an_action_setting(DONT_CARE_FLAG, enabled=True).action_type,
            Performed(said=DONT_CARE_WHAT_IT_DID, undo_descriptor=some_change),
            THE_SERVICE_WAS_STILL_FAILING,
            undo=undo
        )) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_reason_is(THE_SERVICE_WAS_STILL_FAILING),
            _the_change_was_put_back_through(undo),
            _the_detail_opens_with(f"{DONT_CARE_WHAT_IT_DID}, but {THE_SERVICE_WAS_STILL_FAILING}")
        ))


@pytest.mark.unit
def test_a_refutation_settled_on_its_own_for_an_incident_somebody_ended_is_not_put_back(
) -> None:
    some_change = an_undo_descriptor_for(DONT_CARE_FLAG)
    some_words_for_the_change = f"set flag [{DONT_CARE_FLAG}] ON"

    Scenario() \
        .given(
            undo := an_undo_nobody_calls()
        ) \
        .when(lambda: settle_the_refutation(
            an_action_setting(DONT_CARE_FLAG, enabled=True).action_type,
            Performed(said=some_words_for_the_change, undo_descriptor=some_change),
            THE_SERVICE_WAS_STILL_FAILING,
            undo=undo,
            still_wanted=nobody_wanted_it_before_it_was_taken()
        )) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_detail_is(f"{some_words_for_the_change}, but {THE_SERVICE_WAS_STILL_FAILING}, "
                           f"and it {IT_WAS_NOT_PUT_BACK}"),
            _nothing_was_put_back_through(undo),
            _it_was_not_put_back_and_says(IT_WAS_NOT_PUT_BACK),
            _it_carries_back(some_change)
        ))


def _each_put_back_owed_kept_in(happened: list[tuple[str, str | None]]
                                ) -> Callable[[str], None]:
    """Keeps each change told as owed back, with what the watch found, in the
    order it was told among everything else kept beside it."""
    def put_back_owed(because: str) -> None:
        happened.append((_OWED, because))

    return put_back_owed


def _an_undo_noting_in(happened: list[tuple[str, str | None]]) -> MagicMock:
    """An undo that puts the change back, and notes when it did."""
    undo: MagicMock = create_autospec(UndoChange, instance=True)

    def put_back(dont_care_descriptor: UndoDescriptor, /,
                 **dont_care_keywords: object) -> UndoAttempt:
        happened.append((_PUT_BACK, None))

        return UndoAttempt(subject=DONT_CARE_FLAG, outcome=Undone.RESTORED,
                           detail=DONT_CARE_WHAT_THE_UNDO_FOUND)

    undo.side_effect = put_back

    return undo


def _wanted_until_a_put_back_is_owed(happened: list[tuple[str, str | None]]) -> StillWanted:
    """A walk somebody ended once its change was told as owed back - wanted
    through the write and the watch."""
    def still_wanted() -> bool:
        return not any(kind == _OWED for kind, _ in happened)

    return still_wanted


def _it_happened_in_order(happened: list[tuple[str, str | None]],
                          expected: list[tuple[str, str | None]]) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if happened != expected:
            raise AssertionError(f"Expected {expected} in that order, got {happened}.")

        return True

    return assertion


def _it_was_not_put_back_and_says(said: str) -> Assertion[Outcome]:
    """No undo was attempted, and the undo's words say why."""
    def assertion(outcome: Outcome) -> bool:
        if outcome.undone is not None or outcome.undone_detail != said:
            raise AssertionError(
                f"Expected the outcome to carry no undo, saying [{said}], got "
                f"[{outcome.undone}] saying [{outcome.undone_detail}]."
            )

        return True

    return assertion


def _it_was_judged() -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if not outcome.judged:
            raise AssertionError(f"Expected the outcome judged, got [{outcome.judged}].")

        return True

    return assertion


@pytest.mark.unit
def test_a_put_back_owed_on_the_claim_of_a_lost_run_stops_the_attempt_before_it_is_put_back(
) -> None:
    # The run is another claim's now: the put-back is that walk's to make or
    # leave, and a put-back from here would be nobody's walk changing
    # production.
    def owed_on_a_lost_run(dont_care_because: str) -> None:
        raise RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN)

    Scenario() \
        .given(
            undo := an_undo_nobody_calls()
        ) \
        .when(attempting(lambda: take_action(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            settings=_some_mitigation_settings(),
            thresholds=_some_thresholds(),
            plan=DONT_CARE_PLAN,
            acted_from=_CLAIMED_AT,
            writes=the_writes(),
            fetch_metrics=metrics_reading(a_still_failing_window()),
            now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
            sleep=dont_care_sleep,
            undo=undo,
            put_back_owed=owed_on_a_lost_run,
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
            )
        ))) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _the_undo_was_never_asked(undo)
        ))


def _wanted_for(questions: int) -> StillWanted:
    """A walk wanted for the first `questions` times it is asked, and ended from
    then on."""
    asked: list[bool] = []

    def still_wanted() -> bool:
        asked.append(len(asked) < questions)
        return asked[-1]

    return still_wanted


def _the_detail_is(expected: str) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome.detail != expected:
            raise AssertionError(f"Expected the detail [{expected}], got [{outcome.detail}].")

        return True

    return assertion


def _the_undo_was_never_asked(undo: MagicMock) -> Assertion[Exception | None]:
    def assertion(dont_care_error: Exception | None) -> bool:
        if undo.called:
            raise AssertionError(f"Expected nothing put back, got {undo.call_args_list}.")

        return True

    return assertion


# When the write tier found a claim's change was made: the moment it says, which
# a resumed walk dates the change by. Nothing here compares it with anything.
SOME_MOMENT_IT_WAS_MADE = ACTION_TIME
# What a read could not establish, in the tier's own words - which are the whole
# of what a resumed walk escalating on it can say.
SOME_READ_NOBODY_COULD_ANSWER = f"could not read what [{SOME_APPLICATION}] is now"
# What the write tier can answer about a claim's change on its plan, built from
# the plan: made - the plan's change, and when - or not made, carrying nothing,
# or carrying the plan where the suspension before the change landed alone.
EVERY_ANSWER_THE_TIER_GIVES = [
    pytest.param(lambda planned: Made(descriptor=planned.descriptor,
                                      made_at=SOME_MOMENT_IT_WAS_MADE), id="made"),
    pytest.param(lambda dont_care_planned: NotMade(left_behind=None), id="nothing-landed"),
    pytest.param(lambda planned: NotMade(left_behind=planned.descriptor),
                 id="its-suspension-alone-landed")
]


@pytest.mark.unit
@pytest.mark.parametrize("an_answer", EVERY_ANSWER_THE_TIER_GIVES)
def test_what_the_write_tier_found_of_a_claim_s_change_is_the_answer(
    an_answer: Callable[[Planned[ReplicaUndo]], Made[ReplicaUndo] | NotMade[ReplicaUndo]]
) -> None:
    # Made, with when, is the walk's to record as made and carry on from; not
    # made is the walk's to act on as a live walk would, with what it left - the
    # suspension alone, where that landed. Neither is worked out again here.
    the_plan = a_plan_of(_a_resize_descriptor_for(SOME_APPLICATION))
    the_answer = an_answer(the_plan)

    Scenario() \
        .given(
            reading := _a_made_read_answering(the_answer)
        ) \
        .when(
            lambda: whether_it_was_made(_a_scale_out_of(SOME_APPLICATION), the_plan,
                                        writes=the_writes(whether_scale_out_was_made=reading))
        ) \
        .then(
            _it_answered(the_answer)
        )


@pytest.mark.unit
@pytest.mark.parametrize("an_answer", EVERY_ANSWER_THE_TIER_GIVES)
def test_what_the_write_tier_found_of_a_claim_s_change_tells_nobody_it_was_made(
    an_answer: Callable[[Planned[ReplicaUndo]], Made[ReplicaUndo] | NotMade[ReplicaUndo]]
) -> None:
    # Made is the walk's to record from the answer itself - the change it
    # describes and when - so telling it as made here as well would record it
    # twice; not made is no change at all, whatever it left.
    the_plan = a_plan_of(_a_resize_descriptor_for(SOME_APPLICATION))
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            reading := _a_made_read_answering(an_answer(the_plan))
        ) \
        .when(
            lambda: whether_it_was_made(_a_scale_out_of(SOME_APPLICATION), the_plan,
                                        writes=the_writes(whether_scale_out_was_made=reading),
                                        change_made=_each_change_kept_in(happened))
        ) \
        .then(
            _no_change_was_told(happened)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("performed", "told"), [
    pytest.param(True, lambda happened, left_behind: _the_change_was_told_once_as_made(
        happened, left_behind
    ), id="landed"),
    pytest.param(False, lambda happened, dont_care_left_behind: _no_change_was_told(happened),
                 id="not-landed")
])
def test_a_claim_s_change_made_since_is_answered_as_the_live_write_s_refusal_is(
    *, performed: bool,
    told: Callable[[list[tuple[str, UndoDescriptor | None]], UndoDescriptor],
                   Assertion[Outcome]]
) -> None:
    # The read is the write's own rule, so its refusal is the write's and is
    # answered the way `take_action` answers it: the same outcome, and the
    # change told as made where this claim's own change had landed - and only
    # there. A resumed walk and a live one finding somebody acting on the
    # service read it the same way, by construction.
    what_an_earlier_asking_left = _a_resize_descriptor_for(SOME_APPLICATION)
    the_plan = a_plan_of(what_an_earlier_asking_left)
    happened: list[tuple[str, UndoDescriptor | None]] = []
    the_live_walk_s_answer = take_action(
        an_admission_of(_a_scale_out_of(SOME_APPLICATION)),
        settings=_some_mitigation_settings(),
        thresholds=_some_thresholds(),
        plan=the_plan,
        acted_from=_CLAIMED_AT,
        writes=the_writes(scale_out=_a_scaler_finding_it_changed_since(
            SOMEBODY_SCALED_IT, left_behind=what_an_earlier_asking_left, performed=performed
        )),
        fetch_metrics=_metrics_that_never_recover(),
        now=a_clock_frozen_at(ACTION_TIME),
        sleep=dont_care_sleep,
        undo=an_undo_nobody_calls()
    )

    Scenario() \
        .given(
            reading := _a_made_read_raising(_a_change_made_since_by_somebody(
                left_behind=what_an_earlier_asking_left, performed=performed
            ))
        ) \
        .when(
            lambda: whether_it_was_made(_a_scale_out_of(SOME_APPLICATION), the_plan,
                                        writes=the_writes(whether_scale_out_was_made=reading),
                                        change_made=_each_change_kept_in(happened))
        ) \
        .then(all_of(
            _it_answered(the_live_walk_s_answer),
            told(happened, what_an_earlier_asking_left)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_refusal", [
    pytest.param(lambda: McpToolError(SOME_READ_NOBODY_COULD_ANSWER), id="refused"),
    pytest.param(lambda: PlatformUnreachable(SOME_READ_NOBODY_COULD_ANSWER),
                 id="platform-unreachable"),
    pytest.param(lambda: RuntimeError(SOME_READ_NOBODY_COULD_ANSWER), id="unexpected")
])
def test_a_read_that_could_not_say_whether_a_claim_s_change_was_made_says_nobody_can(
    a_refusal: Callable[[], Exception]
) -> None:
    # Not "nothing landed", which would have the walk act a second time on a
    # change the dead worker may have made; not an outcome, since no attempt was
    # made by this walk. Nobody can say, in the tier's words, and nothing told.
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            reading := _a_made_read_raising(a_refusal())
        ) \
        .when(
            lambda: whether_it_was_made(_a_scale_out_of(SOME_APPLICATION),
                                        a_plan_of(_a_resize_descriptor_for(SOME_APPLICATION)),
                                        writes=the_writes(whether_scale_out_was_made=reading),
                                        change_made=_each_change_kept_in(happened))
        ) \
        .then(all_of(
            _it_answered(NobodyCanSay(because=SOME_READ_NOBODY_COULD_ANSWER)),
            _no_change_was_told(happened)
        ))


@pytest.mark.unit
def test_a_read_refused_saying_what_it_left_says_nobody_can_and_carries_it() -> None:
    # The platform in a sync of its own: the read cannot say whether the change
    # was made, and the suspension this claim left found standing is kept on the
    # answer - a read that could not answer has not said nothing is out there.
    what_the_suspension_left = _a_resize_descriptor_for(SOME_APPLICATION)
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            reading := _a_made_read_raising(McpToolError(
                SOME_READ_NOBODY_COULD_ANSWER, undo_descriptor=what_the_suspension_left
            ))
        ) \
        .when(
            lambda: whether_it_was_made(_a_scale_out_of(SOME_APPLICATION),
                                        a_plan_of(what_the_suspension_left),
                                        writes=the_writes(whether_scale_out_was_made=reading),
                                        change_made=_each_change_kept_in(happened))
        ) \
        .then(all_of(
            _it_answered(NobodyCanSay(because=SOME_READ_NOBODY_COULD_ANSWER,
                                      left_behind=what_the_suspension_left)),
            _no_change_was_told(happened)
        ))


@pytest.mark.unit
def test_a_read_refused_because_the_run_was_lost_is_raised_rather_than_said() -> None:
    # The incident is another claim's walk now: nothing this walk could say of
    # the change is its to say.
    Scenario() \
        .given(
            reading := _a_made_read_raising(RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN))
        ) \
        .when(attempting(
            lambda: whether_it_was_made(_a_scale_out_of(SOME_APPLICATION),
                                        a_plan_of(_a_resize_descriptor_for(SOME_APPLICATION)),
                                        writes=the_writes(whether_scale_out_was_made=reading))
        )) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_read", [
    pytest.param(lambda: _a_made_read_answering(Made(
        descriptor=_a_resize_descriptor_for(SOME_APPLICATION), made_at=SOME_MOMENT_IT_WAS_MADE
    )), id="made"),
    pytest.param(lambda: _a_made_read_answering(NotMade(left_behind=None)), id="nothing-landed"),
    pytest.param(lambda: _a_made_read_raising(_a_change_made_since_by_somebody(
        left_behind=_a_resize_descriptor_for(SOME_APPLICATION), performed=True
    )), id="changed-since"),
    pytest.param(lambda: _a_made_read_raising(McpToolError(SOME_READ_NOBODY_COULD_ANSWER)),
                 id="nobody-can-say")
])
def test_asking_whether_a_claim_s_change_was_made_writes_nothing(
    a_read: Callable[[], MagicMock]
) -> None:
    # Whatever the answer, the asking changed nothing: a read that wrote would be
    # the second write it exists to rule out.
    Scenario() \
        .given(
            writes := the_writes(whether_scale_out_was_made=a_read())
        ) \
        .when(
            lambda: whether_it_was_made(_a_scale_out_of(SOME_APPLICATION),
                                        a_plan_of(_a_resize_descriptor_for(SOME_APPLICATION)),
                                        writes=writes)
        ) \
        .then(
            _nothing_was_written_by(writes)
        )


def _a_made_read_answering(answer: Made[ReplicaUndo] | NotMade[ReplicaUndo]) -> MagicMock:
    """The write tier's read of whether a scale-out was made, answering `answer`."""
    reading: MagicMock = create_autospec(WhetherAScaleOutWasMade, instance=True)
    reading.return_value = answer

    return reading


def _a_made_read_raising(failure: Exception) -> MagicMock:
    """The write tier's read of whether a scale-out was made, raising `failure`
    as the transport raises it."""
    return _a_collaborator_raising(WhetherAScaleOutWasMade, failure)


def _a_change_made_since_by_somebody(left_behind: UndoDescriptor,
                                     *, performed: bool) -> ChangedSince:
    """The write's own changed-since refusal, as the read raises it: somebody
    has scaled it since, carrying what this claim's marks show landed, and
    whether this claim's own change was among it."""
    return ChangedSince(
        a_change_made_since(SOMEBODY_SCALED_IT, left_behind, performed=performed).words,
        left_behind,
        performed=performed
    )


def _it_answered(expected: object) -> Assertion[object]:
    def assertion(answer: object) -> bool:
        if answer != expected:
            raise AssertionError(f"Expected the answer [{expected!r}], got [{answer!r}].")

        return True

    return assertion


def _nothing_was_written_by(writes: PerformingWrites) -> Assertion[object]:
    """None of the writes in the bundle asked - every one a spy, so an asking
    that wrote anything at all, of any kind, is caught here."""
    def assertion(dont_care_answer: object) -> bool:
        every_write: dict[str, object] = {
            "set_state": writes.set_state,
            "restart": writes.restart,
            "roll_back": writes.roll_back,
            "scale_out": writes.scale_out,
            "pin": writes.pin,
            "discard": writes.discard,
            "pin_to_accelerator": writes.pin_to_accelerator
        }
        written = {
            name: cast(MagicMock, write).call_args_list
            for name, write in every_write.items()
            if cast(MagicMock, write).called
        }

        if written:
            raise AssertionError(f"Expected nothing written, and it wrote {written}")

        return True

    return assertion


# ---- receipts (spec §4 principle 6) ----


@pytest.mark.unit
def test_an_action_taken_for_an_incident_leaves_a_receipt_for_its_write_and_its_reads(
) -> None:
    # Every call the Mitigator makes is one out of the process, and the write
    # that changed production is the one a later reader most needs - beside the
    # minutes it was judged on. Filed under the incident it was taken for.
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                replay=Replay(_SOME_INCIDENT_ID, receipts.take)
            )
        ) \
        .then(
            _receipts_were_filed_for(receipts, [SET_FEATURE_FLAG_TOOL, METRICS_SUMMARY_TOOL])
        )


@pytest.mark.unit
def test_the_rule_an_action_is_judged_by_leaves_a_receipt_for_each_read() -> None:
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=an_undo_nobody_calls(),
                rule=SOME_RULE,
                read_rule=_the_rule_stopped_firing(),
                replay=Replay(_SOME_INCIDENT_ID, receipts.take)
            )
        ) \
        .then(
            _receipts_were_filed_for(receipts, [SET_FEATURE_FLAG_TOOL, METRICS_SUMMARY_TOOL,
                                                ALERT_RULE_TOOL])
        )


@pytest.mark.unit
def test_a_refuted_change_is_put_back_under_the_incident_s_receipts() -> None:
    # The put-back is a write too, and whoever puts the change back files its
    # receipt under the same incident - so it is handed the incident's receipts
    # rather than left to make its own.
    replay = Replay(_SOME_INCIDENT_ID)

    Scenario() \
        .given(
            undo := an_undo_that_put_it_back(DONT_CARE_FLAG)
        ) \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_still_failing_window()),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME),
                sleep=dont_care_sleep,
                undo=undo,
                replay=replay
            )
        ) \
        .then(
            _it_was_handed_the_receipts(undo, replay)
        )


@pytest.mark.unit
def test_a_change_put_back_by_a_later_walk_is_put_back_under_its_incident_s_receipts(
) -> None:
    replay = Replay(_SOME_INCIDENT_ID)

    Scenario() \
        .given(
            undo := an_undo_that_put_it_back(DONT_CARE_FLAG)
        ) \
        .when(
            lambda: settle_the_refutation(
                an_action_setting(DONT_CARE_FLAG, enabled=False).action_type,
                Performed(said=DONT_CARE_WHAT_IT_DID,
                          undo_descriptor=an_undo_descriptor_for(DONT_CARE_FLAG)),
                THE_SERVICE_WAS_STILL_FAILING,
                undo=undo,
                replay=replay
            )
        ) \
        .then(
            _it_was_handed_the_receipts(undo, replay)
        )


@pytest.mark.unit
def test_the_change_s_arrival_is_waited_for_under_the_incident_s_receipts() -> None:
    # A rollout's progress is read through the platform, and only whoever
    # chooses that read knows it is one - so the choosing is handed the receipts.
    replay = Replay(_SOME_INCIDENT_ID)
    arrivals: MagicMock = create_autospec(ArrivalFor, instance=True)
    arrivals.return_value = an_action_in_force_at_once

    Scenario() \
        .when(
            lambda: take_action(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                settings=_some_mitigation_settings(),
                thresholds=_some_thresholds(),
                plan=DONT_CARE_PLAN,
                acted_from=_CLAIMED_AT,
                writes=the_writes(
                    set_state=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                fetch_metrics=metrics_reading(a_recovered_window()),
                now=a_clock_frozen_at(ACTION_TIME),
                sleep=dont_care_sleep,
                arrivals=arrivals,
                undo=an_undo_nobody_calls(),
                replay=replay
            )
        ) \
        .then(
            _it_was_handed_the_receipts(arrivals, replay)
        )


@pytest.mark.unit
def test_a_plan_worked_out_for_an_incident_leaves_a_receipt() -> None:
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .when(
            lambda: plan_action(
                _a_scale_out_of(SOME_APPLICATION),
                writes=the_writes(plan_scale_out=_a_scale_out_planner_answering(
                    a_plan_of(_a_resize_descriptor_for(SOME_APPLICATION))
                )),
                replay=Replay(_SOME_INCIDENT_ID, receipts.take)
            )
        ) \
        .then(
            _receipts_were_filed_for(receipts, [PLAN_SCALE_OUT_TOOL])
        )


@pytest.mark.unit
def test_whether_a_claim_s_change_was_made_asked_for_an_incident_leaves_a_receipt() -> None:
    the_plan = a_plan_of(_a_resize_descriptor_for(SOME_APPLICATION))
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .when(
            lambda: whether_it_was_made(
                _a_scale_out_of(SOME_APPLICATION), the_plan,
                writes=the_writes(whether_scale_out_was_made=_a_made_read_answering(
                    NotMade(left_behind=None)
                )),
                replay=Replay(_SOME_INCIDENT_ID, receipts.take)
            )
        ) \
        .then(
            _receipts_were_filed_for(receipts, [WHETHER_SCALE_OUT_WAS_MADE_TOOL])
        )


def _receipts_were_filed_for(receipts: Kept[ReplayEntry],
                             tools: list[str]) -> Assertion[object]:
    """That the calls made kept receipts under exactly these tools - a read made
    on every look kept once per look - and every one under the incident they
    were made for."""
    def assertion(_: object) -> bool:
        filed = [entry.target for entry in receipts.taken]
        whose = {(entry.incident_id, entry.call_type) for entry in receipts.taken}

        if sorted(set(filed)) != sorted(tools):
            raise AssertionError(f"Expected receipts for {tools}, got {filed}.")

        if whose != {(_SOME_INCIDENT_ID, CallType.MCP)}:
            raise AssertionError(
                f"Expected every receipt a tool call of [{_SOME_INCIDENT_ID}], got {whose}."
            )

        return True

    return assertion


def _it_was_handed_the_receipts(collaborator: MagicMock,
                                replay: Replay) -> Assertion[object]:
    """That every call to `collaborator` was handed the incident's receipts."""
    def assertion(_: object) -> bool:
        handed = [asked.kwargs.get("replay") for asked in collaborator.call_args_list]

        if not handed or any(one is not replay for one in handed):
            raise AssertionError(
                f"Expected every call handed the incident's receipts, got {handed}."
            )

        return True

    return assertion
