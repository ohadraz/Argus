"""The feature-flag provider's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Unleash
adapter against `unleash_double` served in-process
(`framework.unleash_in_process`), and the in-memory double
(`flag_provider_double`). A promise one of them keeps and the
other does not fails here, so the double cannot drift from the port, and the
port names nothing only Unleash's wire could answer.

The promises and nothing beyond them. Nothing of the port lands after its
answer - a write returns only once evaluation agrees with it - so every effect
is read straight after the call that made it. What evaluates is no question of
the port's, so a case about it asks what stands in for the provider. How each answer travels is
`test_unleash.py`'s.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    dont_care_sleep,
    the_answer_was,
    the_error_mentioned,
)
from evidence_contract import FlagChange, RecordedFlagChange, the_switches_among
from flag_provider import (
    FlagProviderUnavailable,
    FlagProviderWrites,
    FlagWriteFailed,
)
from flag_provider.unleash import Unleash
from flag_provider_double import InMemoryFlagProvider, ProviderState, RecordedToggle
from mitigation_contract import FlagState, FlagUndo

from flag_provider_test.framework import (
    held_by_unleash,
    unleash_holding,
    unleash_settings,
)

SOME_ENVIRONMENT = "production"

SOME_SERVICE = "monthly-spend"
SOME_OTHER_SERVICE = "kuki-search"
A_SERVICE_WITH_NO_FLAGS = "buki-billing"

SOME_FLAG = "monthly-spend-feature"
SOME_OTHER_FLAG = "recommendations-v2"
NO_SUCH_FLAG = "buki-flag"

# How the other service's flag is found, where two services have one each.
THE_OTHER_FLAG_IS_ON = True

# The name Argus is configured to recognise as its own, and the one the
# provider records Argus's writes under - the same name, spelled in another
# case, which is the drift telling them apart exists to survive.
THE_NAME_ARGUS_WRITES_UNDER = "Argus"
AS_THE_PROVIDER_RECORDS_IT = "argus"
SOMEBODY_ELSE = "buki"

# The provider's clock, read to the millisecond as its log records a change -
# so that a moment said to the second is seen to be cut there - and that
# moment, cut.
SOME_MOMENT = datetime(2026, 11, 25, 9, 30, 15, 417000, tzinfo=UTC)
THE_MOMENT_TO_THE_SECOND = SOME_MOMENT.replace(microsecond=0)

# The moment the history is asked from, between two seconds, and moments
# around it - every one before the provider's clock.
SINCE = datetime(2026, 11, 25, 9, 0, 12, 250000, tzinfo=UTC)
JUST_BEFORE_SINCE = SINCE - timedelta(milliseconds=1)
INSIDE_THE_WINDOW = SINCE + timedelta(minutes=4, seconds=38, milliseconds=33)
LATER_IN_THE_WINDOW = SINCE + timedelta(minutes=9, seconds=12, milliseconds=581)


def _a_toggle(flag: str,
              *,
              enabled: bool,
              at: datetime,
              actor: str = SOMEBODY_ELSE) -> RecordedToggle:
    """One change the provider recorded - here rather than among the helpers
    below, since the cases' parameters are built from it."""
    return RecordedToggle(flag=flag, enabled=enabled, occurred_at=at, actor=actor)


class _StandsUp(Protocol):
    def __call__(self,
                 state: ProviderState,
                 *,
                 argus_actor: str | None = ...,
                 clock: Callable[[], datetime] = ...,
                 unreachable: bool = ...) -> FlagProviderWrites:
        ...


@dataclass(frozen=True)
class _Watched:
    """A provider, and what its stand-in says evaluates."""

    provider: FlagProviderWrites
    evaluating: Callable[[], list[str]]


class _StandsUpWatched(Protocol):
    def __call__(self, state: ProviderState) -> _Watched:
        ...


