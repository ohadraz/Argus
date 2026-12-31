from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Literal, TypedDict, Unpack, cast
from unittest.mock import MagicMock, call, create_autospec

import pytest
from anomaly import AnomalyThresholds
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    dont_care_sleep,
    one_record_was_logged,
    the_answer_was,
)
from core import Now, RunLost, Sleep, new_id, the_minute, to_iso
from core.still_wanted import StillWanted
from evidence_contract import AlertRuleStanding, MetricBucket, ServiceUnderRule
from incident_events import IncidentEvent, Narrator, Publisher, RecoveryChecked
from investigation_contract import EstablishedOnset
from mitigation import (
    Action,
    ChangeMade,
    IncidentWaitedOn,
    Mitigator,
    NobodyCanSay,
    Outcome,
    PutBackOwed,
    UndoAttempt,
    Undone,
    Verdict,
)
from mitigation.arriving import ArrivalFor, HasArrived
from mitigation.changed_beside import ReadWhatElseChanged, WhatElseChanged, in_words
from mitigation.kinds import (
    ActionKind,
    KindOf,
    Performed,
    UndoableKind,
    UndoingKindOf,
    undo_change,
)
from mitigation.settings import MitigationSettings
from mitigation.tier_ports import MetricsFetcher, PerformingWrites, RuleReader
from mitigation.trying import UndoChange, WatchTheService
from mitigation.watching import Settled
from mitigation_contract import (
    AUTOSCALER_PINS,
    DEPLOYMENT_PLATFORM,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    CapacityRestored,
    ChangeFound,
    ChangeKind,
    ChangeRefused,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    DiscardCacheEntries,
    Made,
    NotMade,
    OnAService,
    OutcomeUnknown,
    PinAutoscaler,
    Planned,
    ReplicaUndo,
    RestartedService,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
    WriteTierUnreachable,
    a_change_made_since,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
    an_unreachable_platform,
    with_what_it_left,
)

from mitigation_test.framework.assertions import the_verdict_is
from mitigation_test.framework.attempts import a_measured_onset
from mitigation_test.framework.builders import (
    ACTION_TIME,
    DONT_CARE_FLAG,
    THE_ONSET,
    a_call_answering,
    a_call_raising,
    a_clock_frozen_at,
    a_deployment,
    a_discard_removing,
    a_plan_of,
    a_still_failing_window,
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
    nobody_wants_it_any_more,
    somebody_changed_it,
    the_way_back,
    the_writes,
    wanted_all_along,
)

_SOME_INCIDENT_ID = new_id()
_SOME_SERVICE = "kukibuki-service"
# What the transport says of a call it sent and got no answer to.
DONT_CARE_WHAT_THE_TRANSPORT_SAID = "the call was sent and its answer never came back"
# What a write refused for a lost run says.
A_NEWER_CLAIM_HOLDS_THE_RUN = "a newer claim holds this run"
_A_MINUTE = timedelta(minutes=1)
_A_MINUTE_IN_SECONDS = int(_A_MINUTE.total_seconds())

# Words nothing reads: what a kind said it did, why a tier refused, why the
# service, a rule or a rollout could not be read, how a kind usually puts a
# change back, and what an undo found.
DONT_CARE_WHAT_IT_DID = "dont care what it did"
SOME_THING_IT_DID = "set flag [some-flag] OFF"
WHAT_THE_WATCH_FOUND = "the service was back at its own level"
WHAT_THE_READ_FOUND = "some-account set it at 14:05"
DONT_CARE_REFUSAL = "dont care why it refused"

DONT_CARE_HOW_IT_IS_PUT_BACK = "to dont care"
DONT_CARE_WHAT_THE_UNDO_FOUND = "dont care what the undo found"

# What the watch says where the service was still at the incident's level when
# the time it was given ran out - the finding a refuted change is owed back for,
# quoted rather than paraphrased because the finding is what the row keeps.
THE_SERVICE_WAS_STILL_FAILING = (
    "the service was still at the incident's level when the verification wait "
    "ran out"
)

# How often an attempt asks whether it is still wanted before its write: once,
# immediately before it. The watch, stood in, asks nothing.
THE_QUESTIONS_AN_ATTEMPT_ASKS_BEFORE_ITS_WRITE = 1

# What a refuted change the incident ended before it was put back carries as
# the undo's words, beside no undo at all.
IT_WAS_NOT_PUT_BACK = "was not put back: a person ended the incident before it could be"

# The two moments a refutation's ending is noted at, in the order they happen.
_OWED = "owed back"
_PUT_BACK = "put back"

# A plan nothing in a case reads: the kind hands it to a write that is stood
# in, and the case is about what came after. A case taking an action with no
# plan - a restart, a discard - hands `None`, which is what such an action has.
DONT_CARE_PLAN = a_plan_of(an_undo_descriptor_for(DONT_CARE_FLAG))

# What the service is read through where a case keeps count of the looks:
# nothing reads what it answers.
DONT_CARE_METRICS = metrics_reading([])

# Why a stood-in watch settled, where nothing reads it.
DONT_CARE_WHY_IT_SETTLED = "dont care why it settled"

# A verdict the watch can settle on, and the two that leave a change unjudged.
type _Settles = Literal[Verdict.CONFIRMED, Verdict.REFUTED, Verdict.ESCALATED, Verdict.STOPPED]

type _Unjudged = Literal[Verdict.ESCALATED, Verdict.STOPPED]

# What every action here is dated from: when its claim was written, before the
# write, and in the minute ACTION_TIME falls inside - so the minute a case's
# window is built around is the action's own, whatever plan it was taken on.
_CLAIMED_AT = ACTION_TIME - timedelta(seconds=1)

SOME_SERVICE = "io-shop"
THE_REVISION_IT_WAS_ON = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
THE_REVISION_IT_ROLLED_BACK_TO = "9b1c4e7a2f3d5c6b8a9e0f1d2c3b4a5e6f7d8c9b"

# The ceiling's refusal, in the words the write tier raises it with. Quoted
# rather than paraphrased, because what these cases are about is that those
# words reach the walk: a test inventing its own sentence would go on passing
# while the reason was being dropped somewhere between the tier and the record,
# and an escalation with no reason on it is indistinguishable from a platform
# that fell over.
THE_CEILING_REFUSED = (
    f"[{SOME_SERVICE}] is running [12] replicas, which is as large as Argus "
    f"may make it ([12])"
)
# The two refusals a pin can meet, in the words the write tier raises them with,
# and quoted for the reason the ceiling's are. The pair is the point: one is an
# estate with nothing left to hold still, the other a platform that would not
# make the change - and they are told apart by the refusal's kind rather than by
# their wording, so a case matching on the words would pass whichever verdict it
# got.
THE_AUTOSCALER_HAS_NO_ROOM_LEFT = (
    f"[{SOME_SERVICE}]'s autoscaler may fall to [6] replicas and rise to "
    f"[6], and the highest floor Argus may ask for is [6] - so there is no room "
    f"left between the two and nothing here for a pin to stop"
)
THE_PATCH_WAS_REFUSED = (
    f"the platform would not patch [{SOME_SERVICE}]'s autoscaler"
)
# What the tier says when the platform was not there to be asked, and what it
# says when the platform answered and said no. Two constants because the pair of
# tests they belong to exists precisely to keep the two apart - a suite that used
# one string for both would pass with the branches swapped.
THE_PLATFORM_DID_NOT_ANSWER = "the deployment platform did not answer"
THE_ROLLBACK_WAS_REFUSED = (
    f"the platform would not roll [{SOME_SERVICE}] back"
)
# What a rollback leaves behind when the platform goes after the suspension
# landed: reconciliation suspended, the revision unmoved. A real descriptor
# rather than an invented shape, because what is asserted is that this exact
# value reaches the outcome.
WHAT_THE_ROLLBACK_LEFT = DeploymentRollbackUndo(
    service=SOME_SERVICE,
    was_on=DeploymentRef(id="41", revision="0f1e2d3"),
    rolled_back_to=DeploymentRef(id="40", revision="9e8d7c6"),
    was_reconciling_itself=True
)

# A count somebody set since the plan, in the words the write tier refuses it
# with. Quoted rather than paraphrased for the reason the ceiling's refusal is.
SOMEBODY_SCALED_IT = (
    f"[{SOME_SERVICE}] is running [5] replicas, where the plan found [3] and "
    f"asked for [6] - somebody has scaled it since"
)
# A flag the plan found already as the action asks, in the tier's words.
THE_FLAG_IS_ALREADY_AS_ASKED = f"flag [{DONT_CARE_FLAG}] is already ON"
SOME_CACHE_KEY = "io-shop:summary:shopper-3"

# How long the verification waits. Stated so that the settings read nothing
# from the environment, and read by nothing here: no case runs the real watch,
# the one thing that waits.
A_SHORT_WAIT_IN_SECONDS = 180.0

# The rule that paged, for an alert about a series. What an action on one is
# judged by: the rule defines what "acceptable" is for the service, as it would
# for a responder - so whether the rule stopped firing is the verdict, and the
# metrics are read only to date the recovery.
SOME_RULE = "some-rule"

# What a case putting a change and the looks after it in order keeps of each.
_MADE = "made"
_LOOKED = "looked"


# How late the metrics source reports, for the cases that never watch by it.
DONT_CARE_REPORTING_LAG = 0


class _Ports(TypedDict, total=False):
    """Any of what a Mitigator is built from, named by a case that means it."""

    settings: MitigationSettings
    metrics_reporting_lag_minutes: int
    thresholds: AnomalyThresholds
    fetch_metrics: MetricsFetcher
    read_rule: RuleReader
    arrivals: ArrivalFor
    writes: PerformingWrites
    undo: UndoChange
    what_else_changed: ReadWhatElseChanged
    publisher: Publisher
    now: Now
    sleep: Sleep
    kinds: KindOf
    undoing_kinds: UndoingKindOf
    watch_the_service: WatchTheService


def _a_mitigator(**instead: Unpack[_Ports]) -> Mitigator:
    """A Mitigator every one of whose ports is a stand-in nobody wired, but for
    those a case names: this suite's settings and thresholds, a clock frozen at
    `ACTION_TIME`, a sleeper that takes no time, and the kinds production has.
    Built afresh at each call, so no case hears another's."""
    built = Mitigator(settings=_some_mitigation_settings(), thresholds=_some_thresholds(),
                      metrics_reporting_lag_minutes=DONT_CARE_REPORTING_LAG,
                      fetch_metrics=create_autospec(MetricsFetcher, instance=True,
                                                    return_value=[]),
                      read_rule=create_autospec(RuleReader, instance=True),
                      arrivals=create_autospec(ArrivalFor, instance=True),
                      writes=the_writes(), undo=an_undo_nobody_calls(),
                      what_else_changed=_histories_saying(WhatElseChanged([], [])),
                      publisher=create_autospec(Publisher, instance=True),
                      now=a_clock_frozen_at(ACTION_TIME), sleep=dont_care_sleep,
                      watch_the_service=create_autospec(WatchTheService, instance=True))

    return replace(built, **instead)


class _Incident(TypedDict, total=False):
    """Any of what the wait knows of its incident, named by a case that means it."""

    incident_id: str
    service: str
    still_wanted: StillWanted
    onset: datetime | None
    incident_began: EstablishedOnset | None
    rule: str | None


def _an_incident_waited_on(**instead: Unpack[_Incident]) -> IncidentWaitedOn:
    """An incident wanted throughout, whose alert stated no onset and named no
    rule and which nothing dated. A case names what it knows instead."""
    known = IncidentWaitedOn(incident_id=_SOME_INCIDENT_ID, service=_SOME_SERVICE,
                             still_wanted=wanted_all_along(), onset=None,
                             incident_began=None, rule=None)

    return replace(known, **instead)


class _AskedWith(TypedDict):
    """What a Mitigator is asked to take an action with, beside the admission."""

    plan: Planned[Any] | None
    acted_from: datetime
    waiting_on: IncidentWaitedOn
    change_made: ChangeMade
    put_back_owed: PutBackOwed


class _Instead(TypedDict, total=False):
    """Any of `_AskedWith`, named by a case that asks with it instead."""

    plan: Planned[Any] | None
    acted_from: datetime
    waiting_on: IncidentWaitedOn
    change_made: ChangeMade
    put_back_owed: PutBackOwed


