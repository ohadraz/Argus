"""A flag put to the state it was in: the write, what it waits for, and how it is put back.

Putting a change back is conditional, and for a flag the condition is a question
about the provider's record, not about the flag's current value: has anybody but
Argus changed this flag since Argus wrote it. A value comparison answers a
different question - what does the provider's evaluation cache currently serve -
and answers it wrongly for as long as that cache is stale, which is exactly the
window in which a human's deliberate change would be overwritten.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
    the_answer_was,
)
from mitigation import UndoAttempt, Undone
from mitigation.arriving import Arrival, an_action_in_force_at_once
from mitigation.kinds import RevertFeatureFlagKind
from mitigation.tier_ports import RolloutReader
from mitigation_contract import (
    FLAG_CHANGES,
    ChangeKind,
    ChangeRefused,
    FlagUndo,
    OnAFlag,
    WriteTierUnreachable,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
)

from mitigation_test.framework.builders import (
    ACTION_TIME,
    WhetherOthersChangedIt,
    a_call_answering,
    a_call_raising,
    a_flag_planner,
    a_plan_of,
    an_action_setting,
    an_undo_descriptor_for,
    nobody_can_say,
    somebody_changed_it,
    the_way_back,
    the_writes,
)
from mitigation_test.framework.kinds import (
    SOME_FLAG,
    SOME_SERVICE,
    THE_WRITE_LANDED_AT,
    a_flag_setter,
    a_planned_flag_change_for,
    an_undated_flag_change_for,
    it_leaves,
    it_reports,
    it_says,
    it_says_exactly,
    nothing_was_written,
    the_write_was_asked,
)

# Where a flag's kind logs from.
THE_FLAG_PROVIDER = "mitigation.kinds.flag_provider"


# ---- performing ----


@pytest.mark.unit
def test_a_flag_revert_sets_the_flag_to_the_state_it_names_from_its_plan() -> None:
    # The plan, and not the flag's name: the write compares the provider's
    # history since the plan's read before it writes anything, so a write handed
    # the name alone would have nothing to compare with.
    some_old_state = False

    Scenario() \
        .given(
            the_plan := a_plan_of(a_planned_flag_change_for(SOME_FLAG, was_enabled=some_old_state)),
            set_state := a_call_answering(
                FLAG_CHANGES, what_it_left := _as_written(the_plan.descriptor)
            )
        ) \
        .when(
            lambda: RevertFeatureFlagKind().perform(
                an_action_setting(SOME_FLAG, enabled=(not some_old_state)),
                the_plan,
                the_writes(make=set_state)
            )
        ) \
        .then(all_of(
            the_write_was_asked(set_state, FLAG_CHANGES, the_plan),
            it_says(f"set flag [{SOME_FLAG}] ON"),
            it_leaves(what_it_left)
        ))


# ---- waiting for a change to arrive ----


@pytest.mark.unit
def test_a_flag_is_in_force_at_once_where_its_service_holds_none() -> None:
    # What a deployment that says nothing gets. The claim is that nothing is waited for
    # at all, and not that a wait of no time ends at once.
    no_time = timedelta(0)

    Scenario() \
        .given(
            a_flags_kind := RevertFeatureFlagKind(no_time)
        ) \
        .when(
            lambda: a_flags_kind.arrival(
                an_action_setting(SOME_FLAG, enabled=True), None, _a_rollout_nobody_reads()
            )
        ) \
        .then(
            the_answer_was(an_action_in_force_at_once)
        )


@pytest.mark.unit
def test_a_flag_its_service_holds_arrives_once_it_has_been_held_for_that_long() -> None:
    # Until then the service serves the value Argus replaced, and a verdict read off
    # those minutes puts a right revert back.
    as_long_as_it_is_held = timedelta(minutes=2)
    a_moment = timedelta(milliseconds=1)
    each_reading_of_the_clock = iter([
        ACTION_TIME,
        ACTION_TIME,
        ACTION_TIME + as_long_as_it_is_held - a_moment,
        ACTION_TIME + as_long_as_it_is_held
    ])

    Scenario() \
        .given(
            has_arrived := RevertFeatureFlagKind(
                as_long_as_it_is_held, lambda: next(each_reading_of_the_clock)
            ).arrival(an_action_setting(SOME_FLAG, enabled=True), None, _a_rollout_nobody_reads())
        ) \
        .when(
            lambda: [has_arrived(), has_arrived(), has_arrived()]
        ) \
        .then(
            the_answer_was([Arrival.STILL_ARRIVING, Arrival.STILL_ARRIVING, Arrival.ARRIVED])
        )


# ---- putting a change back ----


@pytest.mark.unit
def test_a_flag_nobody_touched_is_put_back() -> None:
    set_state = a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(make=set_state))
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            _the_flag_was_set_to(set_state, SOME_FLAG, enabled=True)
        ))


@pytest.mark.unit
def test_a_flag_somebody_changed_is_left_as_found() -> None:
    # The case a value comparison gets wrong. The flag may well still read as
    # what Argus wrote - the provider's evaluation is a cache, and a change made
    # a moment ago has not reached it - but the record says somebody has been in
    # there, and their change is not Argus's to overwrite.
    set_state = a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                descriptor,
                the_way_back(make=set_state,
                             was_flag_changed_by_others_since=somebody_changed_it())
            )
        ) \
        .then(all_of(
            it_reports(Undone.LEFT_AS_FOUND),
            nothing_was_written(set_state),
            it_says_exactly("was left as found: it has been changed from outside since "
                            "Argus set it")
        ))


@pytest.mark.unit
def test_a_descriptor_that_does_not_say_when_argus_wrote_is_not_acted_on() -> None:
    # Rows written before the descriptor carried the moment. Guessing from the
    # current value is the failure this whole check exists to remove, so an
    # answer nobody can date is one of the three answers rather than a restore.
    set_state = a_flag_setter()

    Scenario() \
        .given(
            a_descriptor_from_before := an_undated_flag_change_for(SOME_FLAG)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                a_descriptor_from_before, the_way_back(make=set_state)
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            nothing_was_written(set_state)
        ))


@pytest.mark.unit
def test_a_record_that_cannot_be_read_is_not_written_over() -> None:
    # "Nobody can say" and "nobody changed it" are opposite facts, and the whole
    # value of this check is the difference between them.
    set_state = a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                descriptor,
                the_way_back(make=set_state,
                             was_flag_changed_by_others_since=nobody_can_say())
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            nothing_was_written(set_state)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("whose", [
    pytest.param(SOME_SERVICE, id="its-service-recorded"),
    # A row stored before a flag's change said whose the flag is.
    pytest.param(None, id="from-before-it-was")
])
def test_the_record_is_asked_about_the_service_s_flag_from_the_moment_argus_wrote(
    whose: str | None
) -> None:
    # Not from the moment of the undo, and not from a lookback window: a change
    # made before Argus wrote is not somebody overriding Argus, and asking from
    # anywhere but the write would count it as one. And of the service the row says,
    # which is where the provider finds the flag.
    the_moment_argus_wrote = ACTION_TIME
    asked = _a_record_asked_about(answering=False)

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(
                SOME_FLAG, was_enabled=True, written_at=the_moment_argus_wrote, service=whose)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                descriptor, the_way_back(was_flag_changed_by_others_since=asked.record)
            )
        ) \
        .then(
            _it_was_asked_from(asked, the_moment_argus_wrote, service=whose)
        )


@pytest.mark.unit
@pytest.mark.parametrize("whose", [
    pytest.param(SOME_SERVICE, id="its-service-recorded"),
    pytest.param(None, id="from-before-it-was")
])
def test_a_flag_is_put_back_for_the_service_the_record_says(whose: str | None) -> None:
    # The record is all a put-back has: planned for any other, the flag is one that is
    # not there, and what Argus changed is left changed.
    planner = a_flag_planner()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True, service=whose)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(plan=planner))
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            _the_plan_was_asked_for(planner, OnAFlag(flag=SOME_FLAG, service=whose, enabled=True))
        ))


@pytest.mark.unit
def test_a_flag_put_back_says_what_became_of_it_and_nothing_else() -> None:
    # What the line says after the flag's name. The name is the subject the
    # narration already leads with, and the state is the one fact left to say.
    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back())
        ) \
        .then(
            it_says_exactly("was put back ON")
        )


@pytest.mark.unit
def test_a_flag_change_that_does_not_say_when_argus_wrote_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            a_descriptor_from_before := an_undated_flag_change_for(SOME_FLAG)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(a_descriptor_from_before, the_way_back())
        ) \
        .then(
            one_record_was_logged(caplog, THE_FLAG_PROVIDER, logging.WARNING,
                                  "flag change carries no write time",
                                  values={"subject": SOME_FLAG})
        )


@pytest.mark.unit
def test_a_record_that_cannot_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            putting_back := the_way_back(was_flag_changed_by_others_since=nobody_can_say())
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                an_undo_descriptor_for(SOME_FLAG, was_enabled=True), putting_back
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_FLAG_PROVIDER, logging.WARNING,
                                  "outside change could not be established",
                                  values={"subject": SOME_FLAG})
        )


@pytest.mark.unit
def test_a_flag_left_as_found_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # Nothing was written, so the write server says nothing - and a flag Argus
    # changed and then deliberately left is the one thing a person should know
    # before they go looking for it.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            putting_back := the_way_back(
                was_flag_changed_by_others_since=somebody_changed_it()
            )
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                an_undo_descriptor_for(SOME_FLAG, was_enabled=True), putting_back
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_FLAG_PROVIDER, logging.INFO, "flag left as found",
                                  values={"subject": SOME_FLAG})
        )


class _ARecordAskedAbout:
    """The question the undo asked, kept so a test can assert on it."""

    def __init__(self, *, answering: bool) -> None:
        self.asked_about: tuple[str | None, str, datetime] | None = None
        self._answer = answering

    def record(self, service: str | None, flag: str, since: datetime) -> bool | None:
        self.asked_about = (service, flag, since)

        return self._answer


def _as_written(planned: FlagUndo) -> FlagUndo:
    """What the flag's write answers with: the change it was handed, dated by
    the moment it landed. The flag's alone - a deployment's write answers with
    the plan as it was handed over, undated."""
    return planned.model_copy(update={"written_at": THE_WRITE_LANDED_AT})


def _a_record_asked_about(*, answering: bool) -> _ARecordAskedAbout:
    return _ARecordAskedAbout(answering=answering)


def _the_flag_was_set_to(set_state: MagicMock,
                         flag: str,
                         *, enabled: bool) -> Assertion[UndoAttempt]:
    """Written once, through a flag's row, from a plan of `flag` to `enabled`."""
    def assertion(_attempt: UndoAttempt) -> bool:
        written = [(asked.args[0], FLAG_CHANGES.to_make(asked.args[1])["enabled"],
                    asked.args[1].descriptor.flag)
                   for asked in set_state.call_args_list]

        if written != [(FLAG_CHANGES, enabled, flag)]:
            raise AssertionError(
                f"Expected flag [{flag}] written once to [{enabled}], got "
                f"{set_state.call_args_list}."
            )

        return True

    return assertion