def _in_memory(state: ProviderState,
               *,
               argus_actor: str | None = THE_NAME_ARGUS_WRITES_UNDER,
               clock: Callable[[], datetime] = lambda: SOME_MOMENT,
               unreachable: bool = False) -> InMemoryFlagProvider:
    return InMemoryFlagProvider(state, argus_actor=argus_actor, clock=clock,
                                unreachable=unreachable)


def _unleash(state: ProviderState,
             *,
             argus_actor: str | None = THE_NAME_ARGUS_WRITES_UNDER,
             clock: Callable[[], datetime] = lambda: SOME_MOMENT,
             unreachable: bool = False) -> Unleash:
    return Unleash(unleash_settings(state, argus_actor),
                   transport=unleash_holding(held_by_unleash(state, clock=clock),
                                             unreachable=unreachable),
                   sleep=dont_care_sleep)


def _in_memory_watched(state: ProviderState) -> _Watched:
    provider = _in_memory(state)

    return _Watched(provider, provider.evaluating)


def _unleash_watched(state: ProviderState) -> _Watched:
    held = held_by_unleash(state, clock=lambda: SOME_MOMENT)

    return _Watched(Unleash(unleash_settings(state, THE_NAME_ARGUS_WRITES_UNDER),
                            transport=unleash_holding(held),
                            sleep=dont_care_sleep),
                    held.evaluating)


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_unleash, id="unleash")
])

EVERY_ADAPTER_WATCHED = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory_watched, id="in-memory"),
    pytest.param(_unleash_watched, id="unleash")
])

# Both directions a flag is set in, each from the state it is not in.
EVERY_DIRECTION = pytest.mark.parametrize("enabled", [
    pytest.param(True, id="on"),
    pytest.param(False, id="off")
])


@pytest.mark.integration
@EVERY_ADAPTER
@EVERY_DIRECTION
def test_a_flags_state_is_what_the_provider_holds_dated_by_its_own_clock_to_the_second(
    stand_up: _StandsUp, *, enabled: bool
) -> None:
    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, enabled)))) \
        .when(lambda: provider.state_of(SOME_SERVICE, SOME_FLAG)) \
        .then(the_answer_was(FlagState(enabled=enabled, read_at=THE_MOMENT_TO_THE_SECOND)))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("flag", "unreachable"), [
    pytest.param(NO_SUCH_FLAG, False, id="a flag not held"),
    pytest.param(SOME_FLAG, True, id="a provider nothing reaches")
])
def test_a_flags_state_the_provider_cannot_give_is_unavailable(
    stand_up: _StandsUp, flag: str, *, unreachable: bool
) -> None:
    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, True)),
                                    unreachable=unreachable)) \
        .when(attempting(lambda: provider.state_of(SOME_SERVICE, flag))) \
        .then(an_error_was_raised(FlagProviderUnavailable))


@pytest.mark.integration
@EVERY_ADAPTER_WATCHED
@EVERY_DIRECTION
def test_a_set_answers_with_what_restores_the_flag_once_it_is_held_and_evaluates_as_set(
    stand_up: _StandsUpWatched, *, enabled: bool
) -> None:
    def set_then_read() -> tuple[FlagUndo, bool, bool]:
        undo = watched.provider.set(SOME_SERVICE, SOME_FLAG, enabled=enabled)

        return (undo,
                SOME_FLAG in watched.evaluating(),
                watched.provider.state_of(SOME_SERVICE, SOME_FLAG).enabled)

    Scenario() \
        .given(watched := stand_up(_a_provider_holding((SOME_FLAG, not enabled)))) \
        .when(set_then_read) \
        .then(the_answer_was((
            FlagUndo(flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=not enabled,
                     environment=SOME_ENVIRONMENT, written_at=THE_MOMENT_TO_THE_SECOND),
            enabled,
            enabled
        )))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("flag", "unreachable"), [
    pytest.param(NO_SUCH_FLAG, False, id="a flag not held"),
    pytest.param(SOME_FLAG, True, id="a provider nothing reaches")
])
def test_a_set_the_provider_never_took_is_known_not_applied_and_left_nothing(
    stand_up: _StandsUp, flag: str, *, unreachable: bool
) -> None:
    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, True)),
                                    unreachable=unreachable)) \
        .when(attempting(lambda: provider.set(SOME_SERVICE, flag, enabled=False))) \
        .then(_it_failed_the_write(known_not_applied=True, left_behind=None))