def _asked_with(**instead: Unpack[_Instead]) -> _AskedWith:
    """What taking an action is asked with, as a case about something else needs
    it: a plan nothing reads, the claim's moment `_CLAIMED_AT`, an incident
    wanted throughout, and nobody listening for the change or its put-back. A
    case names what it asks with instead."""
    built = _AskedWith(plan=DONT_CARE_PLAN, acted_from=_CLAIMED_AT,
                       waiting_on=_an_incident_waited_on(),
                       change_made=_dont_care_change_made,
                       put_back_owed=_dont_care_put_back_owed)
    built.update(instead)

    return built


def _dont_care_change_made(dont_care_way_back: UndoDescriptor | None) -> None:
    """Told of a change made, in a case about something else."""


def _dont_care_put_back_owed(dont_care_because: str) -> None:
    """Told of a change owed back, in a case about something else."""


@pytest.mark.unit
def test_an_action_nobody_admitted_is_never_written() -> None:
    # §13's gate as the Mitigator meets it: what it writes is what the autonomy
    # policy admitted, and a bare action is not that, however well formed. The
    # type checker refuses the call - which is why it carries an ignore, and why
    # that ignore is reported as unused, and the typecheck fails, the day
    # `Mitigator.take` accepts an action again - and a caller nothing type-checked
    # is refused before anything reaches the tier.
    Scenario() \
        .given(writes := the_writes()) \
        .when(attempting(
            lambda: _a_mitigator(writes=writes).take(
                an_action_setting(DONT_CARE_FLAG, enabled=False),  # type: ignore[arg-type]
                **_asked_with()
            )
        )) \
        .then(all_of(
            an_error_was_raised(TypeError),
            _nothing_was_written_by(writes)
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
            lambda: _a_mitigator(writes=the_writes(make=set_state)).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                **_asked_with(waiting_on=_an_incident_waited_on(
                                  still_wanted=nobody_wanted_it_before_it_was_taken()
                              ))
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
            lambda: _a_mitigator(
                fetch_metrics=_each_look_kept_in(happened, DONT_CARE_METRICS),
                writes=the_writes(
                    make=_a_flag_setter_changing_from(
                        DONT_CARE_FLAG, was_enabled=some_old_state
                    )
                ),
                watch_the_service=_a_watch_reading_what_it_was_handed(Verdict.CONFIRMED)
            ).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                **_asked_with(change_made=_each_change_kept_in(happened))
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
                              the_writes(make=_a_flag_setter_changing_from(
                                  DONT_CARE_FLAG, was_enabled=False)),
                              nobody_wanted_it_before_it_was_taken()),
                     id="stopped-before-the-write"),
        pytest.param(lambda: (_a_pin_of(SOME_SERVICE),
                              the_writes(make=_a_pinner_with_no_room_left(
                                  THE_AUTOSCALER_HAS_NO_ROOM_LEFT)),
                              wanted_all_along()),
                     id="nowhere-left-to-go"),
        pytest.param(lambda: (_a_rollback_of(SOME_SERVICE),
                              the_writes(make=_a_roller_that_cannot_reach_the_platform(
                                  THE_PLATFORM_DID_NOT_ANSWER)),
                              wanted_all_along()),
                     id="platform-unreachable"),
        pytest.param(lambda: (an_action_setting(DONT_CARE_FLAG, enabled=True),
                              the_writes(make=_a_flag_setter_that_cannot_write(
                                  DONT_CARE_REFUSAL)),
                              wanted_all_along()),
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
            lambda: _a_mitigator(writes=the_attempt[1]).take(
                an_admission_of(the_attempt[0]),
                **_asked_with(change_made=_each_change_kept_in(happened),
                              waiting_on=_an_incident_waited_on(still_wanted=the_attempt[2]))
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
            lambda: _a_mitigator(writes=the_writes(make=set_state)).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                **_asked_with()
            ),
            even=RunLost
        )) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "an_action_lost_after_it_was_sent",
    [
        pytest.param(lambda: (an_action_restarting(SOME_SERVICE), None,
                              the_writes(restart_service=_a_restarter_whose_answer_was_lost())),
                     id="restart"),
        pytest.param(lambda: (_a_discard_of(SOME_SERVICE, (SOME_CACHE_KEY,)), None,
                              the_writes(discard_cache_entries=_a_discard_whose_answer_was_lost())),
                     id="discard"),
        pytest.param(lambda: (_a_rollback_of(SOME_SERVICE),
                              a_plan_of(_a_rollback_descriptor_for(SOME_SERVICE)),
                              the_writes(make=_a_roller_whose_answer_was_lost())),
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
            lambda: _a_mitigator(writes=the_attempt[2]).take(
                # Never watched: the answer is lost before the wait begins.
                an_admission_of(the_attempt[0]),
                **_asked_with(plan=the_attempt[1], change_made=_each_change_kept_in(happened))
            )
        )) \
        .then(all_of(
            an_error_was_raised(OutcomeUnknown),
            _no_change_was_told(happened)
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
            lambda: _a_mitigator(writes=the_writes(make=set_state),
                                 watch_the_service=_a_watch_settling(Verdict.STOPPED)).take(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                **_asked_with(
                    plan=some_plan,
                    waiting_on=_an_incident_waited_on(still_wanted=nobody_wants_it_any_more())
                )
            )
        ) \
        .then(all_of(
            _the_flag_was_written_from(set_state, some_plan, enabled=(not some_old_state)),
            _the_undo_carried_is(an_undo_descriptor_for(some_flag, was_enabled=some_old_state))
        ))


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
            lambda: _a_mitigator(undo=an_undo_putting_flags_back(set_state, nobody_changed_it()),
                                 writes=the_writes(make=set_state),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=set_state),
                                 watch_the_service=_a_watch_settling(Verdict.CONFIRMED)).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                **_asked_with()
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
            lambda: _a_mitigator(undo=an_undo_putting_flags_back(set_state, nobody_changed_it()),
                                 writes=the_writes(make=set_state),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
                an_admission_of(an_action_setting(some_flag, enabled=False)),
                **_asked_with()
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
            lambda: _a_mitigator(undo=an_undo_putting_flags_back(set_state, somebody_changed_it()),
                                 writes=the_writes(make=set_state),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                **_asked_with(plan=some_plan)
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
            some_old_state := False,
            set_state := _a_flag_setter_changing_from(some_flag, was_enabled=some_old_state)
        ) \
        .when(
            lambda: _a_mitigator(undo=an_undo_putting_flags_back(set_state, somebody_changed_it()),
                                 writes=the_writes(make=set_state),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                **_asked_with()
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
            lambda: _a_mitigator(
                undo=undo,
                watch_the_service=_a_watch_settling(Verdict.REFUTED),
                kinds=_every_action_is(
                    _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
                )
            ).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                **_asked_with()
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
            lambda: _a_mitigator(undo=an_undo_putting_flags_back(set_state, nobody_can_say()),
                                 writes=the_writes(make=set_state),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
                an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=set_state)).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                **_asked_with()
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
        .when(lambda: _a_mitigator(undo=undo,
                                   writes=the_writes(
                                       make=_a_flag_setter_changing_from(
                                           some_flag, was_enabled=some_old_state
                                       )
                                   ),
                                   watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
            an_admission_of(an_action_setting(some_flag, enabled=(not some_old_state))),
            **_asked_with()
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
    # handed and its own writes, and to open the account of a confirmed attempt
    # with the kind's own sentence - closed with the watch's for what it found,
    # which is also the reason a later round is told. So both sentences here
    # are stand-ins, and any others would do.
    some_said = "did some-thing to [some-service]"
    some_finding = "some-thing came back"
    some_action = an_action_setting(DONT_CARE_FLAG, enabled=True)
    some_plan = a_plan_of(an_undo_descriptor_for(DONT_CARE_FLAG))
    set_state = a_call_answering(FLAG_CHANGES, an_undo_descriptor_for(DONT_CARE_FLAG))

    Scenario() \
        .given(
            the_kind := _a_kind_that_did(some_said, an_undo_descriptor_for(DONT_CARE_FLAG))
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(make=set_state),
                kinds=_every_action_is(the_kind),
                watch_the_service=_a_watch_settling(Verdict.CONFIRMED, some_finding)
            ).take(
                an_admission_of(some_action),
                **_asked_with(plan=some_plan)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_kind_performed(the_kind, some_action, some_plan, over=set_state),
            _the_detail_is(f"{some_said} and {some_finding}"),
            _the_reason_is(some_finding)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.ESCALATED, Verdict.STOPPED],
                         ids=["nothing-measured", "stopped-while-watched"])
def test_a_watch_that_reached_no_verdict_leaves_the_change_where_it_is_unjudged(
        verdict: _Unjudged) -> None:
    # Nothing was measured, or a person ended the incident before anything
    # was: either way nothing was judged, so the change stays where the action
    # left it, carrying what would put it back - what to do about it is a
    # person's, and the one thing that must not happen is Argus deciding it by
    # default. The candidate was tried all the same, and the account says so in
    # the kind's words for the change and the watch's for why it ended there.
    some_said = "did some-thing to [some-service]"
    some_finding = "some-thing kept the watch from a verdict"
    some_change = an_undo_descriptor_for(DONT_CARE_FLAG)

    Scenario() \
        .given(
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: _a_mitigator(undo=undo,
                                 kinds=_every_action_is(_a_kind_that_did(some_said, some_change)),
                                 watch_the_service=_a_watch_settling(verdict, some_finding)).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                **_asked_with()
            )
        ) \
        .then(all_of(
            the_verdict_is(verdict),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=True),
            _the_detail_is(f"{some_said}, and {some_finding}"),
            # Nothing was judged, so there is no reason for a later round to read.
            _the_reason_is(None),
            _nothing_was_put_back_through(undo),
            _the_undo_carried_is(some_change)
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
            lambda: _a_mitigator(undo=an_undo_that_put_it_back(DONT_CARE_FLAG),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED),
                                 kinds=_every_action_is(
                                     _a_kind_that_did(DONT_CARE_WHAT_IT_DID, what_it_left)
                                 ),
                                 undoing_kinds=_every_change_is(the_kind_undoing_it)).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                **_asked_with()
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
            lambda: _a_mitigator(undo=lambda dont_care_descriptor, **dont_care: UndoAttempt(
                                     subject=DONT_CARE_FLAG, outcome=Undone.RESTORED,
                                     detail=DONT_CARE_WHAT_THE_UNDO_FOUND, said_as=some_telling
                                 ),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED),
                                 kinds=_every_action_is(
                                     _a_kind_that_did(DONT_CARE_WHAT_IT_DID, what_it_left)
                                 ),
                                 undoing_kinds=_every_change_is(the_kind_undoing_it)).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                **_asked_with()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_detail_closes_with(f"so {some_telling}")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("undone", list(Undone))
@pytest.mark.parametrize("reconciliation_put_back", [True, False],
                         ids=["its-reconciliation-came-back", "its-reconciliation-did-not"])
def test_whether_a_refuted_change_s_reconciliation_came_back_travels_on_the_outcome(
    undone: Undone, *, reconciliation_put_back: bool
) -> None:
    # Two halves put back, and either failing is not established - which alone
    # cannot say whether the sync Argus suspended is still suspended. The row
    # keeps what the undo said of it, so the account of the incident does not
    # name a stopped sync that was resumed.
    Scenario() \
        .given(
            undo := _an_undo_answering(undone, reconciliation_put_back=reconciliation_put_back)
        ) \
        .when(
            lambda: _a_mitigator(
                undo=undo,
                watch_the_service=_a_watch_settling(Verdict.REFUTED),
                kinds=_every_action_is(
                    _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
                )
            ).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                **_asked_with()
            )
        ) \
        .then(
            _whether_its_reconciliation_came_back_is_carried_as(expected=reconciliation_put_back)
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("settled", "an_undo", "verdict"),
    [
        pytest.param(Verdict.CONFIRMED, an_undo_nobody_calls, Verdict.CONFIRMED, id="confirmed"),
        pytest.param(Verdict.REFUTED, an_undo_that_put_it_back, Verdict.REFUTED,
                     id="refuted-and-put-back"),
        pytest.param(Verdict.REFUTED, lambda: _an_undo_answering(Undone.LEFT_AS_FOUND),
                     Verdict.REFUTED, id="refuted-and-left-as-found"),
        pytest.param(Verdict.REFUTED, lambda: _an_undo_answering(Undone.NOT_ESTABLISHED),
                     Verdict.ESCALATED, id="escalated-after-the-undo-failed"),
        pytest.param(Verdict.REFUTED, lambda: _an_undo_answering(Undone.LEFT_STANDING),
                     Verdict.ESCALATED, id="escalated-after-the-change-was-left-standing"),
        pytest.param(Verdict.ESCALATED, an_undo_nobody_calls, Verdict.ESCALATED,
                     id="nothing-measured"),
        pytest.param(Verdict.STOPPED, an_undo_nobody_calls, Verdict.STOPPED,
                     id="stopped-while-watched")
    ]
)
def test_the_change_s_way_back_travels_on_the_outcome_whatever_the_verdict(
    settled: _Settles,
    an_undo: Callable[[], MagicMock],
    verdict: Verdict
) -> None:
    # The walk writes this descriptor to the action's row, and a withdrawal
    # hours later puts the change back from it. Carried whether the change was
    # kept, put back, left as somebody else found it, could not be put back, or
    # was never judged: what the row records is what was changed, not what
    # became of it, and an outcome that dropped it on any one verdict is a
    # change nobody can find.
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
            lambda: _a_mitigator(undo=an_undo(),
                                 kinds=_every_action_is(the_kind),
                                 watch_the_service=_a_watch_settling(settled)).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
                **_asked_with()
            )
        ) \
        .then(all_of(
            the_verdict_is(verdict),
            # The descriptor is the tier's own account of the change it made.
            _what_it_left_is_known(expected=True),
            _the_undo_carried_is(what_it_left)
        ))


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
            lambda: _a_mitigator(kinds=_every_action_is(restart_could_not_be_taken)).take(
                an_admission_of(an_action_restarting(SOME_SERVICE)),
                **_asked_with(plan=None)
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
            lambda: _a_mitigator(writes=the_writes(
                                     make=nothing_was_ever_written,
                                     restart_service=_a_restarter_bringing_up(some_leaking_service)
                                 ),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
                an_admission_of(an_action_restarting(some_leaking_service)),
                **_asked_with(plan=None)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _the_flag_was_written_to(nothing_was_ever_written, times=0),
            _the_detail_mentions("nothing to put back"),
            _there_is_nothing_to_put_back()
        ))