def _the_plan_was_asked_for(planner: MagicMock,
                            expected: OnAFlag) -> Assertion[UndoAttempt]:
    def assertion(_attempt: UndoAttempt) -> bool:
        if planner.call_args_list != [call(FLAG_CHANGES, expected)]:
            raise AssertionError(
                f"Expected the put-back planned once, for [{expected}], and the tier was "
                f"asked {planner.call_args_list}."
            )

        return True

    return assertion


def _it_was_asked_from(asked: _ARecordAskedAbout,
                       moment: datetime,
                       *, service: str | None) -> Assertion[UndoAttempt]:
    def assertion(_attempt: UndoAttempt) -> bool:
        if asked.asked_about != (service, SOME_FLAG, moment):
            raise AssertionError(
                f"Expected the record to be asked about [{service}]'s [{SOME_FLAG}] from "
                f"[{moment}], and it was asked {asked.asked_about}."
            )

        return True

    return assertion


def _a_rollout_nobody_reads() -> MagicMock:
    """A platform an arrival has no reason to ask, failing the case where it does."""
    rollouts: MagicMock = create_autospec(
        RolloutReader, instance=True,
        side_effect=AssertionError("Expected no rollout to be read, and one was.")
    )

    return rollouts


# What stopped the write tier planning a flag, in the failure's own words.
WHY_THE_PLAN_FAILED = "the write tier is down"