@pytest.mark.integration
@EVERY_ADAPTER_WATCHED
def test_a_set_taken_and_never_evaluated_carries_what_puts_it_back(
    stand_up: _StandsUpWatched
) -> None:
    # The provider holds the new state, and evaluation still says the old one.
    def set_then_read() -> tuple[Exception | None, bool, list[str]]:
        failure = attempting(lambda: watched.provider.set(SOME_SERVICE, SOME_FLAG, enabled=False))()

        return (failure,
                watched.provider.state_of(SOME_SERVICE, SOME_FLAG).enabled,
                watched.evaluating())

    Scenario() \
        .given(watched := stand_up(_a_provider_holding((SOME_FLAG, True),
                                                       evaluation_follows=False))) \
        .when(set_then_read) \
        .then(all_of(
            lambda read: _it_failed_the_write(known_not_applied=False, left_behind=FlagUndo(
                flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True,
                environment=SOME_ENVIRONMENT, written_at=THE_MOMENT_TO_THE_SECOND
            ))(read[0]),
            lambda read: the_answer_was((False, [SOME_FLAG]))(read[1:])
        ))


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_changes_since_a_moment_are_those_at_or_after_it_oldest_first(
    stand_up: _StandsUp
) -> None:
    # One a millisecond before the moment asked from, left out; one at it to the
    # millisecond, kept. Recorded oldest first, read oldest first.
    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, True), history=(
            _a_toggle(SOME_FLAG, enabled=True, at=JUST_BEFORE_SINCE),
            _a_toggle(SOME_FLAG, enabled=False, at=SINCE),
            _a_toggle(SOME_FLAG, enabled=True, at=INSIDE_THE_WINDOW)
        )))) \
        .when(lambda: provider.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([
            _as_said(_a_toggle(SOME_FLAG, enabled=False, at=SINCE), made_by_argus=False),
            _as_said(_a_toggle(SOME_FLAG, enabled=True, at=INSIDE_THE_WINDOW), made_by_argus=False)
        ]))


@pytest.mark.integration
@EVERY_ADAPTER
def test_two_changes_at_one_moment_keep_the_order_they_were_recorded_in(
    stand_up: _StandsUp
) -> None:
    # Switched on and straight back off, which is the order that says the flag
    # ended off.
    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, False), history=(
            _a_toggle(SOME_FLAG, enabled=True, at=INSIDE_THE_WINDOW),
            _a_toggle(SOME_FLAG, enabled=False, at=INSIDE_THE_WINDOW)
        )))) \
        .when(lambda: [(change.flag, change.enabled)
                       for change in the_switches_among(
                           provider.changes_since(SOME_SERVICE, SINCE))]) \
        .then(the_answer_was([(SOME_FLAG, True), (SOME_FLAG, False)]))