@pytest.mark.unit
def test_a_scale_out_at_the_ceiling_reaches_the_walk_as_the_refusal_it_is() -> None:
    # An escalation with the bound's own sentence on it. Nothing was changed, so
    # there is no verdict to reach - but the reason matters more here than for
    # any other failure to act: "Argus has run out of room to grow this
    # deployment" is a sentence somebody can do something about, where a bare
    # escalation reads as a platform that could not be reached.
    some_intent = f"scale [{SOME_SERVICE}] out"

    Scenario() \
        .given(
            the_deployment_is_as_large_as_it_may_get := _a_kind_that_cannot(
                RuntimeError(THE_CEILING_REFUSED), intent=some_intent
            )
        ) \
        .when(
            lambda: _a_mitigator(
                kinds=_every_action_is(the_deployment_is_as_large_as_it_may_get)
            ).take(
                an_admission_of(_a_scale_out_of(SOME_SERVICE)),
                **_asked_with()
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
    some_intent = f"stop [{SOME_SERVICE}]'s autoscaler scaling it down"

    Scenario() \
        .given(
            the_autoscaler_is_already_held_still := _a_kind_that_cannot(
                ChangeRefused(an_exhausted_action(THE_AUTOSCALER_HAS_NO_ROOM_LEFT)),
                intent=some_intent
            )
        ) \
        .when(
            lambda: _a_mitigator(kinds=_every_action_is(the_autoscaler_is_already_held_still)).take(
                an_admission_of(_a_pin_of(SOME_SERVICE)),
                **_asked_with()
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
    # wrong. An exhausted action is a refusal like any other, so the broad
    # handler reached first swallows the exhausted case into an escalation - which
    # is the failure this pair is written around. This case is the other
    # direction: an ordinary refusal must *not* become the new verdict.
    #
    # The distinction is not a taxonomy. The tier raises both, and only the one
    # that changed nothing is refused as exhausted: a refused patch can fire
    # after sync was already suspended, so the estate is in a state nobody can
    # name and a human has to look. Reading that as "nothing left to do" would
    # move the walk on from a deployment it has half-changed.
    some_intent = f"stop [{SOME_SERVICE}]'s autoscaler scaling it down"

    Scenario() \
        .given(
            the_platform_would_not_patch_it := _a_kind_that_cannot(
                ChangeRefused(with_what_it_left(THE_PATCH_WAS_REFUSED, None)),
                intent=some_intent
            )
        ) \
        .when(
            lambda: _a_mitigator(kinds=_every_action_is(the_platform_would_not_patch_it)).take(
                an_admission_of(_a_pin_of(SOME_SERVICE)),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=the_platform_was_not_answering)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=the_platform_refused_it)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=the_platform_refused_it)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=the_platform_refused_it)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=the_answer_was_lost)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with()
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
    roll_back = a_call_raising(ROLLBACKS, RuntimeError(dont_care_failure))

    Scenario() \
        .given(roll_back) \
        .when(
            lambda: _a_mitigator(writes=the_writes(make=roll_back)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=the_platform_was_not_answering)).take(
                an_admission_of(_a_pin_of(SOME_SERVICE)),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=the_platform_went_mid_rollback)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with()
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
            lambda: _a_mitigator(writes=the_writes(make=the_platform_went_mid_rollback)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with()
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
            some_plan := a_plan_of(_a_rollback_descriptor_for(SOME_SERVICE)),
            roll_back := _a_roller_returning(SOME_SERVICE)
        ) \
        .when(
            lambda: _a_mitigator(writes=the_writes(make=roll_back),
                                 watch_the_service=_a_watch_settling(Verdict.CONFIRMED)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with(plan=some_plan)
            )
        ) \
        .then(
            _the_write_was_handed(roll_back, ROLLBACKS, some_plan)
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
            watch := _a_watch_settling(Verdict.REFUTED),
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: _a_mitigator(undo=undo,
                                 writes=the_writes(make=somebody_scaled_it),
                                 watch_the_service=watch).take(
                an_admission_of(_a_scale_out_of(SOME_SERVICE)),
                **_asked_with(change_made=_each_change_kept_in(happened))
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
            _the_watch_was_never_asked(watch),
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
                SOMEBODY_SCALED_IT, left_behind=_a_resize_descriptor_for(SOME_SERVICE),
                performed=performed
            )
        ) \
        .when(
            lambda: _a_mitigator(writes=the_writes(make=somebody_scaled_it)).take(
                an_admission_of(_a_scale_out_of(SOME_SERVICE)),
                **_asked_with()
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
            what_an_earlier_asking_left := _a_resize_descriptor_for(SOME_SERVICE),
            somebody_scaled_it := _a_scaler_finding_it_changed_since(
                SOMEBODY_SCALED_IT, left_behind=what_an_earlier_asking_left
            )
        ) \
        .when(
            lambda: _a_mitigator(writes=the_writes(make=somebody_scaled_it)).take(
                an_admission_of(_a_scale_out_of(SOME_SERVICE)),
                **_asked_with(change_made=_each_change_kept_in(happened))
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
            what_an_earlier_asking_left := _a_resize_descriptor_for(SOME_SERVICE),
            somebody_moved_it_after := _a_scaler_finding_it_changed_since(
                SOMEBODY_SCALED_IT, left_behind=what_an_earlier_asking_left, performed=True
            ),
            watch := _a_watch_settling(Verdict.REFUTED),
            undo := an_undo_nobody_calls()
        ) \
        .when(
            lambda: _a_mitigator(undo=undo,
                                 writes=the_writes(make=somebody_moved_it_after),
                                 watch_the_service=watch).take(
                an_admission_of(_a_scale_out_of(SOME_SERVICE)),
                **_asked_with(change_made=_each_change_kept_in(happened))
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
            _the_watch_was_never_asked(watch),
            _nothing_was_put_back_through(undo)
        ))


@pytest.mark.unit
def test_an_undoable_action_is_planned_by_its_kind_through_the_write_tier() -> None:
    # The plan is asked before the claim, and what the tier answers is what the
    # claim carries and the write is later handed back. Nothing about it is
    # worked out here.
    Scenario() \
        .given(
            some_plan := a_plan_of(_a_resize_descriptor_for(SOME_SERVICE)),
            planning := _a_scale_out_planner_answering(some_plan)
        ) \
        .when(
            lambda: _a_mitigator(writes=the_writes(plan=planning)).plan(
                _a_scale_out_of(SOME_SERVICE)
            )
        ) \
        .then(all_of(
            _the_plan_is(some_plan),
            _the_write_was_handed(planning, SCALE_OUTS,
                                  OnAService(service=SOME_SERVICE))
        ))


@pytest.mark.unit
@pytest.mark.parametrize("an_action", [
    pytest.param(lambda: an_action_restarting(SOME_SERVICE), id="restart"),
    pytest.param(lambda: _a_discard_of(SOME_SERVICE, (SOME_CACHE_KEY,)), id="discard")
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
            lambda: _a_mitigator().plan(
                action
            )
        ) \
        .then(
            _the_plan_is(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("an_action", "its", "refusal", "intent"), [
    pytest.param(lambda: _a_scale_out_of(SOME_SERVICE), SCALE_OUTS,
                 THE_CEILING_REFUSED, f"scale [{SOME_SERVICE}] out", id="at-the-ceiling"),
    pytest.param(lambda: an_action_setting(DONT_CARE_FLAG, enabled=True), FLAG_CHANGES,
                 THE_FLAG_IS_ALREADY_AS_ASKED, f"set flag [{DONT_CARE_FLAG}] ON",
                 id="flag-already-as-asked")
])
def test_a_plan_refused_as_spent_is_not_attempted_as_a_spent_write_was(
    an_action: Callable[[], Action], its: ChangeKind[Any, Any], refusal: str, intent: str
) -> None:
    # The bounds that used to refuse the write now refuse the plan, before
    # anything is claimed or touched - and the walk has to read them exactly as
    # it read the write's: a bound Argus holds is a reason to try the next
    # candidate, never to wake somebody, and never a refutation of anything.
    Scenario() \
        .given(
            nothing_left_to_do := a_call_raising(
                its, ChangeRefused(an_exhausted_action(refusal))
            )
        ) \
        .when(
            lambda: _a_mitigator(writes=the_writes(plan=nothing_left_to_do)).plan(
                an_action()
            )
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
            the_platform_was_not_answering := a_call_raising(
                ROLLBACKS,
                ChangeRefused(
                    an_unreachable_platform(platform=DEPLOYMENT_PLATFORM,
                                            said=THE_PLATFORM_DID_NOT_ANSWER,
                                            undo_descriptor=None)
                )
            )
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(plan=the_platform_was_not_answering)
            ).plan(
                _a_rollback_of(SOME_SERVICE)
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
    pytest.param(ChangeRefused(with_what_it_left(THE_ROLLBACK_WAS_REFUSED, None)),
                 id="refused-without-saying-what-it-left"),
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
            the_plan_failed := a_call_raising(ROLLBACKS, failure)
        ) \
        .when(
            lambda: _a_mitigator(writes=the_writes(plan=the_plan_failed)).plan(
                _a_rollback_of(SOME_SERVICE)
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
def test_a_plan_that_finds_the_write_server_away_is_left_to_a_later_try() -> None:
    # An outcome would end the incident over the seconds a new version of the server takes.
    # Nothing is claimed yet and nothing was written, so asking later loses nothing.
    the_server_is_away = a_call_raising(ROLLBACKS, WriteTierUnreachable("no session"))

    with pytest.raises(WriteTierUnreachable):
        _a_mitigator(writes=the_writes(plan=the_server_is_away)).plan(
            _a_rollback_of(SOME_SERVICE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("an_action", [
    pytest.param(lambda: an_action_restarting(SOME_SERVICE), id="restart"),
    pytest.param(lambda: _a_discard_of(SOME_SERVICE, (SOME_CACHE_KEY,)), id="discard")
])
def test_an_action_with_nothing_to_plan_that_finds_the_write_server_away_is_left_to_a_later_try(
    an_action: Callable[[], Action]
) -> None:
    # Asked before it is claimed: met at the write, the outage would leave a claim with no
    # plan on it, and nobody could say whether the action was taken.
    the_server_is_away: MagicMock = create_autospec(PerformingWrites, instance=True).is_there
    the_server_is_away.side_effect = WriteTierUnreachable("no session")

    with pytest.raises(WriteTierUnreachable):
        _a_mitigator(writes=the_writes(is_there=the_server_is_away)).plan(an_action())


@pytest.mark.unit
def test_a_planned_write_that_was_never_sent_is_left_to_a_later_try() -> None:
    # The claim holds the plan, so the later try asks whether the change was made, and
    # takes it.
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            the_server_is_away := a_call_raising(ROLLBACKS, WriteTierUnreachable("no session"))
        ) \
        .when(attempting(
            lambda: _a_mitigator(writes=the_writes(make=the_server_is_away)).take(
                an_admission_of(_a_rollback_of(SOME_SERVICE)),
                **_asked_with(plan=a_plan_of(_a_rollback_descriptor_for(SOME_SERVICE)),
                              change_made=_each_change_kept_in(happened))
            )
        )) \
        .then(all_of(
            an_error_was_raised(WriteTierUnreachable),
            _no_change_was_told(happened)
        ))


@pytest.mark.unit
def test_a_restart_that_was_never_sent_escalates_knowing_it_left_nothing() -> None:
    # The server answered before the claim and was gone by the write. The claim holds no
    # plan for a later try to ask with, so the attempt ends - and nothing was sent, so
    # what it left is known.
    Scenario() \
        .given(
            restart := _a_restarter_whose_server_is_away()
        ) \
        .when(
            lambda: _a_mitigator(writes=the_writes(restart_service=restart)).take(
                an_admission_of(an_action_restarting(SOME_SERVICE)),
                **_asked_with(plan=None)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=False),
            _what_it_left_is_known(expected=True),
            _there_is_nothing_to_put_back()
        ))


@pytest.mark.unit
def test_whether_a_change_is_still_argus_s_is_answered_as_the_write_tier_found_it() -> None:
    # What a walk resumed after the worker that made the change died asks before it
    # watches it. Asked about a flag, the one kind whose answer needs the plan as well as
    # the way back. How each kind asks is its own suite's.
    some_flag = "a-flag-somebody-may-have-set-since"
    the_answer = ChangeFound(still_argus_s=False, found="somebody set it since")

    Scenario() \
        .given(
            the_plan := a_plan_of(an_undo_descriptor_for(some_flag)),
            asking := _a_flag_s_check_answering(the_answer)
        ) \
        .when(
            lambda: _a_mitigator(writes=the_writes(flag_still_argus_s=asking)).still_argus_s(
                the_plan, the_plan.descriptor
            )
        ) \
        .then(all_of(
            the_answer_was(the_answer),
            _the_write_was_handed(asking, the_plan, the_plan.descriptor)
        ))


@pytest.mark.unit
def test_a_resumed_watch_does_not_take_rows_restored_before_the_write_answered_as_the_sight(
) -> None:
    # The watch dates the action's minute by what it is handed, not by when it
    # began watching - which, on a resumed walk, is minutes after the write. So a
    # change an earlier worker made is watched from when its claim was written,
    # and against the onset the alert stated, as the one a live walk made is.
    Scenario() \
        .given(
            watch := _a_watch_settling(Verdict.CONFIRMED)
        ) \
        .when(lambda: _a_mitigator(watch_the_service=watch).watch(
            an_action_setting(DONT_CARE_FLAG, enabled=True),
            a_plan_of(an_undo_descriptor_for(DONT_CARE_FLAG)),
            Performed(said=DONT_CARE_WHAT_IT_DID,
                      undo_descriptor=an_undo_descriptor_for(DONT_CARE_FLAG)),
            acted_from=_CLAIMED_AT,
            waiting_on=_an_incident_waited_on(onset=THE_ONSET),
            put_back_owed=_dont_care_put_back_owed
        )) \
        .then(
            _the_watch_was_handed(watch, acted_from=_CLAIMED_AT, onset=THE_ONSET)
        )


def _histories_saying(answer: WhatElseChanged) -> MagicMock:
    """What somebody else changed, as both histories say it of any service."""
    histories: MagicMock = create_autospec(ReadWhatElseChanged, return_value=answer)

    return histories


def _the_histories_were_asked(histories: MagicMock,
                              service: str,
                              *,
                              since: datetime) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        asked = [(call.args, call.kwargs) for call in histories.call_args_list]

        if asked != [((service,), {"since": since})]:
            raise AssertionError(
                f"Expected what else changed to be asked once, of [{service}] since "
                f"[{since}], got {asked}."
            )

        return True

    return assertion


def _the_histories_were_never_asked(histories: MagicMock) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if histories.call_args_list:
            raise AssertionError(
                f"Expected nobody to ask what else changed, got {histories.call_args_list}."
            )

        return True

    return assertion


def _a_flag_s_check_answering(found: ChangeFound) -> MagicMock:
    """The write tier's read of whether a flag is still as Argus left it."""
    check: MagicMock = create_autospec(PerformingWrites, instance=True).flag_still_argus_s
    check.return_value = found

    return check


def _a_restarter_bringing_up(service: str) -> MagicMock:
    """Answers as the real restarter does - with the process that came up.

    The start time it reports is arbitrary here: what makes a restart checkable
    is that it *moved*, and the tier that performed it is the only thing in a
    position to have waited for that. By the time an outcome is being judged,
    the question is what the service did next.
    """
    dont_care_start_time = 1_756_000_600.0
    restart: MagicMock = create_autospec(PerformingWrites, instance=True).restart_service
    restart.return_value = RestartedService(
        service=service, process_start_time_seconds=dont_care_start_time
    )

    return restart


def _a_flag_setter_changing_from(flag: str, *, was_enabled: bool) -> MagicMock:
    """Answers as the real write does - with the descriptor that would put the
    change back."""
    return a_call_answering(FLAG_CHANGES, an_undo_descriptor_for(flag, was_enabled=was_enabled))


def _a_flag_setter_that_cannot_write(failure: str) -> MagicMock:
    """The provider refuses the write, so the flag never moved."""
    return a_call_raising(FLAG_CHANGES, RuntimeError(failure))


def _a_restarter_whose_answer_was_lost() -> MagicMock:
    """The tier was asked to restart and never answered, and the transport
    would not ask a second time."""
    restart: MagicMock = create_autospec(PerformingWrites, instance=True).restart_service
    restart.side_effect = OutcomeUnknown(DONT_CARE_WHAT_THE_TRANSPORT_SAID)

    return restart


def _a_restarter_whose_server_is_away() -> MagicMock:
    """The tier was not there to be asked, so no restart was sent."""
    restart: MagicMock = create_autospec(PerformingWrites, instance=True).restart_service
    restart.side_effect = WriteTierUnreachable("no session")

    return restart


def _a_discard_whose_answer_was_lost() -> MagicMock:
    """The tier was asked to discard and never answered, and the transport
    would not ask a second time."""
    discarding: MagicMock = create_autospec(PerformingWrites, instance=True).discard_cache_entries
    discarding.side_effect = OutcomeUnknown(DONT_CARE_WHAT_THE_TRANSPORT_SAID)

    return discarding


def _a_roller_whose_answer_was_lost() -> MagicMock:
    """The tier was asked to roll back and never answered, and the transport's
    second asking got no answer either."""
    return a_call_raising(ROLLBACKS, OutcomeUnknown(DONT_CARE_WHAT_THE_TRANSPORT_SAID))


def _a_flag_setter_told_the_run_was_lost() -> MagicMock:
    """The write tier refuses the write: the run is a newer claim's."""
    return a_call_raising(FLAG_CHANGES, RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN))


def _a_flag_setter_that_cannot_put_it_back(flag: str, failure: str) -> MagicMock:
    """Setting the flag works; putting it back is what fails."""
    set_state = a_call_answering(FLAG_CHANGES, an_undo_descriptor_for(flag))
    set_state.side_effect = [an_undo_descriptor_for(flag), RuntimeError(failure)]

    return set_state


def _an_undo_that_restores(flag: str) -> MagicMock:
    undo: MagicMock = create_autospec(UndoChange, instance=True)
    undo.return_value = UndoAttempt(
        subject=flag, outcome=Undone.RESTORED, detail=f"flag [{flag}] was put back"
    )

    return undo


def _an_undo_answering(outcome: Undone,
                       *, reconciliation_put_back: bool | None = None) -> MagicMock:
    """An undo that found this, about a change whose subject nothing reads."""
    undo: MagicMock = create_autospec(UndoChange, instance=True)
    undo.return_value = UndoAttempt(
        subject=DONT_CARE_FLAG, outcome=outcome, detail="dont care what it found",
        reconciliation_put_back=reconciliation_put_back
    )

    return undo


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
    dont_care_count = 1

    Scenario() \
        .given(
            nothing_was_put_back := an_undo_nobody_calls()
        ) \
        .when(
            lambda: _a_mitigator(undo=nothing_was_put_back,
                                 writes=the_writes(
                                     discard_cache_entries=a_discard_removing(dont_care_count)),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
                an_admission_of(_a_discard_of(SOME_SERVICE, (SOME_CACHE_KEY,))),
                **_asked_with(plan=None)
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _no_undo_was_asked_for(nothing_was_put_back),
            _there_is_nothing_to_put_back(),
            _the_detail_mentions("no undo was owed"),
            _the_detail_does_not_mention("nothing to put back")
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


def _a_deployment_left_suspended(found: str) -> DeploymentRestored:
    """A rollback the write tier left as somebody set it, the reconciliation Argus
    suspended still suspended."""
    return DeploymentRestored(revision_put_back=False, reconciliation_put_back=False,
                              left_because=found, reconciliation_still_suspended=True)


def _a_kind_putting_it_back_as(ending: str) -> MagicMock:
    """A kind that ends the sentence of a change put back with these words."""
    kind: MagicMock = create_autospec(UndoableKind, instance=True)
    kind.put_back_as.return_value = ending
    kind.still_argus_s.return_value = ChangeFound(still_argus_s=True)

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
                        plan: Planned[Any],
                        over: MagicMock) -> Assertion[Outcome]:
    """That the kind performed this action once, from this plan, over writes that
    reach `over`, the Mitigator's own: known by where a write made through what
    the kind was handed arrives."""
    def assertion(dont_care_outcome: Outcome) -> bool:
        performed = kind.perform.call_args_list

        if [asked.args[:2] for asked in performed] != [(action, plan)]:
            raise AssertionError(
                f"Expected the kind to perform [{action}] once from the plan it was "
                f"handed, got {performed}"
            )

        performed[0].args[2].make(FLAG_CHANGES, plan)

        if over.call_args_list != [call(FLAG_CHANGES, plan)]:
            raise AssertionError(
                f"Expected a write by the kind to reach the Mitigator's own, got "
                f"{over.call_args_list}"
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
        its, planned = set_state.call_args.args
        written = FLAG_CHANGES.to_make(planned)["enabled"]

        if (its, planned.descriptor.flag, written) != (FLAG_CHANGES, flag, enabled):
            raise AssertionError(
                f"Expected flag [{flag}] to be set to [{enabled}], "
                f"got {set_state.call_args}."
            )

        return True

    return assertion


def _the_flag_was_written_from(set_state: MagicMock,
                               plan: Planned[Any],
                               *, enabled: bool) -> Assertion[Outcome]:
    """The action's own write, last: handed the plan the claim carries, which is of
    the state asked for - where `_the_flag_was_set_to` is a put-back, handed a plan
    of the flag worked out as it is put back, to the state it is put back to."""
    def assertion(_outcome: Outcome) -> bool:
        written = FLAG_CHANGES.to_make(plan)["enabled"]

        if (set_state.call_args, written) != (call(FLAG_CHANGES, plan), enabled):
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


def _whether_its_reconciliation_came_back_is_carried_as(
    *, expected: bool | None
) -> Assertion[Outcome]:
    """What the undo said of the sync Argus suspended, carried for the action's
    row, which keeps which half of a put-back came back."""
    def assertion(outcome: Outcome) -> bool:
        if outcome.reconciliation_put_back is not expected:
            raise AssertionError(
                f"Expected the outcome to carry whether its sync was put back as "
                f"[{expected}], got [{outcome.reconciliation_put_back}]."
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


def _some_mitigation_settings() -> MitigationSettings:
    """How Mitigation behaves, as this suite sets it.

    Every field is stated, so that nothing is read from the environment the
    suite runs in, and nothing here reads one: no case runs the real watch, so
    the wait and the reporting lag are never reached. The watch a case stands in is handed
    them, which is all they are for.
    """
    return as_handed(MitigationSettings)(
        mitigation_verification_timeout_seconds=A_SHORT_WAIT_IN_SECONDS
    )


def _some_thresholds() -> AnomalyThresholds:
    """Where recovery is judged from - the defaults, stated rather than read."""
    return AnomalyThresholds(
        deviations_from_baseline=3.0,
        persistence_minutes=2,
        recovery_fraction_of_the_rise=0.8
    )


def _a_rollback_of(service: str) -> RollBackDeployment:
    return RollBackDeployment(service=service)


def _a_rollback_descriptor_for(service: str,
                               *, was_reconciling_itself: bool = True) -> DeploymentRollbackUndo:
    return DeploymentRollbackUndo(
        service=service,
        was_on=DeploymentRef(id="2", revision=THE_REVISION_IT_WAS_ON),
        rolled_back_to=DeploymentRef(id="1", revision=THE_REVISION_IT_ROLLED_BACK_TO),
        was_reconciling_itself=was_reconciling_itself
    )


def _a_roller_returning(service: str) -> MagicMock:
    """Answers as the real roller does - with the descriptor recording both
    things it changed.

    Both, because rolling a deployment back means suspending the platform's
    own reconciliation first: it refuses otherwise, and would re-apply the
    revision being rolled away from at the next pass.
    """
    return a_call_answering(ROLLBACKS, _a_rollback_descriptor_for(service))


def _a_roller_that_cannot_reach_the_platform(failure: str) -> MagicMock:
    """Answers as the tier does when the platform was not there to be asked.

    A refusal of a platform that did not answer rather than a bare error,
    because that is what the tier's client raises when a tool refuses as one - a
    case raising anything else would exercise a failure production cannot
    produce. In the words of the refusal the tier builds rather than words
    written out here, so this stays true if how those words are said changes.
    """
    return a_call_raising(ROLLBACKS, ChangeRefused(an_unreachable_platform(
        platform=DEPLOYMENT_PLATFORM, said=failure, undo_descriptor=None
    )))


def _a_roller_that_cannot(failure: str) -> MagicMock:
    """Answers as the tier does when the rollback itself was refused.

    An ordinary refusal, which is the whole of what it stands for: the same tier
    raises this and an unreachable platform, and only the one that means every
    action through the platform is unavailable is refused as that.
    """
    return a_call_raising(ROLLBACKS, ChangeRefused(with_what_it_left(failure, None)))


def _a_pinner_that_cannot_reach_the_platform(failure: str) -> MagicMock:
    """The pin's version of `_a_roller_that_cannot_reach_the_platform`."""
    return a_call_raising(AUTOSCALER_PINS, ChangeRefused(an_unreachable_platform(
        platform=DEPLOYMENT_PLATFORM, said=failure, undo_descriptor=None
    )))


def _a_scale_out_of(service: str) -> ScaleOut:
    return ScaleOut(service=service)


def _a_resize_descriptor_for(service: str) -> ReplicaUndo:
    return ReplicaUndo(
        service=service,
        was_replicas=3,
        replicas_asked_for=6,
        was_reconciling_itself=True
    )


def _a_scale_out_planner_answering(plan: Planned[ReplicaUndo]) -> MagicMock:
    return a_call_answering(SCALE_OUTS, plan)


def _a_scaler_finding_it_changed_since(finding: str,
                                       left_behind: UndoDescriptor | None = None,
                                       *, performed: bool = False) -> MagicMock:
    """Answers as the tier's client does when the write tier found the estate
    changed since the plan: the tier's own refusal, carrying what this claim's marks
    show already landed - `None` where nothing of this claim's did - and
    whether this claim's own change was among it.

    In the words of the refusal the tier builds rather than words written out
    here, so this stays true if how those words are said changes."""
    return a_call_raising(SCALE_OUTS, ChangeRefused(
        a_change_made_since(finding, left_behind, performed=performed)
    ))


def _the_write_was_handed(write: MagicMock, *expected: object) -> Assertion[object]:
    """Asked once, for exactly this: the kind's row, and what the call takes beside
    it."""
    def assertion(dont_care_answer: object) -> bool:
        if write.call_args_list != [call(*expected)]:
            raise AssertionError(
                f"Expected it to be asked once for {list(expected)}, got "
                f"{write.call_args_list}"
            )

        return True

    return assertion


def _the_rule_read_was(read_rule: MagicMock, expected: str,
                       service: str) -> Assertion[object]:
    """The rule's standing read once, by the rule's name and for the service the
    incident is on - `call_args_list` compared directly for the reason
    `_the_write_was_handed` gives."""
    def assertion(dont_care_answer: object) -> bool:
        if read_rule.call_args_list != [call(expected, service=service)]:
            raise AssertionError(
                f"Expected the standing of rule [{expected}] read once for [{service}], got "
                f"{read_rule.call_args_list}."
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


def _a_pin_of(service: str) -> PinAutoscaler:
    return PinAutoscaler(service=service)


def _a_pinner_with_no_room_left(refusal: str) -> MagicMock:
    """Answers as the tier does when there is nothing left to hold still.

    An exhausted refusal rather than a bare error, because that is what the
    tier's client raises when a tool refuses an action as exhausted - a case raising anything
    else would be exercising a failure production cannot produce. In the words of
    the refusal the tier builds rather than words written out here, so this stays
    true if how those words are said changes.
    """
    return a_call_raising(AUTOSCALER_PINS, ChangeRefused(an_exhausted_action(refusal)))


def _a_roller_that_lost_the_platform_mid_action(failure: str) -> MagicMock:
    """The platform went after reconciliation was suspended.

    The half of the rollback that changed something. What it left behind is one
    boolean, this tier put it there, and the descriptor that puts it back travels
    on the failure - so the caller is told both that the platform is gone and
    that an application is sitting un-reconciled.
    """
    return a_call_raising(ROLLBACKS, ChangeRefused(an_unreachable_platform(
        DEPLOYMENT_PLATFORM, failure, undo_descriptor=WHAT_THE_ROLLBACK_LEFT
    )))


def _a_roller_refusing_saying_what_it_left(
    failure: str, left_behind: UndoDescriptor | None
) -> MagicMock:
    """Answers as the tier does when the platform said no and the tier can say
    what it left: that refusal, as the tier's client raises it."""
    return a_call_raising(
        ROLLBACKS, ChangeRefused(a_refusal_saying_what_it_left(failure, left_behind))
    )


def _a_roller_failing_with_what_it_left(failure: str,
                                        left_behind: UndoDescriptor) -> MagicMock:
    """Answers as the tier does when a change request's answer was lost after an
    earlier change landed: what it knows it left, and not that it is all."""
    return a_call_raising(ROLLBACKS, ChangeRefused(with_what_it_left(failure, left_behind)))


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
    def looked(*, service: str, rule: str | None) -> list[MetricBucket]:
        happened.append((_LOOKED, None))

        return read(service=service, rule=rule)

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


@pytest.mark.unit
def test_the_incidents_service_is_re_read_for_the_rule_that_paged() -> None:
    # On the rule's path the window dates the recovery, and the minute it should
    # date is the one the rule's own series came back in. Read without the rule,
    # the window carries the five fixed series alone, and on an incident only
    # that series departed in the minute recorded is one nothing was wrong in -
    # so the read the watch is handed is bound to the rule. And to the service the
    # alert is about, which is not always the one acted on: a dependency restarted
    # for this incident is judged by whether this service came back.
    some_incidents_service = "shuki-service"
    fetch_metrics: MagicMock = create_autospec(
        MetricsFetcher, instance=True, return_value=a_still_failing_window()
    )

    Scenario() \
        .when(
            lambda: _a_mitigator(
                fetch_metrics=fetch_metrics,
                writes=the_writes(
                    make=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                read_rule=_a_rule_reader_answering(DONT_CARE_STANDING),
                watch_the_service=_a_watch_reading_what_it_was_handed(Verdict.CONFIRMED)
            ).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                **_asked_with(waiting_on=_an_incident_waited_on(service=some_incidents_service,
                                                                rule=SOME_RULE))
            )
        ) \
        .then(
            _the_service_was_read_for(fetch_metrics, some_incidents_service, SOME_RULE)
        )


@pytest.mark.unit
def test_the_watch_reads_the_rule_that_paged_by_its_name() -> None:
    # The walk binds one way to read rules for every incident, and which rule
    # this one is about is the alert's - so the read the watch is handed is
    # bound to it.
    some_incidents_service = "shuki-service"
    read_rule: MagicMock = create_autospec(RuleReader, instance=True,
                                           return_value=DONT_CARE_STANDING)

    Scenario() \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(
                    make=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                read_rule=read_rule,
                watch_the_service=_a_watch_reading_what_it_was_handed(Verdict.CONFIRMED)
            ).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                **_asked_with(waiting_on=_an_incident_waited_on(service=some_incidents_service,
                                                                rule=SOME_RULE))
            )
        ) \
        .then(
            _the_rule_read_was(read_rule, SOME_RULE, some_incidents_service)
        )


@pytest.mark.unit
def test_an_action_on_an_alert_naming_no_rule_reads_no_rule() -> None:
    # The walk binds a way to read rules for every incident; an alert that named
    # none is judged without one, so the watch is handed none to read.
    Scenario() \
        .given(
            dont_care_rules := create_autospec(RuleReader),
            watch := _a_watch_reading_what_it_was_handed(Verdict.CONFIRMED)
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(
                    make=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                read_rule=dont_care_rules,
                watch_the_service=watch
            ).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=False)),
                **_asked_with(waiting_on=_an_incident_waited_on(rule=None))
            )
        ) \
        .then(all_of(
            _the_watch_was_handed(watch, read_the_rule=None),
            _the_rule_was_never_read(dont_care_rules)
        ))


@pytest.mark.unit
def test_the_watch_is_handed_what_the_action_was_taken_with() -> None:
    # The watch decides the verdict, and from what it is handed alone: the
    # clock, the sleeper and the question asked before each look; how the
    # Mitigator is configured and where recovery is judged from; which kind of
    # action it waits on and when that action is dated from; and the incident
    # it narrates to, the onset its alert stated and the minute it began.
    # Handed anything else, it judges an action nobody took.
    published: list[IncidentEvent] = []
    some_now = a_clock_frozen_at(ACTION_TIME)
    some_sleep = dont_care_sleep
    some_settings = _some_mitigation_settings()
    some_reporting_lag = 7
    some_thresholds = _some_thresholds()
    some_action = an_action_setting(DONT_CARE_FLAG, enabled=False)
    some_minute_it_began = a_measured_onset(THE_ONSET)
    some_question = wanted_all_along()

    Scenario() \
        .given(
            watch := _a_watch_settling(Verdict.CONFIRMED)
        ) \
        .when(
            lambda: _a_mitigator(
                settings=some_settings,
                metrics_reporting_lag_minutes=some_reporting_lag,
                thresholds=some_thresholds,
                now=some_now,
                sleep=some_sleep,
                publisher=published.append,
                writes=the_writes(
                    make=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                watch_the_service=watch
            ).take(
                an_admission_of(some_action),
                **_asked_with(
                    acted_from=_CLAIMED_AT,
                    waiting_on=_an_incident_waited_on(incident_id=_SOME_INCIDENT_ID,
                                                      still_wanted=some_question,
                                                      onset=THE_ONSET,
                                                      incident_began=some_minute_it_began)
                )
            )
        ) \
        .then(all_of(
            _the_watch_was_handed(watch,
                                  now=some_now,
                                  sleep=some_sleep,
                                  still_wanted=some_question,
                                  settings=some_settings,
                                  reporting_lag_minutes=some_reporting_lag,
                                  thresholds=some_thresholds,
                                  action_type=some_action.action_type,
                                  acted_from=_CLAIMED_AT,
                                  onset=THE_ONSET,
                                  incident_began=some_minute_it_began),
            _what_the_watch_says_is_published_for(watch, _SOME_INCIDENT_ID, published)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("restarted", "a_dependency"), [
    pytest.param(_SOME_SERVICE, False, id="the service paged"),
    pytest.param("some-dependency-of-it", True, id="a dependency")
])
def test_the_watch_is_told_a_restart_was_of_a_dependency(
    restarted: str, *, a_dependency: bool
) -> None:
    # It reads the paged service's minutes, and asks its process only about a restart of
    # its own.
    Scenario() \
        .given(
            watch := _a_watch_settling(Verdict.CONFIRMED)
        ) \
        .when(lambda: _a_mitigator(
            writes=the_writes(restart_service=_a_restarter_bringing_up(restarted)),
            watch_the_service=watch
        ).take(
            an_admission_of(an_action_restarting(restarted)),
            **_asked_with(plan=None, waiting_on=_an_incident_waited_on(service=_SOME_SERVICE))
        )) \
        .then(_the_watch_was_handed(watch, a_dependency_was_restarted=a_dependency))


@pytest.mark.unit
def test_the_watch_waits_on_the_arrival_chosen_for_the_action() -> None:
    # Which arrival a change has to wait for depends on the action, and is
    # chosen once the action is known - so the watch waits on the one chosen
    # for this action, and no other. Told what the write left too: how many replicas
    # were asked for is nowhere else.
    some_action = an_action_setting(DONT_CARE_FLAG, enabled=False)
    the_arrival: MagicMock = create_autospec(HasArrived, instance=True)
    arrivals: MagicMock = create_autospec(ArrivalFor, instance=True, return_value=the_arrival)
    what_the_write_left = an_undo_descriptor_for(DONT_CARE_FLAG, was_enabled=True)

    Scenario() \
        .given(
            watch := _a_watch_settling(Verdict.CONFIRMED)
        ) \
        .when(
            lambda: _a_mitigator(
                arrivals=arrivals,
                writes=the_writes(
                    make=_a_flag_setter_changing_from(DONT_CARE_FLAG, was_enabled=True)
                ),
                watch_the_service=watch
            ).take(
                an_admission_of(some_action),
                **_asked_with()
            )
        ) \
        .then(all_of(
            _the_arrival_was_chosen_for(arrivals, some_action, what_the_write_left),
            _the_watch_waited_on(watch, the_arrival)
        ))


def _the_service_was_read_for(fetch_metrics: MagicMock,
                              service: str,
                              rule: str) -> Assertion[Outcome]:
    """That every read of the metrics was of this service, for this rule."""
    def assertion(dont_care_outcome: Outcome) -> bool:
        expected = {"service": service, "rule": rule}
        asked = [read.kwargs for read in fetch_metrics.call_args_list]
        if not asked or any(keywords != expected for keywords in asked):
            raise AssertionError(
                f"Expected every read of the metrics to be made as {expected}, got {asked}."
            )

        return True

    return assertion


def _a_rule_standing(*, service_is: ServiceUnderRule,
                     evaluated_at: datetime,
                     range_seconds: int = _A_MINUTE_IN_SECONDS,
                     interval_seconds: int = _A_MINUTE_IN_SECONDS,
                     keep_firing_for_seconds: int = 0) -> AlertRuleStanding:
    return AlertRuleStanding(
        rule=SOME_RULE,
        service_is=service_is,
        evaluated_at=evaluated_at,
        range_seconds=range_seconds,
        interval_seconds=interval_seconds,
        keep_firing_for_seconds=keep_firing_for_seconds,
        pending_seconds=0
    )


# What the rule that paged answers where the watch is stood in: nothing reads
# it.
DONT_CARE_STANDING = _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                      evaluated_at=ACTION_TIME)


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
            lambda: _a_mitigator(writes=the_writes(make=_a_flag_setter_changing_from(
                                     DONT_CARE_FLAG, was_enabled=some_old_state
                                 ))).take(
                an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=(not some_old_state))),
                **_asked_with(waiting_on=_an_incident_waited_on(
                                  still_wanted=nobody_wanted_it_before_it_was_taken()
                              ))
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
            a_rollback := _a_rollback_of(SOME_SERVICE)
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(make=_a_roller_that_cannot_reach_the_platform(
                    THE_PLATFORM_DID_NOT_ANSWER
                ))
            ).take(
                an_admission_of(a_rollback),
                **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "platform unreachable",
                                  values={"action_type": a_rollback.action_type,
                                          "failure": f"{DEPLOYMENT_PLATFORM} "
                                                     f"{THE_PLATFORM_DID_NOT_ANSWER}"})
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
            lambda: _a_mitigator(writes=the_writes(make=_a_flag_setter_that_cannot_write(
                                     dont_care_failure
                                 ))).take(
                an_admission_of(an_action),
                **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.WARNING,
                                  "action could not be performed",
                                  values={"action_type": an_action.action_type},
                                  failure=RuntimeError)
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
            lambda: _a_mitigator(undo=an_undo_putting_flags_back(set_state, nobody_changed_it()),
                                 writes=the_writes(make=set_state),
                                 watch_the_service=_a_watch_settling(Verdict.REFUTED)).take(
                an_admission_of(an_action),
                **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRYING, logging.ERROR,
                                  "change could not be put back",
                                  values={"action_type": an_action.action_type})
        )


@pytest.mark.unit
def test_what_is_left_of_a_change_taken_back_is_put_back_and_ends_with_a_person() -> None:
    # The count is gone and the sync Argus stopped for it is not back: left so, the
    # application receives nothing for a change that is not there. Nothing was measured,
    # so it is not judged, and nobody is told it is owed back: a walk resumed in between
    # finds the count taken back again.
    some_said = "scaled [some-service] out"
    some_finding = "what was asked for was taken back"
    what_the_undo_did = "had its count left to its autoscaler, and its sync was restored"
    some_change = _a_resize_descriptor_for(SOME_SERVICE)
    undo = create_autospec(UndoChange, instance=True)
    undo.return_value = UndoAttempt(
        subject=SOME_SERVICE, outcome=Undone.RESTORED, detail=what_the_undo_did,
        reconciliation_put_back=True
    )
    owed: list[tuple[str, str | None]] = []

    Scenario() \
        .given(undo) \
        .when(lambda: _a_mitigator(
            undo=undo,
            kinds=_every_action_is(_a_kind_that_did(some_said, some_change)),
            watch_the_service=_a_watch_finding_it_taken_back(some_finding)
        ).take(
            an_admission_of(_a_scale_out_of(SOME_SERVICE)),
            **_asked_with(put_back_owed=_each_put_back_owed_kept_in(owed))
        )) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=True),
            _the_reason_is(None),
            _the_change_was_put_back_through(undo),
            _putting_it_back_is_carried_as(Undone.RESTORED, what_the_undo_did),
            _whether_its_reconciliation_came_back_is_carried_as(expected=True),
            _it_carries_back(some_change),
            _the_detail_is(f"{some_said}, and {some_finding}; [{SOME_SERVICE}] "
                           f"{what_the_undo_did}"),
            _it_happened_in_order(owed, [])
        ))


