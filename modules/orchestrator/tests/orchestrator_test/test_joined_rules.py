"""Asking the rules that joined an incident whether they still fire, before its run settles.

A rule goes on firing after a repair for as long as it looks back, so one that still fires
is given the time it would have taken to stop - where there was a repair for it to notice.
One that does not answer is asked again for a minute, and is then one that could not be
asked: never one that stopped, since an alert nobody answered for would be closed.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import Mock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from core import Sleep
from core.models import Alert, IncidentStatus
from core.stored import NewerShape, Unreadable
from evidence_contract import AlertRuleStanding, ServiceUnderRule
from incident_events import JoinedAlertOutcome
from incident_record import IncidentReads, IncidentStanding, JoinedAlert, RuleAnswer
from mitigation import LONGEST_WATCHED_BY_A_RULE, RuleReader
from orchestrator.joined_rules import JoinedRules, WhatWasAnswered

SOME_INCIDENT = "0193a5c2-7e11-7b6e-9f0a-3f2d1c4b5a69"
SOME_SERVICE = "kuki-service"
SOME_RULE = "latency-rule"
ANOTHER_RULE = "saturation-rule"
SOME_LAG_MINUTES = 2
SOME_REASON = "the rule has no instance for it"

# When the incident ended, the evaluation its rules are read at, and when they are asked.
IT_ENDED = datetime(2026, 10, 14, 16, 0, tzinfo=UTC)
NOW = IT_ENDED + timedelta(minutes=1)

ENDED_WITH_THE_SERVICE_WELL = [IncidentStatus.MITIGATED, IncidentStatus.RESOLVED]
ENDED_OTHERWISE = [status for status in IncidentStatus
                   if status.is_terminal() and status not in ENDED_WITH_THE_SERVICE_WELL]

# How often a rule that does not answer is asked, over a minute in all.
READS = 7
BETWEEN_READS = 10.0


@pytest.mark.unit
def test_where_no_alert_joined_nothing_is_asked_and_the_run_settles() -> None:
    read_rule = create_autospec(RuleReader, instance=True)

    Scenario() \
        .given(asking := _asking([], read_rule)) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(all_of(
            the_answer_was(WhatWasAnswered()),
            _it_was_never_called(read_rule)
        ))


@pytest.mark.unit
def test_each_rule_is_asked_about_the_service_its_alert_names() -> None:
    read_rule = create_autospec(RuleReader, instance=True, side_effect=_stopped)

    Scenario() \
        .given(asking := _asking([_joined(SOME_RULE), _joined(ANOTHER_RULE)], read_rule)) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(_it_was_called_with(read_rule, call(SOME_RULE, service=SOME_SERVICE),
                                  call(ANOTHER_RULE, service=SOME_SERVICE)))


@pytest.mark.unit
@pytest.mark.parametrize("service_is", [ServiceUnderRule.NORMAL,
                                        ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA])
def test_a_rule_that_calls_the_service_normal_has_stopped(service_is: ServiceUnderRule) -> None:
    joined = _joined(SOME_RULE)

    Scenario() \
        .given(asking := _asking([joined], _answering(_standing(service_is=service_is)))) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(the_answer_was(WhatWasAnswered(
            [RuleAnswer(joined, JoinedAlertOutcome.STOPPED)]
        )))


@pytest.mark.unit
@pytest.mark.parametrize("ending", ENDED_WITH_THE_SERVICE_WELL)
def test_a_rule_still_firing_after_a_repair_is_waited_for_until_it_would_have_stopped(
        ending: IncidentStatus) -> None:
    # As the Mitigator waits for one: its range, the evaluations that follow it, and the
    # minutes' lag - counted from the end of the incident, and not from the asking.
    joined = _joined(SOME_RULE)
    standing = _standing(service_is=ServiceUnderRule.NOT_NORMAL)
    until = standing.when_it_would_have_resolved(IT_ENDED, SOME_LAG_MINUTES)

    Scenario() \
        .given(asking := _asking([joined], _answering(standing), ended_as=ending)) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(the_answer_was(WhatWasAnswered(
            [RuleAnswer(joined, JoinedAlertOutcome.STILL_FIRING)], wait=until - NOW
        )))


@pytest.mark.unit
def test_a_rule_whose_time_is_over_still_fires_and_is_waited_for_no_longer() -> None:
    joined = _joined(SOME_RULE)
    standing = _standing(service_is=ServiceUnderRule.NOT_NORMAL)
    until = standing.when_it_would_have_resolved(IT_ENDED, SOME_LAG_MINUTES)

    Scenario() \
        .given(asking := _asking([joined], _answering(standing), now=until)) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(the_answer_was(WhatWasAnswered(
            [RuleAnswer(joined, JoinedAlertOutcome.STILL_FIRING)]
        )))


@pytest.mark.unit
def test_a_rule_that_looks_back_for_very_long_is_waited_for_as_long_as_any_ever_is() -> None:
    joined = _joined(SOME_RULE)
    looking_back_a_day = _standing(service_is=ServiceUnderRule.NOT_NORMAL, range_seconds=86_400)

    Scenario() \
        .given(asking := _asking([joined], _answering(looking_back_a_day))) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False).wait) \
        .then(the_answer_was(IT_ENDED + LONGEST_WATCHED_BY_A_RULE - NOW))


@pytest.mark.unit
def test_the_run_waits_for_whichever_rule_has_the_most_time_left() -> None:
    # It settles once, with every rule having had its time.
    a_quick_one = _standing(service_is=ServiceUnderRule.NOT_NORMAL)
    a_slow_one = _standing(service_is=ServiceUnderRule.NOT_NORMAL,
                           range_seconds=2 * a_quick_one.range_seconds)
    until = a_slow_one.when_it_would_have_resolved(IT_ENDED, SOME_LAG_MINUTES)

    Scenario() \
        .given(asking := _asking([_joined(SOME_RULE), _joined(ANOTHER_RULE)],
                                 _answering(a_slow_one, a_quick_one))) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False).wait) \
        .then(the_answer_was(until - NOW))


@pytest.mark.unit
@pytest.mark.parametrize("ending", [None, *ENDED_OTHERWISE])
def test_a_rule_still_firing_where_nothing_was_repaired_is_taken_at_its_word(
        ending: IncidentStatus | None) -> None:
    joined = _joined(SOME_RULE)

    Scenario() \
        .given(asking := _asking([joined],
                                 _answering(_standing(service_is=ServiceUnderRule.NOT_NORMAL)),
                                 ended_as=ending)) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(the_answer_was(WhatWasAnswered(
            [RuleAnswer(joined, JoinedAlertOutcome.STILL_FIRING)]
        )))


@pytest.mark.unit
def test_a_rule_that_measured_nothing_of_the_service_could_not_be_asked_and_says_why() -> None:
    joined = _joined(SOME_RULE)
    measuring_nothing = _standing(service_is=ServiceUnderRule.NOT_MEASURED,
                                  unmeasured_because=SOME_REASON)

    Scenario() \
        .given(asking := _asking([joined], _answering(measuring_nothing),
                                 ended_as=IncidentStatus.ESCALATED)) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(the_answer_was(WhatWasAnswered(
            [RuleAnswer(joined, JoinedAlertOutcome.COULD_NOT_BE_ASKED, because=SOME_REASON)]
        )))


@pytest.mark.unit
def test_a_rule_that_does_not_answer_at_first_is_asked_again() -> None:
    joined = _joined(SOME_RULE)
    slept: list[float] = []
    read_rule = create_autospec(
        RuleReader, instance=True,
        side_effect=[ConnectionError("restarting"), _standing(service_is=ServiceUnderRule.NORMAL)]
    )

    Scenario() \
        .given(asking := _asking([joined], read_rule, sleep=slept.append)) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(all_of(
            the_answer_was(WhatWasAnswered([RuleAnswer(joined, JoinedAlertOutcome.STOPPED)])),
            _the_waits_were(slept, [BETWEEN_READS])
        ))


@pytest.mark.unit
def test_a_rule_that_never_answers_is_given_a_minute_and_could_not_be_asked() -> None:
    joined = _joined(SOME_RULE)
    slept: list[float] = []
    read_rule = create_autospec(RuleReader, instance=True,
                                side_effect=ConnectionError("nobody there"))

    Scenario() \
        .given(asking := _asking([joined], read_rule, sleep=slept.append)) \
        .when(lambda: asking(SOME_INCIDENT, last_try=False)) \
        .then(all_of(
            the_answer_was(WhatWasAnswered(
                [RuleAnswer(joined, JoinedAlertOutcome.COULD_NOT_BE_ASKED,
                            because="nobody there")]
            )),
            _the_waits_were(slept, [BETWEEN_READS] * (READS - 1))
        ))


@pytest.mark.unit
def test_an_alert_only_a_newer_argus_reads_is_left_to_one_that_may_come() -> None:
    read_rule = create_autospec(RuleReader, instance=True, side_effect=_stopped)

    Scenario() \
        .given(asking := _asking([_joined(SOME_RULE), _unreadable(ANOTHER_RULE, newer=True)],
                                 read_rule)) \
        .when(attempting(lambda: asking(SOME_INCIDENT, last_try=False))) \
        .then(all_of(
            an_error_was_raised(NewerShape),
            _it_was_never_called(read_rule)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("newer", "last_try"), [(True, True), (False, False)],
                         ids=["no-newer-argus-came", "nobody-can-read-it"])
def test_an_alert_nobody_reads_is_asked_nothing_about_and_keeps_no_other_from_being(
        *, newer: bool, last_try: bool) -> None:
    joined = _joined(SOME_RULE)

    Scenario() \
        .given(asking := _asking([_unreadable(ANOTHER_RULE, newer=newer), joined],
                                 _answering(_standing(service_is=ServiceUnderRule.NORMAL)))) \
        .when(lambda: asking(SOME_INCIDENT, last_try=last_try)) \
        .then(the_answer_was(WhatWasAnswered(
            [RuleAnswer(joined, JoinedAlertOutcome.STOPPED)]
        )))


def _never_slept(seconds: float) -> None:
    raise AssertionError(f"Expected no wait, since every rule answered, got [{seconds}] seconds.")


def _asking(joined: list[JoinedAlert],
            read_rule: RuleReader,
            *,
            ended_as: IncidentStatus | None = IncidentStatus.MITIGATED,
            now: datetime = NOW,
            sleep: Sleep = _never_slept) -> JoinedRules:
    """What asks the rules, over an incident those joined which ended at `IT_ENDED` as said,
    or has not where none is."""
    reads = create_autospec(IncidentReads, instance=True)
    reads.joined_alerts_to_ask_after.return_value = joined
    reads.standing.return_value = IncidentStanding(
        id=SOME_INCIDENT,
        status=ended_as if ended_as is not None else IncidentStatus.INVESTIGATING,
        created_at=IT_ENDED - timedelta(hours=1),
        ended_at=IT_ENDED if ended_as is not None else None
    )

    return JoinedRules(reads=reads, read_rule=read_rule,
                       reporting_lag_minutes=SOME_LAG_MINUTES, now=lambda: now, sleep=sleep)


def _joined(rule: str) -> JoinedAlert:
    return JoinedAlert(id=f"dont-care-{rule}", rule=rule,
                       received_at=IT_ENDED - timedelta(minutes=30),
                       alert=Alert(service=SOME_SERVICE, alert_name="SomeAlert", rule=rule))


def _unreadable(rule: str, *, newer: bool) -> JoinedAlert:
    return JoinedAlert(id=f"dont-care-{rule}", rule=rule,
                       received_at=IT_ENDED - timedelta(minutes=30),
                       alert=Unreadable(why="shape 9 of [alert]", newer=newer))


def _standing(*, service_is: ServiceUnderRule, range_seconds: int = 300,
              unmeasured_because: str = "") -> AlertRuleStanding:
    return AlertRuleStanding(rule=SOME_RULE, service_is=service_is, evaluated_at=IT_ENDED,
                             range_seconds=range_seconds, interval_seconds=60,
                             keep_firing_for_seconds=0, pending_seconds=0,
                             unmeasured_because=unmeasured_because)


def _stopped(dont_care_rule: str, *, service: str) -> AlertRuleStanding:
    return _standing(service_is=ServiceUnderRule.NORMAL)


def _answering(*standings: AlertRuleStanding) -> Any:
    """A rule reader answering these in turn."""
    return create_autospec(RuleReader, instance=True, side_effect=list(standings))


def _the_waits_were(slept: list[float], expected: list[float]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if slept != expected:
            raise AssertionError(f"Expected the waits [{expected}] between reads, got [{slept}].")

        return True

    return assertion


def _it_was_never_called(role: Mock) -> Assertion[object]:
    return _it_was_called_with(role)


def _it_was_called_with(role: Mock, *expected: Any) -> Assertion[object]:
    def assertion(_: object) -> bool:
        called: Sequence[Any] = role.call_args_list

        if called != list(expected):
            raise AssertionError(f"Expected the calls [{list(expected)}] and no other, got "
                                 f"[{called}].")

        return True

    return assertion