@pytest.mark.unit
def test_a_flag_the_plan_finds_already_back_is_put_back_with_nothing_written() -> None:
    # A put-back whose answer was lost, asked again. Nobody but Argus has changed
    # the flag since Argus set it, so a flag the plan found already in the state
    # asked for is Argus's own put-back having landed: put back, as asked, and
    # writing it a second time is a write nothing asked for. Refused as spent, it
    # would report a change that is back where Argus found it as one nobody can
    # account for.
    set_state = a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                plan=_a_flag_plan_refused_as_already_as_asked(), make=set_state))
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            nothing_was_written(set_state)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_planner", [
    pytest.param(lambda: _a_flag_plan_refused_as_already_as_asked(), id="switched-back"),
    pytest.param(a_flag_planner, id="switched-back-and-over-again"),
    pytest.param(lambda: _a_flag_plan_that_failed(), id="and-the-plan-failed")
])
def test_a_flag_somebody_changed_while_its_plan_was_being_read_is_left_as_found(
    a_planner: Callable[[], MagicMock]
) -> None:
    # The write refuses a change made since the plan was read, so one made
    # before it has to be seen by the question - which therefore comes after
    # the plan. Asked first, it would miss this one: a flag somebody switched
    # back would be reported as put back by Argus, one they then switched over
    # again would be written over, and one whose plan failed would be escalated
    # as a change of Argus's nobody can account for.
    set_state = a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
            the_flag := _AFlagChangedWhileItIsPlanned(a_planner())
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                plan=the_flag.plan,
                was_flag_changed_by_others_since=the_flag.changed_from_outside,
                make=set_state))
        ) \
        .then(all_of(
            it_reports(Undone.LEFT_AS_FOUND),
            nothing_was_written(set_state),
            it_says_exactly("was left as found: it has been changed from outside since "
                            "Argus set it")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_planner", [
    pytest.param(lambda: _a_flag_plan_that_failed(), id="never-answered"),
    pytest.param(lambda: _a_flag_plan_the_tier_refused(), id="refused-by-the-tier")
])
def test_a_flag_whose_plan_failed_is_not_put_back_and_says_why(
    a_planner: Callable[[], MagicMock]
) -> None:
    # The tier writes a flag only from a plan, so with none there is nothing to
    # write - and nobody else having changed the flag, the change left standing
    # is Argus's, in the words of what stopped the plan. The tier's own refusal
    # is no plan either: only one refused as spent says the flag is back.
    set_state = a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                plan=a_planner(), make=set_state))
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            nothing_was_written(set_state),
            it_says_exactly(f"could not be put back ON: {WHY_THE_PLAN_FAILED}")
        ))