@pytest.mark.unit
def test_a_count_a_person_set_in_place_of_argus_s_is_left_standing_and_said_so(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The real undo: what it finds is somebody's, and the sync stays off over it, which
    # only a person can decide about.
    some_finding = "somebody asked for fewer since"

    Scenario() \
        .given(
            undo := partial(undo_change, putting_back=the_way_back(
                put_back=a_call_answering(SCALE_OUTS, CapacityRestored(
                    count_put_back=False, reconciliation_put_back=False,
                    left_because=some_finding, reconciliation_still_suspended=True
                ))
            ))
        ) \
        .when(lambda: _a_mitigator(
            undo=undo,
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, _a_resize_descriptor_for(SOME_SERVICE))
            ),
            watch_the_service=_a_watch_finding_it_taken_back(DONT_CARE_WHY_IT_SETTLED)
        ).take(
            an_admission_of(_a_scale_out_of(SOME_SERVICE)),
            **_asked_with()
        )) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_became(Undone.LEFT_STANDING),
            _whether_its_reconciliation_came_back_is_carried_as(expected=False),
            _the_detail_mentions(some_finding),
            one_record_was_logged(caplog, THE_TRYING, logging.ERROR, "change left standing",
                                  values={"subject": SOME_SERVICE})
        ))


@pytest.mark.unit
def test_what_is_left_of_a_change_taken_back_is_not_put_back_once_somebody_ended_the_incident(
) -> None:
    # A withdrawal's unwinding puts it back, from the change the outcome carries.
    some_said = "scaled [some-service] out"
    some_finding = "what was asked for was taken back"
    some_change = _a_resize_descriptor_for(SOME_SERVICE)

    Scenario() \
        .given(
            undo := an_undo_nobody_calls()
        ) \
        .when(lambda: _a_mitigator(
            undo=undo,
            kinds=_every_action_is(_a_kind_that_did(some_said, some_change)),
            watch_the_service=_a_watch_finding_it_taken_back(some_finding)
        ).take(
            an_admission_of(_a_scale_out_of(SOME_SERVICE)),
            **_asked_with(waiting_on=_an_incident_waited_on(
                still_wanted=_wanted_for(THE_QUESTIONS_AN_ATTEMPT_ASKS_BEFORE_ITS_WRITE)
            ))
        )) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _nothing_was_put_back_through(undo),
            _it_was_not_put_back_and_says(IT_WAS_NOT_PUT_BACK),
            _the_detail_is(f"{some_said}, and {some_finding}, and it {IT_WAS_NOT_PUT_BACK}"),
            _it_carries_back(some_change)
        ))