@pytest.mark.integration
@EVERY_ADAPTER
def test_argus_s_own_set_is_among_the_changes_after_it_as_argus_s(stand_up: _StandsUp) -> None:
    # Recorded under the name the provider knows Argus's credential by, spelled
    # as the provider spells it - which is still told as Argus's.
    def set_then_read() -> list[RecordedFlagChange]:
        provider.set(SOME_SERVICE, SOME_FLAG, enabled=False)

        return provider.changes_since(SOME_SERVICE, SINCE)

    Scenario() \
        .given(provider := stand_up(_a_provider_holding(
            (SOME_FLAG, True),
            history=(_a_toggle(SOME_FLAG, enabled=True, at=INSIDE_THE_WINDOW),),
            signed_in_as=AS_THE_PROVIDER_RECORDS_IT
        ))) \
        .when(set_then_read) \
        .then(the_answer_was([
            _as_said(_a_toggle(SOME_FLAG, enabled=True, at=INSIDE_THE_WINDOW), made_by_argus=False),
            FlagChange(flag=SOME_FLAG, enabled=False, occurred_at=SOME_MOMENT,
                       actor=AS_THE_PROVIDER_RECORDS_IT, made_by_argus=True)
        ]))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_set_to_the_state_the_flag_holds_records_no_change(stand_up: _StandsUp) -> None:
    def set_then_read() -> list[RecordedFlagChange]:
        provider.set(SOME_SERVICE, SOME_FLAG, enabled=True)

        return provider.changes_since(SOME_SERVICE, SINCE)

    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, True)))) \
        .when(set_then_read) \
        .then(the_answer_was([]))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("configured", "recorded", "made_by_argus"), [
    pytest.param(THE_NAME_ARGUS_WRITES_UNDER, THE_NAME_ARGUS_WRITES_UNDER, True,
                 id="argus-s-own"),
    pytest.param(THE_NAME_ARGUS_WRITES_UNDER, AS_THE_PROVIDER_RECORDS_IT, True,
                 id="in-another-case"),
    pytest.param(THE_NAME_ARGUS_WRITES_UNDER, SOMEBODY_ELSE, False, id="somebody-else-s"),
    pytest.param(None, THE_NAME_ARGUS_WRITES_UNDER, None, id="no-name-configured")
])
def test_whose_a_change_is_is_told_by_the_name_the_provider_recorded_it_under(
    stand_up: _StandsUp, configured: str | None, recorded: str, *, made_by_argus: bool | None
) -> None:
    Scenario() \
        .given(provider := stand_up(_a_provider_holding(
            (SOME_FLAG, True), history=(_a_toggle(SOME_FLAG, enabled=True, at=INSIDE_THE_WINDOW,
                                                  actor=recorded),)
        ), argus_actor=configured)) \
        .when(lambda: provider.changes_since(SOME_SERVICE, SINCE)[0].made_by_argus) \
        .then(the_answer_was(made_by_argus))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("history", "others_changed"), [
    pytest.param((_a_toggle(SOME_FLAG, enabled=False, at=INSIDE_THE_WINDOW,
                            actor=THE_NAME_ARGUS_WRITES_UNDER),
                  _a_toggle(SOME_FLAG, enabled=True, at=LATER_IN_THE_WINDOW,
                            actor=THE_NAME_ARGUS_WRITES_UNDER)),
                 False, id="only argus changed it"),
    pytest.param((_a_toggle(SOME_FLAG, enabled=False, at=INSIDE_THE_WINDOW,
                            actor=THE_NAME_ARGUS_WRITES_UNDER),
                  _a_toggle(SOME_FLAG, enabled=True, at=LATER_IN_THE_WINDOW, actor=SOMEBODY_ELSE)),
                 True, id="somebody else changed it later"),
    pytest.param((_a_toggle(SOME_OTHER_FLAG, enabled=True, at=INSIDE_THE_WINDOW,
                            actor=SOMEBODY_ELSE),),
                 False, id="somebody else changed another flag")
])
def test_whether_anybody_else_changed_a_flag_is_read_off_whose_each_change_was(
    stand_up: _StandsUp, history: tuple[RecordedToggle, ...], *, others_changed: bool
) -> None:
    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, True),
                                                        (SOME_OTHER_FLAG, False),
                                                        history=history))) \
        .when(lambda: provider.others_changed_since(SOME_SERVICE, SOME_FLAG, SINCE)) \
        .then(_it_answered(expected=others_changed))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("argus_actor", "unreachable"), [
    pytest.param(None, False, id="no name configured"),
    pytest.param(THE_NAME_ARGUS_WRITES_UNDER, True, id="a provider nothing reaches")
])
def test_whether_anybody_else_changed_a_flag_is_not_answered_where_nobody_can_say(
    stand_up: _StandsUp, argus_actor: str | None, *, unreachable: bool
) -> None:
    # Somebody else's change in the window, so an adapter that answered at all
    # would answer `True`.
    Scenario() \
        .given(provider := stand_up(_a_provider_holding(
            (SOME_FLAG, True),
            history=(_a_toggle(SOME_FLAG, enabled=True, at=INSIDE_THE_WINDOW, actor=SOMEBODY_ELSE),)
        ), argus_actor=argus_actor, unreachable=unreachable)) \
        .when(lambda: provider.others_changed_since(SOME_SERVICE, SOME_FLAG, SINCE)) \
        .then(_it_answered(expected=None))


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_changes_from_a_provider_nothing_reaches_are_unavailable_rather_than_none(
    stand_up: _StandsUp
) -> None:
    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, True)), unreachable=True)) \
        .when(attempting(lambda: provider.changes_since(SOME_SERVICE, SINCE))) \
        .then(an_error_was_raised(FlagProviderUnavailable))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_person_s_change_followed_by_a_hundred_others_still_counts(
    stand_up: _StandsUp
) -> None:
    # Somebody's change, and then as many of Argus's as the newest a capped log
    # answers with - so a read of the newest alone would see Argus's changes and
    # nothing else, and answer that nobody else changed the flag.
    as_many_as_a_capped_log_answers = 100
    somebodys = _a_toggle(SOME_FLAG, enabled=False, at=INSIDE_THE_WINDOW, actor=SOMEBODY_ELSE)
    argus_s = tuple(
        _a_toggle(SOME_FLAG, enabled=count % 2 == 1,
                  at=INSIDE_THE_WINDOW + timedelta(seconds=count),
                  actor=THE_NAME_ARGUS_WRITES_UNDER)
        for count in range(1, as_many_as_a_capped_log_answers + 1)
    )

    Scenario() \
        .given(provider := stand_up(_a_provider_holding((SOME_FLAG, False),
                                                        history=(somebodys, *argus_s)))) \
        .when(lambda: (provider.others_changed_since(SOME_SERVICE, SOME_FLAG, SINCE),
                       provider.changes_since(SOME_SERVICE, SINCE)[0])) \
        .then(the_answer_was((True, _as_said(somebodys, made_by_argus=False))))


