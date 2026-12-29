"""What the HR source's settings refuse to start on.

A timeout that gives the request no time at all, and a credential with nowhere to
present it. Accepted, every postmortem would report the bands unavailable, and say
so as though the HR system had been down.
"""

from __future__ import annotations

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from pay_band_source.bamboohr_settings import BambooHrSettings
from pydantic import ValidationError

# The field each refusal is about, and the address as a deployment's `.env` names it.
THE_TIMEOUT = "hr_timeout_seconds"
THE_ADDRESS = "HR_BASE_URL"


@pytest.mark.unit
@pytest.mark.parametrize("timeout_seconds", [pytest.param(0.0, id="none-at-all"),
                                             pytest.param(-1.0, id="less-than-none")])
def test_a_timeout_giving_the_request_no_time_is_refused(timeout_seconds: float) -> None:
    Scenario() \
        .given(timeout_seconds) \
        .when(attempting(lambda: as_handed(BambooHrSettings)(hr_timeout_seconds=timeout_seconds))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(THE_TIMEOUT)
        ))


@pytest.mark.unit
def test_a_credential_with_no_address_to_present_it_at_is_refused() -> None:
    some_key = "some-hr-key"

    Scenario() \
        .given(some_key) \
        .when(attempting(lambda: as_handed(BambooHrSettings)(hr_api_key=some_key))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(THE_ADDRESS)
        ))


@pytest.mark.unit
def test_a_deployment_with_no_hr_source_says_no_address_of_one() -> None:
    # The source is optional, and its credential is what says there is one.
    Scenario() \
        .when(lambda: as_handed(BambooHrSettings)().hr_base_url) \
        .then(the_answer_was(""))
