"""What a deployment may set Mitigation's settings to.

Each bound is asked from both sides: a value beyond it is refused, and the value at its
edge - the bound itself where the bound admits it, the nearest value inside it where it
does not - is kept as it was given.
"""

from __future__ import annotations

import math

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_error_mentioned,
)
from mitigation.settings import MitigationSettings
from pydantic import ValidationError

# Each bound as `MitigationSettings` declares it, mirrored rather than read off
# the field: where the line is drawn is the claim.
THE_LOOKBACK_FLOOR = 0  # mitigation_change_lookback_minutes: gt
THE_VERIFICATION_TIMEOUT_FLOOR = 0.0  # mitigation_verification_timeout_seconds: gt
THE_ATTEMPTS_FLOOR = 0  # mitigation_attempts_per_subject: gt


@pytest.mark.unit
@pytest.mark.parametrize(("field", "beyond_its_bound"), [
    # A lookback of no minutes holds no change, so no change is ever undone.
    pytest.param("mitigation_change_lookback_minutes", THE_LOOKBACK_FLOOR,
                 id="a-lookback-of-no-minutes"),
    # A wait of nothing calls every action unverified the moment it is taken.
    pytest.param("mitigation_verification_timeout_seconds", THE_VERIFICATION_TIMEOUT_FLOOR,
                 id="a-wait-of-nothing"),
    # No attempt allowed on any subject is no mitigation at all.
    pytest.param("mitigation_attempts_per_subject", THE_ATTEMPTS_FLOOR,
                 id="no-attempts-per-subject")
])
def test_a_setting_beyond_its_bound_is_refused(field: str, beyond_its_bound: float) -> None:
    Scenario() \
        .given(
            beyond_its_bound
        ) \
        .when(
            attempting(
                lambda: as_handed(MitigationSettings).model_validate({field: beyond_its_bound})
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned(field)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("field", "at_its_edge"), [
    pytest.param("mitigation_change_lookback_minutes", THE_LOOKBACK_FLOOR + 1,
                 id="a-lookback-of-one-minute"),
    pytest.param("mitigation_verification_timeout_seconds",
                 math.nextafter(THE_VERIFICATION_TIMEOUT_FLOOR, math.inf),
                 id="the-shortest-wait"),
    pytest.param("mitigation_attempts_per_subject", THE_ATTEMPTS_FLOOR + 1,
                 id="one-attempt-per-subject")
])
def test_a_setting_at_the_edge_of_its_bound_is_kept(field: str, at_its_edge: float) -> None:
    # The boundary each refusal above is drawn at, from the side a deployment
    # may choose: the bound where it is admitted, the nearest value inside it
    # where it is not.
    Scenario() \
        .given(
            at_its_edge
        ) \
        .when(
            lambda: as_handed(MitigationSettings).model_validate({field: at_its_edge})
        ) \
        .then(
            _it_kept(field, at_its_edge)
        )


@pytest.mark.unit
def test_a_flag_is_in_force_at_once_unless_the_deployment_says_otherwise() -> None:
    Scenario() \
        .given() \
        .when(
            lambda: as_handed(MitigationSettings)()
        ) \
        .then(
            _it_kept("mitigation_flag_in_force_after_seconds", 0.0)
        )


@pytest.mark.unit
def test_a_flag_in_force_before_it_is_written_is_refused() -> None:
    just_before = math.nextafter(0.0, -math.inf)

    Scenario() \
        .given(
            just_before
        ) \
        .when(
            attempting(lambda: as_handed(MitigationSettings)(
                mitigation_flag_in_force_after_seconds=just_before
            ))
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("mitigation_flag_in_force_after_seconds")
            )
        )


@pytest.mark.unit
def test_a_flag_may_take_as_long_as_a_change_is_waited_for() -> None:
    as_long_as_a_change_is_waited_for = 200.0

    Scenario() \
        .given(
            as_long_as_a_change_is_waited_for
        ) \
        .when(
            lambda: as_handed(MitigationSettings)(
                mitigation_verification_timeout_seconds=as_long_as_a_change_is_waited_for,
                mitigation_flag_in_force_after_seconds=as_long_as_a_change_is_waited_for
            )
        ) \
        .then(
            _it_kept("mitigation_flag_in_force_after_seconds", as_long_as_a_change_is_waited_for)
        )


@pytest.mark.unit
def test_a_flag_that_takes_longer_than_a_change_is_waited_for_is_refused() -> None:
    # Every revert would be handed to a person as a change that never arrived.
    as_long_as_a_change_is_waited_for = 200.0
    longer = math.nextafter(as_long_as_a_change_is_waited_for, math.inf)

    Scenario() \
        .given(
            longer
        ) \
        .when(
            attempting(lambda: as_handed(MitigationSettings)(
                mitigation_verification_timeout_seconds=as_long_as_a_change_is_waited_for,
                mitigation_flag_in_force_after_seconds=longer
            ))
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("mitigation_flag_in_force_after_seconds"),
                the_error_mentioned("mitigation_verification_timeout_seconds")
            )
        )


def _it_kept(field: str, expected: float) -> Assertion[MitigationSettings]:
    """That a setting came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: MitigationSettings) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept
