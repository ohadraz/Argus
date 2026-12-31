"""What a rule's standing may say about how the rule reads its service.

Three of the durations are how long a recovery takes to show in the rule, and a
rule still firing is judged at their sum past the change. A negative one brings
that moment forward, to before the rule could have seen a recovery - and a
mitigation that worked would be refuted for it. The fourth, how long the rule's
condition holds before it fires, is part of the time from an onset to its alert,
and a negative one would make a late alert read as an early one. The fifth, how
long the rule may go on saying what it last measured of a service gone from what it
reads, moves the same moment as the first three.

And what unit the rule's series is in, which is what lets a level be said as a
level rather than as a bare number - and which is unknown unless something says
it, rather than guessed.

And that a service nothing was measured of is said with why, and one that was
measured without: the reason is what a person is told, and beside a measurement
it would say nobody took it.

And the two things read from those together: whether the rule has stopped firing, and
the moment past which it still firing is an answer.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from evidence_contract import AlertRuleStanding, ServiceUnderRule, Unit
from pydantic import ValidationError

DURATIONS = ["range_seconds", "interval_seconds", "keep_firing_for_seconds", "pending_seconds",
             "held_over_for_seconds"]

# When the rule was last evaluated, on a tick of its own.
AN_EVALUATION = datetime(2026, 10, 6, 10, 20, tzinfo=UTC)


@pytest.mark.unit
@pytest.mark.parametrize("duration", DURATIONS)
def test_a_negative_duration_is_refused(duration: str) -> None:
    Scenario() \
        .given(negative := {duration: -1}) \
        .when(
            attempting(lambda: AlertRuleStanding.model_validate(a_standing(**negative)))
        ) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
@pytest.mark.parametrize("duration", DURATIONS)
def test_a_duration_of_nothing_is_accepted(duration: str) -> None:
    # A rule that is a check rather than a query over a range looks back over
    # nothing, and one may keep firing for no time at all once its condition
    # clears.
    Scenario() \
        .given(nothing := {duration: 0}) \
        .when(lambda: AlertRuleStanding.model_validate(a_standing(**nothing))) \
        .then(_it_holds(duration, 0))


@pytest.mark.unit
def test_a_standing_that_says_no_time_it_is_held_over_for_is_held_over_for_none() -> None:
    # What a read tier that knows of no such time answers.
    Scenario() \
        .when(lambda: AlertRuleStanding.model_validate(a_standing())) \
        .then(_it_holds("held_over_for_seconds", 0))


@pytest.mark.unit
def test_a_standing_that_names_no_unit_leaves_the_unit_unknown() -> None:
    # Unknown rather than defaulted: a level said in a unit nobody named is a
    # level said wrongly the first time the series is not in that unit.
    Scenario() \
        .when(lambda: AlertRuleStanding.model_validate(a_standing())) \
        .then(_its_unit_is(None))


@pytest.mark.unit
def test_the_unit_a_standing_names_is_the_unit_it_holds() -> None:
    # Named as it crosses the wire from the read tier, by the unit's own value.
    Scenario() \
        .given(in_milliseconds := {"series_unit": Unit.MILLISECONDS.value}) \
        .when(lambda: AlertRuleStanding.model_validate(a_standing(**in_milliseconds))) \
        .then(_its_unit_is(Unit.MILLISECONDS))


@pytest.mark.unit
def test_a_unit_argus_does_not_name_is_refused() -> None:
    # A vendor's id is its adapter's to translate. One arriving untranslated is
    # a unit nothing here knows how to say a level in.
    some_vendors_unit_id = "percentunit"

    Scenario() \
        .given(untranslated := {"series_unit": some_vendors_unit_id}) \
        .when(
            attempting(lambda: AlertRuleStanding.model_validate(a_standing(**untranslated)))
        ) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
def test_a_service_nothing_was_measured_of_is_said_with_why() -> None:
    some_reason = "the rule has no instance for it"

    Scenario() \
        .given(unmeasured := {"service_is": ServiceUnderRule.NOT_MEASURED.value,
                              "unmeasured_because": some_reason}) \
        .when(lambda: AlertRuleStanding.model_validate(a_standing(**unmeasured))) \
        .then(_nothing_was_measured_because(some_reason))


@pytest.mark.unit
@pytest.mark.parametrize(("service_is", "because"), [
    pytest.param(ServiceUnderRule.NOT_MEASURED, "", id="not measured and no reason"),
    pytest.param(ServiceUnderRule.NORMAL, "some reason", id="normal and a reason"),
    pytest.param(ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, "some reason",
                 id="normal for want of data and a reason"),
    pytest.param(ServiceUnderRule.NOT_NORMAL, "some reason", id="not normal and a reason")
])
def test_a_reason_goes_with_a_service_nothing_was_measured_of_and_with_no_other(
    service_is: ServiceUnderRule, because: str
) -> None:
    Scenario() \
        .given(said := {"service_is": service_is.value, "unmeasured_because": because}) \
        .when(attempting(lambda: AlertRuleStanding.model_validate(a_standing(**said)))) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
@pytest.mark.parametrize(("service_is", "because", "has_stopped"), [
    (ServiceUnderRule.NORMAL, "", True),
    (ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, "", True),
    (ServiceUnderRule.NOT_NORMAL, "", False),
    (ServiceUnderRule.NOT_MEASURED, "the rule has no instance for it", False)
])
def test_a_rule_has_stopped_firing_only_where_it_calls_the_service_normal(
    service_is: ServiceUnderRule, because: str, *, has_stopped: bool
) -> None:
    Scenario() \
        .given(said := {"service_is": service_is.value, "unmeasured_because": because}) \
        .when(lambda: AlertRuleStanding.model_validate(a_standing(**said)).has_stopped_firing) \
        .then(the_answer_was(has_stopped))


@pytest.mark.unit
@pytest.mark.parametrize(("durations", "lag_minutes", "expected"), [
    # Its range of 5 minutes, the evaluation that sees it over, and the evaluations it
    # keeps firing through - then on to its next one.
    pytest.param({}, 0, timedelta(minutes=5 + 1 + 2 + 1), id="its-own-times"),
    pytest.param({}, 1, timedelta(minutes=5 + 1 + 1 + 2 + 1), id="a-source-a-minute-late"),
    pytest.param({"keep_firing_for_seconds": 90}, 0, timedelta(minutes=5 + 1 + 2 + 1),
                 id="kept-firing-in-whole-evaluations"),
    pytest.param({"held_over_for_seconds": 300}, 0, timedelta(minutes=5 + 5 + 2 + 1),
                 id="held-over-for-longer-than-an-evaluation"),
    # With no evaluations to count in, the sum as it stands.
    pytest.param({"interval_seconds": 0, "held_over_for_seconds": 60}, 0,
                 timedelta(minutes=5 + 1 + 2), id="a-rule-with-no-interval")
])
def test_a_rule_would_have_resolved_once_all_it_looks_back_over_has_passed(
    durations: dict[str, int], lag_minutes: int, expected: timedelta
) -> None:
    Scenario() \
        .given(standing := AlertRuleStanding.model_validate(a_standing(**durations))) \
        .when(lambda: standing.when_it_would_have_resolved(AN_EVALUATION, lag_minutes)) \
        .then(the_answer_was(AN_EVALUATION + expected))


@pytest.mark.unit
def test_a_rule_is_waited_for_until_the_evaluation_after_a_service_well_between_two() -> None:
    # A change that arrived just after an evaluation is first judged a whole interval on.
    just_after_it = AN_EVALUATION + timedelta(milliseconds=100)

    Scenario() \
        .given(standing := AlertRuleStanding.model_validate(a_standing())) \
        .when(lambda: standing.when_it_would_have_resolved(just_after_it, 0)) \
        .then(the_answer_was(AN_EVALUATION + timedelta(minutes=5 + 1 + 2 + 1)))


def a_standing(**overrides: Any) -> dict[str, Any]:
    return {
        "rule": "some-rule",
        "service_is": ServiceUnderRule.NORMAL.value,
        "evaluated_at": AN_EVALUATION,
        "range_seconds": 300,
        "interval_seconds": 60,
        "keep_firing_for_seconds": 120,
        "pending_seconds": 300,
        **overrides
    }


def _nothing_was_measured_because(expected: str) -> Assertion[AlertRuleStanding]:
    def assertion(standing: AlertRuleStanding) -> bool:
        said = (standing.service_is, standing.unmeasured_because)

        if said != (ServiceUnderRule.NOT_MEASURED, expected):
            raise AssertionError(
                f"Expected nothing to have been measured of the service because "
                f"[{expected}], got [{said[0]}] because [{said[1]}]."
            )

        return True

    return assertion


def _its_unit_is(expected: Unit | None) -> Assertion[AlertRuleStanding]:
    def assertion(standing: AlertRuleStanding) -> bool:
        if standing.series_unit != expected:
            raise AssertionError(
                f"Expected the series' unit to be [{expected}], got [{standing.series_unit}]."
            )

        return True

    return assertion


def _it_holds(duration: str, expected: int) -> Assertion[AlertRuleStanding]:
    def assertion(standing: AlertRuleStanding) -> bool:
        held = getattr(standing, duration)

        if held != expected:
            raise AssertionError(f"Expected [{duration}] to hold [{expected}], got [{held}].")

        return True

    return assertion