@pytest.mark.integration
@EVERY_ADAPTER
def test_another_service_s_change_is_not_in_a_service_s_history(stand_up: _StandsUp) -> None:
    # Both in the window, and the other's the later: read as this service's, it is
    # the change an incident here would be answered by undoing.
    this_service_s = _a_toggle(SOME_FLAG, enabled=False, at=INSIDE_THE_WINDOW)
    another_s = _a_toggle(SOME_OTHER_FLAG, enabled=True, at=LATER_IN_THE_WINDOW)

    Scenario() \
        .given(provider := stand_up(_two_services_flags(history=(this_service_s, another_s)))) \
        .when(lambda: (provider.changes_since(SOME_SERVICE, SINCE),
                       provider.changes_since(SOME_OTHER_SERVICE, SINCE))) \
        .then(the_answer_was(([_as_said(this_service_s, made_by_argus=False)],
                              [_as_said(another_s, made_by_argus=False)])))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_flag_is_found_by_its_own_service_and_by_no_other(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(provider := stand_up(_two_services_flags())) \
        .when(lambda: (provider.state_of(SOME_OTHER_SERVICE, SOME_OTHER_FLAG).enabled,
                       attempting(lambda: provider.state_of(SOME_SERVICE, SOME_OTHER_FLAG))())) \
        .then(all_of(
            lambda read: the_answer_was(THE_OTHER_FLAG_IS_ON)(read[0]),
            lambda read: an_error_was_raised(FlagProviderUnavailable)(read[1])
        ))


@pytest.mark.integration
@EVERY_ADAPTER_WATCHED
def test_a_flag_is_set_for_its_own_service_and_the_undo_says_whose_it_is(
    stand_up: _StandsUpWatched
) -> None:
    # The undo is all a put-back has, hours later, to find the flag by.
    def set_then_read() -> tuple[str | None, bool]:
        undo = watched.provider.set(SOME_OTHER_SERVICE, SOME_OTHER_FLAG,
                                    enabled=not THE_OTHER_FLAG_IS_ON)

        return undo.service, SOME_OTHER_FLAG in watched.evaluating()

    Scenario() \
        .given(watched := stand_up(_two_services_flags())) \
        .when(set_then_read) \
        .then(the_answer_was((SOME_OTHER_SERVICE, not THE_OTHER_FLAG_IS_ON)))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_flag_set_for_a_service_it_is_not_s_is_known_not_applied(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(provider := stand_up(_two_services_flags())) \
        .when(attempting(lambda: provider.set(SOME_SERVICE, SOME_OTHER_FLAG,
                                              enabled=not THE_OTHER_FLAG_IS_ON))) \
        .then(_it_failed_the_write(known_not_applied=True, left_behind=None))


@pytest.mark.integration
@EVERY_ADAPTER
def test_whether_anybody_else_changed_a_flag_is_asked_of_its_own_service(
    stand_up: _StandsUp
) -> None:
    Scenario() \
        .given(provider := stand_up(_two_services_flags(
            history=(_a_toggle(SOME_OTHER_FLAG, enabled=True, at=INSIDE_THE_WINDOW,
                               actor=SOMEBODY_ELSE),)
        ))) \
        .when(lambda: provider.others_changed_since(SOME_OTHER_SERVICE, SOME_OTHER_FLAG, SINCE)) \
        .then(_it_answered(expected=True))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_change_recorded_with_no_service_is_found_where_every_flag_was(
    stand_up: _StandsUp
) -> None:
    # A change made before a flag's service was recorded, put back after each service
    # was given flags of its own: its flag is still where it was made.
    no_service_recorded = None
    a_flag_of_no_service = "kuki-from-before"
    its_change = _a_toggle(a_flag_of_no_service, enabled=True, at=INSIDE_THE_WINDOW,
                           actor=THE_NAME_ARGUS_WRITES_UNDER)

    def put_back() -> tuple[bool, list[RecordedFlagChange], bool | None, FlagUndo]:
        return (provider.state_of(no_service_recorded, a_flag_of_no_service).enabled,
                provider.changes_since(no_service_recorded, SINCE),
                provider.others_changed_since(no_service_recorded, a_flag_of_no_service, SINCE),
                provider.set(no_service_recorded, a_flag_of_no_service, enabled=False))

    Scenario() \
        .given(provider := stand_up(_two_services_flags((a_flag_of_no_service, True),
                                                        history=(its_change,)))) \
        .when(put_back) \
        .then(the_answer_was((
            True,
            [_as_said(its_change, made_by_argus=True)],
            False,
            FlagUndo(flag=a_flag_of_no_service, service=no_service_recorded, was_enabled=True,
                     environment=SOME_ENVIRONMENT, written_at=THE_MOMENT_TO_THE_SECOND)
        )))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("ask", [
    pytest.param(lambda provider: provider.changes_since(A_SERVICE_WITH_NO_FLAGS, SINCE),
                 id="its-history"),
    pytest.param(lambda provider: provider.state_of(A_SERVICE_WITH_NO_FLAGS, SOME_FLAG),
                 id="a-flag-s-state")
])
def test_a_service_left_out_is_unavailable_rather_than_unchanged(
    stand_up: _StandsUp, ask: Callable[[FlagProviderWrites], object]
) -> None:
    # "Nothing changed" would send the incident on to a person with a cause ruled out
    # that nobody looked at.
    Scenario() \
        .given(provider := stand_up(_two_services_flags())) \
        .when(attempting(lambda: ask(provider))) \
        .then(all_of(
            an_error_was_raised(FlagProviderUnavailable),
            the_error_mentioned(A_SERVICE_WITH_NO_FLAGS)
        ))


@pytest.mark.integration
@EVERY_ADAPTER
def test_whether_anybody_else_changed_a_flag_of_a_service_left_out_is_not_answered(
    stand_up: _StandsUp
) -> None:
    Scenario() \
        .given(provider := stand_up(_two_services_flags())) \
        .when(lambda: provider.others_changed_since(A_SERVICE_WITH_NO_FLAGS, SOME_FLAG, SINCE)) \
        .then(_it_answered(expected=None))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_flag_set_for_a_service_left_out_is_known_not_applied(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(provider := stand_up(_two_services_flags())) \
        .when(attempting(lambda: provider.set(A_SERVICE_WITH_NO_FLAGS, SOME_FLAG,
                                              enabled=False))) \
        .then(all_of(
            _it_failed_the_write(known_not_applied=True, left_behind=None),
            the_error_mentioned(A_SERVICE_WITH_NO_FLAGS)
        ))


def _two_services_flags(*of_no_service: tuple[str, bool],
                        history: tuple[RecordedToggle, ...] = ()) -> ProviderState:
    """A provider told whose each flag is: one of each service's, and any that is
    neither's."""
    return ProviderState(environment=SOME_ENVIRONMENT,
                         flags=((SOME_FLAG, True), (SOME_OTHER_FLAG, THE_OTHER_FLAG_IS_ON),
                                *of_no_service),
                         history=history,
                         signed_in_as=THE_NAME_ARGUS_WRITES_UNDER,
                         whose=((SOME_FLAG, SOME_SERVICE),
                                (SOME_OTHER_FLAG, SOME_OTHER_SERVICE)))


def _a_provider_holding(*flags: tuple[str, bool],
                        history: tuple[RecordedToggle, ...] = (),
                        signed_in_as: str = THE_NAME_ARGUS_WRITES_UNDER,
                        evaluation_follows: bool = True) -> ProviderState:
    return ProviderState(environment=SOME_ENVIRONMENT, flags=flags, history=history,
                         signed_in_as=signed_in_as, evaluation_follows=evaluation_follows)


def _as_said(toggle: RecordedToggle, *, made_by_argus: bool | None) -> FlagChange:
    """`toggle` as the port says a change, told as `made_by_argus` says."""
    return FlagChange(flag=toggle.flag, enabled=toggle.enabled,
                      occurred_at=toggle.occurred_at, actor=toggle.actor,
                      made_by_argus=made_by_argus)


def _it_answered(*, expected: bool | None) -> Assertion[bool | None]:
    """`is` rather than `==`: `None` and `False` are the whole distinction here."""
    def assertion(answer: object) -> bool:
        if answer is not expected:
            raise AssertionError(f"Expected the answer [{expected}], got [{answer}].")

        return True

    return assertion


def _it_failed_the_write(*, known_not_applied: bool,
                         left_behind: FlagUndo | None) -> Assertion[Exception | None]:
    """The write's failure, and both things it says of the flag, every wrong
    one reported together."""
    def assertion(error: Exception | None) -> bool:
        if not isinstance(error, FlagWriteFailed):
            raise AssertionError(
                f"Expected the write to fail as FlagWriteFailed, got [{error!r}]."
            )

        said = (error.known_not_applied, error.left_behind)

        if said != (known_not_applied, left_behind):
            raise AssertionError(
                f"Expected the failure to say known not applied [{known_not_applied}] and "
                f"left behind [{left_behind}], got [{said[0]}] and [{said[1]}]: [{error}]."
            )

        return True

    return assertion
