"""The write tier as its process starts it: `apps.write_mcp`, with every adapter it
builds, in front of the vendors' stand-ins.

Only what the root alone can be wrong about: which settings reach which adapter, and what
it says as it starts. What the tier's tools do with a port, and what each crosses the wire
as, are asked where neither has a vendor in it (`write_mcp_server_test`,
`write_mcp_client_test`), and how a platform is asked is its adapter's.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import create_autospec

import pytest
from argocd_double import HeldByArgoCd, Write
from argocd_double import serving as serving_a_platform
from argus_testkit import (
    Assertion,
    InTurn,
    Scenario,
    a_free_port,
    all_of,
    as_handed,
    eventually,
    the_answer_was,
)
from core import Holding
from core.replay import Receipts
from mcp_transport import WriteMcpEndpoint
from mitigation_contract import FLAG_CHANGES, ROLLBACKS, ChangeFound, OnAFlag, OnAService
from serving_testkit import LOOPBACK, served
from unleash_double import HeldByUnleash
from unleash_double import serving as serving_a_provider
from write_mcp_client import WriteMcpWait, WriteTier, write_mcp

from apps_test.framework.a_deployed_service import (
    A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME,
    THE_NAME_IT_IS_DEPLOYED_UNDER,
    a_platform_as_it_starts,
    what_tells_a_tier_of_it,
)
from apps_test.framework.a_tier_s_process import (
    LONG_PAST_ANY_FLUSH_SECONDS,
    a_tier_s_process,
    one_warning_named_as_undeclared,
)
from apps_test.framework.a_write_server_holding_one_run import THE_RUN_HELD

# The tier's root with one thing stood in for: whether a claim still holds its run, which
# is a row in a database.
THE_ROOT = "apps_test.framework.a_write_server_holding_one_run"
THE_WRITE_TIER = "argus-write-mcp"

SOME_FLAG = "monthly-spend-feature"
WHOSE_FLAG_IT_IS = "monthly-spend"
# The name the flag provider records Argus's own writes under, and the environment it
# holds every flag in. Set rather than left to the default, so a developer's own `.env`
# cannot move either.
THE_NAME_ARGUS_WRITES_UNDER = "Argus"
THE_ENVIRONMENT = "production"
THE_PROVIDER_S_TIME = datetime(2026, 8, 20, 11, 30, tzinfo=UTC)

SOME_ACTION_ID = "6f1c1d2e-0000-4000-8000-0000000000a1"
DONT_CARE_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"
DONT_CARE_ADMIN_TOKEN = "*:*.dont-care-admin-token"
DONT_CARE_FRONTEND_TOKEN = "default:production.dont-care-frontend-token"


@dataclass(frozen=True)
class ARunningTier:
    """The process, and whichever stand-in each vendor's address answers as."""

    endpoint: WriteMcpEndpoint
    telemetry: Path
    provider: InTurn
    platform: InTurn


@pytest.fixture(scope="module")
def the_tier() -> Iterator[ARunningTier]:
    """One process for the module: a start is seconds, and no test here is about one."""
    provider = InTurn(serving_a_provider(_a_provider_as_it_starts()))
    platform = InTurn(serving_a_platform(a_platform_as_it_starts()))

    with served(provider) as provider_url, served(platform) as platform_url:
        endpoint = as_handed(WriteMcpEndpoint)(write_mcp_host=LOOPBACK,
                                               write_mcp_port=a_free_port())

        with a_tier_s_process(
            THE_ROOT,
            called=THE_WRITE_TIER,
            served_at=endpoint.write_mcp_url,
            told=what_tells_a_tier_of_it(platform_url) | {
                "WRITE_MCP_HOST": endpoint.write_mcp_host,
                "WRITE_MCP_PORT": str(endpoint.write_mcp_port),
                "UNLEASH_BASE_URL": provider_url,
                "UNLEASH_ADMIN_TOKEN": DONT_CARE_ADMIN_TOKEN,
                "UNLEASH_FRONTEND_TOKEN": DONT_CARE_FRONTEND_TOKEN,
                "UNLEASH_ACTOR": THE_NAME_ARGUS_WRITES_UNDER,
                "UNLEASH_PROJECT": _a_provider_as_it_starts().project,
                "UNLEASH_ENVIRONMENT": THE_ENVIRONMENT,
                # None: the service deployed is one no repository is declared for.
                "TARGET_REPOSITORIES": "[]"
            }
        ) as telemetry:
            yield ARunningTier(endpoint=endpoint, telemetry=telemetry, provider=provider,
                               platform=platform)