@pytest.mark.unit
def test_a_write_server_away_as_what_was_taken_back_is_put_back_is_left_to_a_later_try() -> None:
    Scenario() \
        .given(
            undo := _an_undo_finding_the_write_server_away()
        ) \
        .when(attempting(lambda: _a_mitigator(
            undo=undo,
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, _a_resize_descriptor_for(SOME_SERVICE))
            ),
            watch_the_service=_a_watch_finding_it_taken_back(DONT_CARE_WHY_IT_SETTLED)
        ).take(
            an_admission_of(_a_scale_out_of(SOME_SERVICE)),
            **_asked_with()
        ))) \
        .then(an_error_was_raised(WriteTierUnreachable))


@pytest.mark.unit
def test_a_change_left_standing_is_logged_as_one_error(caplog: pytest.LogCaptureFixture) -> None:
    # Somebody else's rollout stands, and so does the suspension Argus made for
    # its own: only a person can decide about that, and one thing to decide is
    # one line. The real undo, because the second line was the kind's own.
    some_finding = "somebody rolled it out again since"

    Scenario() \
        .given(
            an_action := an_action_setting(DONT_CARE_FLAG, enabled=False),
            undo := partial(undo_change, putting_back=the_way_back(
                put_back=a_call_answering(ROLLBACKS, _a_deployment_left_suspended(some_finding))
            ))
        ) \
        .when(
            lambda: _a_mitigator(
                undo=undo,
                watch_the_service=_a_watch_settling(Verdict.REFUTED),
                kinds=_every_action_is(
                    _a_kind_that_did(DONT_CARE_WHAT_IT_DID, WHAT_THE_ROLLBACK_LEFT)
                )
            ).take(
                an_admission_of(an_action),
                **_asked_with()
            )
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            one_record_was_logged(caplog, THE_TRYING, logging.ERROR,
                                  "change left standing",
                                  values={"action_type": an_action.action_type,
                                          "subject": SOME_SERVICE}),
            _nothing_else_was_logged_as_wrong(caplog, "change left standing")
        ))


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
        .when(lambda: _a_mitigator(
            undo=undo,
            watch_the_service=_a_watch_settling(Verdict.REFUTED, THE_SERVICE_WAS_STILL_FAILING),
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
            )
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with(put_back_owed=_each_put_back_owed_kept_in(happened))
        )) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            _it_happened_in_order(happened, [(_OWED, THE_SERVICE_WAS_STILL_FAILING),
                                             (_PUT_BACK, None)])
        ))


