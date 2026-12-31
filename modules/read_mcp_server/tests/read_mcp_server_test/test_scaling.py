"""How many replicas a service asks for, and the most its autoscaler may."""

from __future__ import annotations

from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from deployment_platform import (
    DeploymentPlatformError,
    DeploymentPlatformReads,
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
)
from evidence_contract import ServiceScaling
from read_mcp_server.scaling import ScalingUnreadable, what_scales_the_service

SOME_SERVICE = "io-shop"
SOME_SCALING = ServiceScaling(replicas_wanted=5, ceiling=5)
SOME_PORT_WORDS = "the platform said no"


@pytest.mark.unit
def test_what_scales_a_service_is_what_the_platform_says_of_it() -> None:
    Scenario() \
        .given(platform := _a_platform_saying(SOME_SCALING)) \
        .when(lambda: what_scales_the_service(SOME_SERVICE, platform=platform)) \
        .then(all_of(the_answer_was(SOME_SCALING),
                     _it_was_asked_about(platform, SOME_SERVICE)))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    pytest.param(DeploymentPlatformUnavailable(SOME_PORT_WORDS), id="away"),
    pytest.param(DeploymentPlatformRefused(SOME_PORT_WORDS), id="refused")
])
def test_a_platform_that_would_not_say_is_no_service_without_an_autoscaler(
    failure: DeploymentPlatformError
) -> None:
    Scenario() \
        .given(platform := _a_platform_failing_with(failure)) \
        .when(attempting(lambda: what_scales_the_service(SOME_SERVICE, platform=platform))) \
        .then(all_of(an_error_was_raised(ScalingUnreadable),
                     the_error_mentioned(f"[{SOME_SERVICE}]: {SOME_PORT_WORDS}")))


def _it_was_asked_about(platform: MagicMock, service: str) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        asked = platform.scaling_of.call_args_list

        if asked != [call(service)]:
            raise AssertionError(f"Expected one ask, about [{service}], got {asked}.")

        return True

    return assertion


def _a_platform_saying(scaling: ServiceScaling) -> MagicMock:
    platform: MagicMock = create_autospec(DeploymentPlatformReads, instance=True)
    platform.scaling_of.return_value = scaling

    return platform


def _a_platform_failing_with(failure: DeploymentPlatformError) -> MagicMock:
    platform: MagicMock = create_autospec(DeploymentPlatformReads, instance=True)
    platform.scaling_of.side_effect = failure

    return platform