@pytest.fixture
def the_platform(the_tier: ARunningTier) -> Iterator[HeldByArgoCd]:
    """The deployment platform behind the process, a new one for every test."""
    held = a_platform_as_it_starts()
    the_tier.platform.stand_for(serving_a_platform(held))

    yield held

    the_tier.platform.stand_for(serving_a_platform(a_platform_as_it_starts()))


@pytest.fixture
def the_provider(the_tier: ARunningTier) -> Iterator[HeldByUnleash]:
    """The flag provider behind the process, a new one for every test."""
    held = _a_provider_as_it_starts()
    the_tier.provider.stand_for(serving_a_provider(held))

    yield held

    the_tier.provider.stand_for(serving_a_provider(_a_provider_as_it_starts()))


@pytest.mark.component
def test_the_tier_names_a_service_deployed_with_no_repository_as_it_starts(
    the_tier: ARunningTier
) -> None:
    # What is deployed and what has a repository are two settings, and only the root
    # reads both.
    Scenario() \
        .when(lambda: the_tier.telemetry) \
        .then(eventually(
            one_warning_named_as_undeclared([A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME]),
            timeout=LONG_PAST_ANY_FLUSH_SECONDS
        ))


@pytest.mark.component
def test_the_tier_writes_to_a_service_under_the_name_its_deployment_declares(
    the_tier: ARunningTier, the_platform: HeldByArgoCd
) -> None:
    # A root that handed on no declaration would ask for the service by its own name,
    # which this platform holds nothing under.
    Scenario() \
        .when(_asked(the_tier,
                     lambda tier: tier.restart_service(A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME)
                     .service)) \
        .then(all_of(
            the_answer_was(A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME),
            _it_was_restarted(the_platform, THE_NAME_IT_IS_DEPLOYED_UNDER)
        ))


@pytest.mark.component
@pytest.mark.usefixtures("the_platform")
def test_a_rollback_is_told_as_argus_s_by_the_account_the_tier_was_given(
    the_tier: ARunningTier
) -> None:
    # The platform records who asked, and only the settings say which of them is Argus: a
    # root that lost it would read Argus's own rollback as nobody's to put back.
    Scenario() \
        .when(_asked(the_tier, _rolled_back_and_asked_whose_it_is)) \
        .then(the_answer_was(ChangeFound(still_argus_s=True)))


@pytest.mark.component
def test_a_flag_is_switched_at_the_provider_in_the_environment_the_tier_was_given(
    the_tier: ARunningTier, the_provider: HeldByUnleash
) -> None:
    the_provider.hold(SOME_FLAG, enabled=True)

    Scenario() \
        .when(_asked(the_tier, _the_flag_switched_off)) \
        .then(_the_flags_on_are(the_provider, []))


def _a_provider_as_it_starts() -> HeldByUnleash:
    """A flag provider holding no flag. Evaluation without its lag, for the reason a
    restart lands at once."""
    return HeldByUnleash(environment=THE_ENVIRONMENT, signed_in_as=THE_NAME_ARGUS_WRITES_UNDER,
                         now=THE_PROVIDER_S_TIME, evaluation_lags=False)


def _asked[T](running: ARunningTier, ask: Callable[[WriteTier], T]) -> Callable[[], T]:
    """`ask` put to the process by a walk's worker, holding the run and acting for an
    action."""
    def step() -> T:
        holding = Holding()

        with (
            write_mcp(running.endpoint,
                      answered_within=as_handed(WriteMcpWait)().write_mcp_answered_within_seconds,
                      holding=holding,
                      receipts=create_autospec(Receipts, instance=True)) as tier,
            holding.of(THE_RUN_HELD, incident_id=DONT_CARE_INCIDENT_ID),
            holding.acting_for(SOME_ACTION_ID)
        ):
            return ask(tier)

    return step


def _rolled_back_and_asked_whose_it_is(tier: WriteTier) -> ChangeFound:
    rolled_back = tier.make(ROLLBACKS, tier.plan(
        ROLLBACKS, OnAService(service=A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME)))

    return tier.still_argus_s(ROLLBACKS, rolled_back)


def _the_flag_switched_off(tier: WriteTier) -> None:
    tier.make(FLAG_CHANGES, tier.plan(
        FLAG_CHANGES, OnAFlag(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS, enabled=False)))


def _it_was_restarted(platform: HeldByArgoCd, application: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        restarted = [write.application for write in platform.writes
                     if write.kind is Write.RESOURCE_ACTION]

        if restarted != [application]:
            raise AssertionError(f"Expected [{application}] restarted once, got {restarted}.")

        return True

    return assertion


def _the_flags_on_are(provider: HeldByUnleash, expected: list[str]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        on = sorted(provider.switched_on())

        if on != expected:
            raise AssertionError(f"Expected the flags on to be {expected}, got {on}.")

        return True

    return assertion