@pytest.mark.unit
def test_a_refuted_change_whose_put_back_finds_the_write_server_away_is_told_as_owed_back() -> None:
    # Raised, so a later try puts it back - and told first, because that try knows by
    # what was told that the change was refuted, and does not watch it again.
    happened: list[tuple[str, str | None]] = []

    Scenario() \
        .given(
            undo := _an_undo_finding_the_write_server_away()
        ) \
        .when(attempting(lambda: _a_mitigator(
            undo=undo,
            watch_the_service=_a_watch_settling(Verdict.REFUTED, THE_SERVICE_WAS_STILL_FAILING),
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
            )
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with(put_back_owed=_each_put_back_owed_kept_in(happened))
        ))) \
        .then(all_of(
            an_error_was_raised(WriteTierUnreachable),
            _it_happened_in_order(happened, [(_OWED, THE_SERVICE_WAS_STILL_FAILING)])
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
        .when(lambda: _a_mitigator(
            undo=undo,
            watch_the_service=_a_watch_settling(Verdict.REFUTED, THE_SERVICE_WAS_STILL_FAILING),
            kinds=_every_action_is(_a_kind_that_did(some_words_for_the_change, some_change))
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with(put_back_owed=_each_put_back_owed_kept_in(happened),
                          waiting_on=_an_incident_waited_on(
                              still_wanted=_wanted_until_a_put_back_is_owed(happened)
                          ))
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
@pytest.mark.parametrize("verdict", [Verdict.CONFIRMED, Verdict.STOPPED, Verdict.ESCALATED],
                         ids=["confirmed", "stopped-while-watched", "nothing-measured"])
def test_a_change_the_watch_did_not_refute_is_owed_back_by_nobody(
        verdict: Literal[Verdict.CONFIRMED, Verdict.STOPPED, Verdict.ESCALATED]) -> None:
    # Confirmed, it stands; stopped or never measured, what to do with it is a
    # person's - so nothing is told as owed back.
    happened: list[tuple[str, str | None]] = []

    Scenario() \
        .given(
            a_listener := _each_put_back_owed_kept_in(happened)
        ) \
        .when(lambda: _a_mitigator(
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
            ),
            watch_the_service=_a_watch_settling(verdict)
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with(put_back_owed=a_listener)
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
        .when(lambda: _a_mitigator(
            kinds=_every_action_is(_a_kind_that_did(DONT_CARE_WHAT_IT_DID, None)),
            watch_the_service=_a_watch_settling(Verdict.REFUTED)
        ).take(
            an_admission_of(an_action_restarting(SOME_SERVICE)),
            **_asked_with(
                plan=None,
                put_back_owed=a_listener,
                waiting_on=_an_incident_waited_on(
                    still_wanted=_wanted_for(THE_QUESTIONS_AN_ATTEMPT_ASKS_BEFORE_ITS_WRITE)
                )
            )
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
        .when(lambda: _a_mitigator(watch_the_service=_a_watch_settling(Verdict.CONFIRMED)).watch(
            an_action_setting(DONT_CARE_FLAG, enabled=True),
            a_plan_of(the_change_made),
            Performed(said=DONT_CARE_WHAT_IT_DID, undo_descriptor=the_change_made),
            acted_from=_CLAIMED_AT,
            waiting_on=_an_incident_waited_on(),
            put_back_owed=_dont_care_put_back_owed
        )) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
@pytest.mark.parametrize("judged", [Verdict.CONFIRMED, Verdict.REFUTED])
@pytest.mark.parametrize(
    ("found", "said", "became"),
    [
        pytest.param(ChangeFound(still_argus_s=False, found=WHAT_THE_READ_FOUND),
                     "it has been changed since", Undone.LEFT_AS_FOUND, id="changed-since"),
        pytest.param(ChangeFound(still_argus_s=None, found=WHAT_THE_READ_FOUND),
                     "nothing can say whether it still stands as it was left", None,
                     id="nobody-can-say")
    ]
)
def test_a_change_not_known_to_have_stood_through_the_wait_is_a_person_s_and_not_judged(
    judged: _Settles,
    found: ChangeFound,
    said: str,
    became: Undone | None
) -> None:
    # A flag a person switched back during the wait: the minutes read after are
    # theirs as much as Argus's, so neither a recovery nor its want is put down to
    # the change. Nothing is put back, and the way back is kept for a withdrawal.
    owed: list[tuple[str, str | None]] = []

    Scenario() \
        .given(
            the_change_made := an_undo_descriptor_for(DONT_CARE_FLAG),
            asking := _a_flag_s_check_answering(found),
            the_plan := a_plan_of(the_change_made),
            undo := an_undo_nobody_calls()
        ) \
        .when(lambda: _a_mitigator(
            writes=the_writes(flag_still_argus_s=asking),
            undo=undo,
            kinds=_every_action_is(_a_kind_that_did(SOME_THING_IT_DID, the_change_made)),
            watch_the_service=_a_watch_settling(judged, because=WHAT_THE_WATCH_FOUND)
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with(plan=the_plan,
                          put_back_owed=_each_put_back_owed_kept_in(owed))
        )) \
        .then(all_of(
            _the_write_was_handed(asking, the_plan, the_change_made),
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=True),
            _the_undo_carried_is(the_change_made),
            _nothing_was_put_back_through(undo),
            _it_happened_in_order(owed, []),
            _the_detail_is(f"{SOME_THING_IT_DID}, but {said}: {WHAT_THE_READ_FOUND} - when "
                           f"the wait ended, {WHAT_THE_WATCH_FOUND}"),
            _it_became(became)
        ))


@pytest.mark.unit
def test_a_recovery_beside_somebody_s_own_change_is_not_put_down_to_argus_s() -> None:
    # A person rolls the bad deployment back a minute into the wait, and the service comes
    # back. Argus's flag had nothing to do with it, and credited it stays off, a fix is
    # asked for the wrong cause and the next incident like it is told that it worked.
    a_person_s_rollback = a_deployment()

    Scenario() \
        .given(
            the_change_made := an_undo_descriptor_for(DONT_CARE_FLAG),
            the_histories := _histories_saying(WhatElseChanged([a_person_s_rollback], [])),
            undo := an_undo_nobody_calls()
        ) \
        .when(lambda: _a_mitigator(
            undo=undo,
            what_else_changed=the_histories,
            kinds=_every_action_is(_a_kind_that_did(SOME_THING_IT_DID, the_change_made)),
            watch_the_service=_a_watch_settling(Verdict.CONFIRMED, because=WHAT_THE_WATCH_FOUND)
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with(waiting_on=_an_incident_waited_on(service=SOME_SERVICE))
        )) \
        .then(all_of(
            _the_histories_were_asked(the_histories, SOME_SERVICE, since=_CLAIMED_AT),
            the_verdict_is(Verdict.ESCALATED),
            _it_says_nothing_was_judged(),
            _it_says_it_was_performed(expected=True),
            _the_undo_carried_is(the_change_made),
            _nothing_was_put_back_through(undo),
            _the_reason_is(None),
            _the_detail_is(
                f"{SOME_THING_IT_DID} and {WHAT_THE_WATCH_FOUND}, but what brought the service "
                f"back is not established: during the wait somebody else made another change - "
                f"{in_words([a_person_s_rollback])}"
            )
        ))


@pytest.mark.unit
def test_a_history_nobody_could_read_is_said_beside_a_confirmation_and_does_not_change_it(
) -> None:
    some_reason = "the deployments of [io-shop] could not be read: the platform is away"

    Scenario() \
        .given(
            the_histories := _histories_saying(WhatElseChanged([], [some_reason]))
        ) \
        .when(lambda: _a_mitigator(
            what_else_changed=the_histories,
            kinds=_every_action_is(_a_kind_that_did(SOME_THING_IT_DID, None)),
            watch_the_service=_a_watch_settling(Verdict.CONFIRMED, because=WHAT_THE_WATCH_FOUND)
        ).take(
            an_admission_of(an_action_restarting(SOME_SERVICE)),
            **_asked_with(plan=None,
                          waiting_on=_an_incident_waited_on(service=SOME_SERVICE))
        )) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_reason_is(WHAT_THE_WATCH_FOUND),
            _the_detail_is(f"{SOME_THING_IT_DID} and {WHAT_THE_WATCH_FOUND} - whether anything "
                           f"else was changed during the wait is not known: {some_reason}")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.REFUTED, Verdict.ESCALATED, Verdict.STOPPED])
def test_what_else_was_changed_is_asked_of_a_recovery_alone(verdict: _Settles) -> None:
    # A service that did not come back credits nobody.
    Scenario() \
        .given(
            the_histories := _histories_saying(WhatElseChanged([], []))
        ) \
        .when(lambda: _a_mitigator(
            what_else_changed=the_histories,
            kinds=_every_action_is(_a_kind_that_did(DONT_CARE_WHAT_IT_DID, None)),
            watch_the_service=_a_watch_settling(verdict)
        ).take(
            an_admission_of(an_action_restarting(SOME_SERVICE)),
            **_asked_with(plan=None)
        )) \
        .then(
            _the_histories_were_never_asked(the_histories)
        )


@pytest.mark.unit
def test_a_change_overtaken_beside_a_stopped_sync_is_left_open_for_a_withdrawal() -> None:
    # Left as found says nothing of Argus's is left beside it, and a sync it stopped
    # may still be: nobody asked, so the row does not say.
    Scenario() \
        .given(
            asking := a_call_answering(ROLLBACKS, ChangeFound(still_argus_s=False))
        ) \
        .when(lambda: _a_mitigator(
            writes=the_writes(still_argus_s=asking),
            kinds=_every_action_is(_a_kind_that_did(DONT_CARE_WHAT_IT_DID,
                                                    WHAT_THE_ROLLBACK_LEFT)),
            watch_the_service=_a_watch_settling(Verdict.CONFIRMED)
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with()
        )) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            _it_became(None)
        ))


@pytest.mark.unit
def test_a_wait_that_judged_nothing_asks_nothing_of_the_change() -> None:
    # A person ended the incident: the withdrawal asks whose the change is.
    Scenario() \
        .given(
            asking := _a_flag_s_check_answering(ChangeFound(still_argus_s=False))
        ) \
        .when(lambda: _a_mitigator(
            writes=the_writes(flag_still_argus_s=asking),
            kinds=_every_action_is(_a_kind_that_did(DONT_CARE_WHAT_IT_DID,
                                                    an_undo_descriptor_for(DONT_CARE_FLAG))),
            watch_the_service=_a_watch_settling(Verdict.STOPPED)
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with()
        )) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _it_was_never_asked(asking)
        ))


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
        .when(lambda: _a_mitigator(undo=undo).settle(
            an_action_setting(DONT_CARE_FLAG, enabled=True).action_type,
            Performed(said=DONT_CARE_WHAT_IT_DID, undo_descriptor=some_change),
            THE_SERVICE_WAS_STILL_FAILING,
            still_wanted=wanted_all_along()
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
        .when(lambda: _a_mitigator(undo=undo).settle(
            an_action_setting(DONT_CARE_FLAG, enabled=True).action_type,
            Performed(said=some_words_for_the_change, undo_descriptor=some_change),
            THE_SERVICE_WAS_STILL_FAILING,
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


def _an_undo_finding_the_write_server_away() -> MagicMock:
    undo: MagicMock = create_autospec(UndoChange, instance=True)
    undo.side_effect = WriteTierUnreachable("no session")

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
        .when(attempting(lambda: _a_mitigator(
            undo=undo,
            watch_the_service=_a_watch_settling(Verdict.REFUTED),
            kinds=_every_action_is(
                _a_kind_that_did(DONT_CARE_WHAT_IT_DID, an_undo_descriptor_for(DONT_CARE_FLAG))
            )
        ).take(
            an_admission_of(an_action_setting(DONT_CARE_FLAG, enabled=True)),
            **_asked_with(put_back_owed=owed_on_a_lost_run)
        ), even=RunLost)) \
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


def _it_was_never_asked(asking: MagicMock) -> Assertion[Outcome]:
    def assertion(dont_care_outcome: Outcome) -> bool:
        if asking.called:
            raise AssertionError(
                f"Expected the write tier never asked, and it was {asking.call_args_list}."
            )

        return True

    return assertion


def _it_became(expected: Undone | None) -> Assertion[Outcome]:
    """What the outcome records as having become of the change."""
    def assertion(outcome: Outcome) -> bool:
        if outcome.undone != expected:
            raise AssertionError(
                f"Expected the change recorded as [{expected}], got [{outcome.undone}]."
            )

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
SOME_READ_NOBODY_COULD_ANSWER = f"could not read what [{SOME_SERVICE}] is now"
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
    the_plan = a_plan_of(_a_resize_descriptor_for(SOME_SERVICE))
    the_answer = an_answer(the_plan)

    Scenario() \
        .given(
            reading := _a_made_read_answering(the_answer)
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(was_made=reading)
            ).whether_it_was_made(
                _a_scale_out_of(SOME_SERVICE),
                the_plan,
                change_made=_dont_care_change_made
            )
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
    the_plan = a_plan_of(_a_resize_descriptor_for(SOME_SERVICE))
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            reading := _a_made_read_answering(an_answer(the_plan))
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(was_made=reading)
            ).whether_it_was_made(
                _a_scale_out_of(SOME_SERVICE),
                the_plan,
                change_made=_each_change_kept_in(happened)
            )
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
    # answered the way `Mitigator.take` answers it: the same outcome, and the
    # change told as made where this claim's own change had landed - and only
    # there. A resumed walk and a live one finding somebody acting on the
    # service read it the same way, by construction.
    what_an_earlier_asking_left = _a_resize_descriptor_for(SOME_SERVICE)
    the_plan = a_plan_of(what_an_earlier_asking_left)
    happened: list[tuple[str, UndoDescriptor | None]] = []
    the_live_walk_s_answer = _a_mitigator(
        writes=the_writes(make=_a_scaler_finding_it_changed_since(
            SOMEBODY_SCALED_IT, left_behind=what_an_earlier_asking_left, performed=performed
        ))
    ).take(
        an_admission_of(_a_scale_out_of(SOME_SERVICE)),
        **_asked_with(plan=the_plan)
    )

    Scenario() \
        .given(
            reading := _a_made_read_raising(_a_change_made_since_by_somebody(
                left_behind=what_an_earlier_asking_left, performed=performed
            ))
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(was_made=reading)
            ).whether_it_was_made(
                _a_scale_out_of(SOME_SERVICE),
                the_plan,
                change_made=_each_change_kept_in(happened)
            )
        ) \
        .then(all_of(
            _it_answered(the_live_walk_s_answer),
            told(happened, what_an_earlier_asking_left)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_refusal", [
    pytest.param(lambda: ChangeRefused(with_what_it_left(SOME_READ_NOBODY_COULD_ANSWER, None)),
                 id="refused"),
    pytest.param(lambda: ChangeRefused(an_unreachable_platform(
        platform=DEPLOYMENT_PLATFORM, said=SOME_READ_NOBODY_COULD_ANSWER, undo_descriptor=None
    )), id="platform-unreachable"),
    pytest.param(lambda: RuntimeError(SOME_READ_NOBODY_COULD_ANSWER), id="unexpected")
])
def test_a_read_that_could_not_say_whether_a_claim_s_change_was_made_says_nobody_can(
    a_refusal: Callable[[], Exception]
) -> None:
    # Not "nothing landed", which would have the walk act a second time on a
    # change the dead worker may have made; not an outcome, since no attempt was
    # made by this walk. Nobody can say, in the tier's words, and nothing told.
    happened: list[tuple[str, UndoDescriptor | None]] = []
    refused = a_refusal()

    Scenario() \
        .given(
            reading := _a_made_read_raising(refused)
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(was_made=reading)
            ).whether_it_was_made(
                _a_scale_out_of(SOME_SERVICE),
                a_plan_of(_a_resize_descriptor_for(SOME_SERVICE)),
                change_made=_each_change_kept_in(happened)
            )
        ) \
        .then(all_of(
            _it_answered(NobodyCanSay(because=str(refused), left_behind=None)),
            _no_change_was_told(happened)
        ))


@pytest.mark.unit
def test_a_read_refused_saying_what_it_left_says_nobody_can_and_carries_it() -> None:
    # The platform in a sync of its own: the read cannot say whether the change
    # was made, and the suspension this claim left found standing is kept on the
    # answer - a read that could not answer has not said nothing is out there.
    what_the_suspension_left = _a_resize_descriptor_for(SOME_SERVICE)
    happened: list[tuple[str, UndoDescriptor | None]] = []

    Scenario() \
        .given(
            reading := _a_made_read_raising(ChangeRefused(
                with_what_it_left(SOME_READ_NOBODY_COULD_ANSWER, what_the_suspension_left)
            ))
        ) \
        .when(
            lambda: _a_mitigator(
                writes=the_writes(was_made=reading)
            ).whether_it_was_made(
                _a_scale_out_of(SOME_SERVICE),
                a_plan_of(what_the_suspension_left),
                change_made=_each_change_kept_in(happened)
            )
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
            lambda: _a_mitigator(
                writes=the_writes(was_made=reading)
            ).whether_it_was_made(
                _a_scale_out_of(SOME_SERVICE),
                a_plan_of(_a_resize_descriptor_for(SOME_SERVICE)),
                change_made=_dont_care_change_made
            ),
            even=RunLost
        )) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.unit