@pytest.mark.unit
def test_a_flag_whose_history_could_not_be_read_is_not_put_back() -> None:
    # A read that failed is nobody can say, as the tier's own answer of nobody
    # can say is - never "nobody has been in here", which would overwrite
    # whatever somebody did since.
    set_state = a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                was_flag_changed_by_others_since=_a_flag_history_nobody_can_read(),
                make=set_state))
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            nothing_was_written(set_state)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("what_finds_it_away", [
    pytest.param(lambda: {"plan": a_call_raising(FLAG_CHANGES,
                                                 WriteTierUnreachable("no session"))},
                 id="its-plan"),
    pytest.param(lambda: {"was_flag_changed_by_others_since":
                          _a_flag_history_asked_of_a_server_that_is_away()},
                 id="its-history")
])
def test_a_flag_s_put_back_that_finds_the_write_server_away_is_left_to_a_later_try(
    what_finds_it_away: Callable[[], dict[str, Callable[..., Any]]]
) -> None:
    # The server can go between any two of the questions a flag's put-back asks, and
    # none of them is an answer about the flag.
    set_state = a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(attempting(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                make=set_state, **what_finds_it_away()))
        )) \
        .then(all_of(
            an_error_was_raised(WriteTierUnreachable),
            nothing_was_written(set_state)
        ))