def test_a_read_that_finds_the_write_server_away_is_left_to_a_later_try() -> None:
    # Said as nobody can say, the claim would be given up and the incident handed over
    # for some seconds' outage. The claim keeps its plan, so a later try asks again.
    Scenario() \
        .given(
            reading := _a_made_read_raising(WriteTierUnreachable("no session"))
        ) \
        .when(attempting(
            lambda: _a_mitigator(
                writes=the_writes(was_made=reading)
            ).whether_it_was_made(
                _a_scale_out_of(SOME_SERVICE),
                a_plan_of(_a_resize_descriptor_for(SOME_SERVICE)),
                change_made=_dont_care_change_made
            )
        )) \
        .then(
            an_error_was_raised(WriteTierUnreachable)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_read", [
    pytest.param(lambda: _a_made_read_answering(Made(
        descriptor=_a_resize_descriptor_for(SOME_SERVICE), made_at=SOME_MOMENT_IT_WAS_MADE
    )), id="made"),
    pytest.param(lambda: _a_made_read_answering(NotMade(left_behind=None)), id="nothing-landed"),
    pytest.param(lambda: _a_made_read_raising(_a_change_made_since_by_somebody(
        left_behind=_a_resize_descriptor_for(SOME_SERVICE), performed=True
    )), id="changed-since"),
    pytest.param(lambda: _a_made_read_raising(ChangeRefused(
        with_what_it_left(SOME_READ_NOBODY_COULD_ANSWER, None)
    )), id="nobody-can-say")
])
def test_asking_whether_a_claim_s_change_was_made_writes_nothing(
    a_read: Callable[[], MagicMock]
) -> None:
    # Whatever the answer, the asking changed nothing: a read that wrote would be
    # the second write it exists to rule out.
    Scenario() \
        .given(
            writes := the_writes(was_made=a_read())
        ) \
        .when(
            lambda: _a_mitigator(writes=writes).whether_it_was_made(
                _a_scale_out_of(SOME_SERVICE),
                a_plan_of(_a_resize_descriptor_for(SOME_SERVICE)),
                change_made=_dont_care_change_made
            )
        ) \
        .then(
            _nothing_was_written_by(writes)
        )


def _a_made_read_answering(answer: Made[ReplicaUndo] | NotMade[ReplicaUndo]) -> MagicMock:
    """The write tier's read of whether a scale-out was made, answering `answer`."""
    return a_call_answering(SCALE_OUTS, answer)


def _a_made_read_raising(failure: BaseException) -> MagicMock:
    """The write tier's read of whether a scale-out was made, raising `failure`
    as the tier's client raises it."""
    return a_call_raising(SCALE_OUTS, failure)


def _a_change_made_since_by_somebody(left_behind: UndoDescriptor,
                                     *, performed: bool) -> ChangeRefused:
    """The write's own changed-since refusal, as the read raises it: somebody
    has scaled it since, carrying what this claim's marks show landed, and
    whether this claim's own change was among it."""
    return ChangeRefused(a_change_made_since(SOMEBODY_SCALED_IT, left_behind,
                                             performed=performed))


def _it_answered(expected: object) -> Assertion[object]:
    def assertion(answer: object) -> bool:
        if answer != expected:
            raise AssertionError(f"Expected the answer [{expected!r}], got [{answer!r}].")

        return True

    return assertion


def _nothing_was_written_by(writes: PerformingWrites) -> Assertion[object]:
    """None of the tier's writes asked - every one a spy, so an asking
    that wrote anything at all, of any kind, is caught here."""
    def assertion(dont_care_answer: object) -> bool:
        every_write: dict[str, object] = {
            "make": writes.make,
            "restart_service": writes.restart_service,
            "discard_cache_entries": writes.discard_cache_entries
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


def _a_watch_reading_what_it_was_handed(verdict: _Settles) -> MagicMock:
    """The verification wait, stood in: it asks once whether the change has
    arrived, reads the service once and the rule that paged once where it was
    handed one - each through what it was handed - and settles on `verdict`."""
    def watch(fetch_metrics: Callable[[], list[MetricBucket]],
              has_arrived: HasArrived,
              /,
              *,
              read_the_rule: Callable[[], AlertRuleStanding] | None,
              **dont_care: object) -> Settled:
        has_arrived()
        fetch_metrics()

        if read_the_rule is not None:
            read_the_rule()

        return Settled(verdict, DONT_CARE_WHY_IT_SETTLED)

    reading: MagicMock = create_autospec(WatchTheService, instance=True, side_effect=watch)

    return reading


def _the_watch_was_handed(watch: MagicMock, **expected: object) -> Assertion[object]:
    """That the watch was asked once, and handed each of these under its name -
    what else it was handed is other cases' to say. `call_args` read directly,
    for the reason `_the_write_was_handed` gives."""
    def assertion(dont_care_answer: object) -> bool:
        if watch.call_count != 1:
            raise AssertionError(
                f"Expected the service watched once, got {watch.call_args_list}."
            )

        handed = {name: watch.call_args.kwargs.get(name) for name in expected}

        if handed != expected:
            raise AssertionError(f"Expected the watch handed {expected}, got {handed}.")

        return True

    return assertion


def _what_the_watch_says_is_published_for(
    watch: MagicMock,
    incident_id: str,
    published: list[IncidentEvent]
) -> Assertion[object]:
    """That the narrator the watch was handed tells of this incident, and through
    the publisher the Mitigator was built with - asked by having it say a line."""
    def assertion(dont_care_answer: object) -> bool:
        narrator: Narrator = watch.call_args.kwargs["narrator"]
        narrator.say(RecoveryChecked, incident_id=narrator.incident_id,
                     minute=to_iso(the_minute(ACTION_TIME)), recovered=True)
        told_of = [event.incident_id for event in published]

        if told_of != [incident_id]:
            raise AssertionError(
                f"Expected what the watch says published once, for the incident "
                f"[{incident_id}], got it published for {told_of}."
            )

        return True

    return assertion


def _a_rule_reader_answering(standing: AlertRuleStanding) -> RuleReader:
    """A read of whichever rule it is asked for, answering `standing`."""
    read = create_autospec(RuleReader)
    read.return_value = standing

    return cast(RuleReader, read)


def _a_watch_settling(verdict: _Settles, because: str = DONT_CARE_WHY_IT_SETTLED) -> MagicMock:
    """The verification wait, stood in: settled on `verdict`, saying `because`,
    and reading nothing it was handed - so a case about what taking an action
    makes of a verdict is not also a case about how one is reached."""
    watch: MagicMock = create_autospec(WatchTheService, instance=True)
    watch.return_value = Settled(verdict, because)

    return watch


def _a_watch_finding_it_taken_back(because: str) -> MagicMock:
    """The verification wait, stood in: ended by the change having been taken back."""
    watch: MagicMock = create_autospec(WatchTheService, instance=True)
    watch.return_value = Settled(Verdict.ESCALATED, because, taken_back=True)

    return watch


def _the_watch_was_never_asked(watch: MagicMock) -> Assertion[Outcome]:
    def assertion(_outcome: Outcome) -> bool:
        if watch.called:
            raise AssertionError(
                f"Expected the service never watched, and the watch was asked "
                f"{watch.call_args_list}."
            )

        return True

    return assertion


def _the_watch_waited_on(watch: MagicMock, arrival: object) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        waited_on = watch.call_args.args[1]

        if waited_on is not arrival:
            raise AssertionError(
                f"Expected the watch to wait on [{arrival}], and it was handed "
                f"[{waited_on}]."
            )

        return True

    return assertion


def _the_arrival_was_chosen_for(arrivals: MagicMock,
                                action: Action,
                                left_behind: UndoDescriptor) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if arrivals.call_args_list != [call(action, left_behind)]:
            raise AssertionError(
                f"Expected the arrival chosen once, for [{action}] and what it left "
                f"[{left_behind}], got {arrivals.call_args_list}."
            )

        return True

    return assertion


def _nothing_else_was_logged_as_wrong(caplog: pytest.LogCaptureFixture,
                                      message: str) -> Assertion[object]:
    """That of all this module's loggers said at a warning or above, `message` was
    the whole of it, and was said once."""
    def assertion(dont_care_answer: object) -> bool:
        said = [
            f"{record.name}: {record.getMessage()}" for record in caplog.records
            if record.name.startswith("mitigation.") and record.levelno >= logging.WARNING
        ]

        if said != [f"{THE_TRYING}: {message}"]:
            raise AssertionError(
                f"Expected [{message}] to be the one thing logged as wrong, got {said}."
            )

        return True

    return assertion