@pytest.mark.unit
def test_a_flag_history_that_could_not_be_read_is_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Answered as nobody can say, which is right, and which loses the reason -
    # so the reason is logged here, where the exception still is.
    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                was_flag_changed_by_others_since=_a_flag_history_nobody_can_read()))
        ) \
        .then(
            one_record_was_logged(caplog, THE_FLAG_PROVIDER, logging.WARNING,
                                  "flag history could not be read",
                                  values={"flag": SOME_FLAG}, failure=ConnectionError)
        )


def _a_flag_plan_refused_as_already_as_asked() -> MagicMock:
    """The write tier refusing the plan as an action already spent - the flag
    already in the state asked for - in the words of the refusal the tier
    builds, as the tier's client raises it."""
    return a_call_raising(FLAG_CHANGES, ChangeRefused(
        an_exhausted_action(f"flag [{SOME_FLAG}] is already ON")
    ))


def _a_flag_plan_that_failed() -> MagicMock:
    """The write tier answering neither with a plan nor with a refusal."""
    return a_call_raising(FLAG_CHANGES, ConnectionError(WHY_THE_PLAN_FAILED))


def _a_flag_plan_the_tier_refused() -> MagicMock:
    """The write tier refusing to plan for a reason other than the flag already
    being as asked, with nothing of Argus's left by the asking."""
    return a_call_raising(FLAG_CHANGES, ChangeRefused(
        a_refusal_saying_what_it_left(WHY_THE_PLAN_FAILED, left_behind=None)
    ))


class _AFlagChangedWhileItIsPlanned:
    """A flag somebody changes while the write tier reads it to plan from: the
    provider's history holds nothing of theirs until the plan is asked for, and
    their change from then on."""

    def __init__(self, planner: MagicMock) -> None:
        self._planner = planner
        self._changed = False

    def plan(self, its: ChangeKind[Any, Any], asked: OnAFlag, /) -> object:
        self._changed = True

        return self._planner(its, asked)

    def changed_from_outside(self,
                             dont_care_service: str | None,
                             dont_care_flag: str,
                             dont_care_since: datetime, /) -> bool:
        return self._changed


def _a_flag_history_asked_of_a_server_that_is_away() -> WhetherOthersChangedIt:
    """Argus's own write server gone by the time the event log is asked for."""
    def changed_from_outside(dont_care_service: str | None,
                             dont_care_flag: str,
                             dont_care_since: datetime) -> bool | None:
        raise WriteTierUnreachable("no session")

    return changed_from_outside


def _a_flag_history_nobody_can_read() -> WhetherOthersChangedIt:
    """The provider's event log could not be read at all."""
    def changed_from_outside(dont_care_service: str | None,
                             dont_care_flag: str,
                             dont_care_since: datetime) -> bool | None:
        raise ConnectionError("the write tier is down")

    return changed_from_outside
