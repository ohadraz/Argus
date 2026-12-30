"""The write tier asked through its client, against the write server as its process
starts it, in front of the platforms' doubles.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import create_autospec

import pytest
from argocd_double import HeldByArgoCd, Write, WriteTaken
from argus_testkit.assertions import Assertion, all_of, an_error_was_raised, eventually
from argus_testkit.scenario import Scenario, attempting, calling
from core import Fence, Holding, RunLost, parse_iso
from core.replay import Receipts
from evidence_contract import FlagChange
from mcp_transport import WriteMcpEndpoint
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    AutoscalerUndo,
    ChangeFound,
    ChangeRefusalKind,
    ChangeRefused,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    FlagUndo,
    Made,
    NotMade,
    OnAFlag,
    OnAnApplication,
    OnAnApplicationsCard,
    Planned,
    ReplicaUndo,
    RestartedService,
    UndoDescriptor,
)
from unleash_double import HeldByUnleash
from write_mcp_client import WriteTier, write_mcp

from write_mcp_client_test.a_running_deployment_platform import (
    A_REVISION_SOMEBODY_DEPLOYED,
    SOME_APPLICATION,
    THE_AUTOSCALER,
    THE_AUTOSCALER_CEILING,
    THE_AUTOSCALER_FLOOR,
    THE_COUNT_RUNNING,
    THE_HISTORY_BEFORE_IT,
    THE_HISTORY_RUNNING_NOW,
    THE_PLATFORM_S_TIME,
    THE_REVISION_BEFORE_IT,
    THE_REVISION_RUNNING_NOW,
    an_application,
)
from write_mcp_client_test.a_running_write_server import (
    A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME,
    THE_NAME_IT_IS_DEPLOYED_UNDER,
    THE_PROVIDER_S_TIME,
    RunningWriteServer,
    a_running_write_mcp,
    a_world_of_its_own,
)
from write_mcp_client_test.a_write_server_holding_one_run import THE_RUN_HELD

SINCE = datetime(2026, 8, 20, 11, tzinfo=UTC)
INSIDE_THE_WINDOW = parse_iso("2026-08-20T11:04:38.033Z")
SOME_HUMAN = "admin"
SOME_CARD = "Tesla-V100-SXM2-16GB"
SOME_FLAG = "monthly-spend-feature"
# Any, since the server is told of no projects: every service's flags are in the one.
WHOSE_FLAG_IT_IS = "monthly-spend"
# The incident the run a call is made for walks, which no case here reads.
DONT_CARE_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"
# The action row a walk's platform writes are made for.
SOME_ACTION_ID = "6f1c1d2e-0000-4000-8000-0000000000a1"
# Where the mark lands on what the platform was asked to write. Spelled out
# rather than imported: the wire shape is the adapter's suite's to pin, and this
# one asserts the action travelled the whole way to it.
THE_ACTION_ANNOTATION = "argus/action"
# The node label a card is selected by, spelled out for the same reason.
THE_CARD_LABEL = "nvidia.com/gpu.product"

# What a server says of the services it is told are deployed and has no repository for,
# and how long it has to be on disk: its records are written once a second.
THE_UNDECLARED_WARNING = "services deployed with no repository declared"
LONG_PAST_ANY_FLUSH_SECONDS = 10.0

# What a change to the platform is asked for with: the application, and for a
# pin to a card the card beside it.
THE_APPLICATION = OnAnApplication(application=SOME_APPLICATION)
THE_APPLICATION_ON_SOME_CARD = OnAnApplicationsCard(application=SOME_APPLICATION,
                                                    accelerator=SOME_CARD)

# Somebody who deployed after Argus rolled back.
SOME_PERSON_DEPLOYING = "alice"

# A moment after each party's clock stands, which is where a change somebody
# made since a plan is recorded.
AFTER_THE_PLATFORM_S_PLAN = THE_PLATFORM_S_TIME + timedelta(minutes=30)
AFTER_THE_PROVIDER_S_PLAN = THE_PROVIDER_S_TIME + timedelta(minutes=1)

# The rollback the platform's history plans: from the entry running back to the
# one before it, from a platform reconciling the application itself.
THE_ROLLBACK_PLANNED = DeploymentRollbackUndo(
    application=SOME_APPLICATION,
    was_on=DeploymentRef(id=str(THE_HISTORY_RUNNING_NOW), revision=THE_REVISION_RUNNING_NOW),
    rolled_back_to=DeploymentRef(id=str(THE_HISTORY_BEFORE_IT), revision=THE_REVISION_BEFORE_IT),
    was_reconciling_itself=True
)


# Twice the count running, under the most replicas Argus may ask for.
THE_SCALE_OUT_PLANNED = ReplicaUndo(
    application=SOME_APPLICATION,
    was_replicas=THE_COUNT_RUNNING,
    replicas_asked_for=2 * THE_COUNT_RUNNING,
    was_reconciling_itself=True
)


# The floor raised to the ceiling, which is under the most Argus may ask for.
THE_AUTOSCALER_PIN_PLANNED = AutoscalerUndo(
    application=SOME_APPLICATION,
    was_min_replicas=THE_AUTOSCALER_FLOOR,
    min_replicas_asked_for=THE_AUTOSCALER_CEILING,
    was_reconciling_itself=True
)


# From a Deployment held to no card.
THE_ACCELERATOR_PIN_PLANNED = AcceleratorPinUndo(
    application=SOME_APPLICATION,
    was_pinned_to=None,
    pinned_to=SOME_CARD,
    was_reconciling_itself=True
)


# Every plan the platform answers, what it is asked with, whether the case needs
# an autoscaler staged beside the Deployment, and the change it plans.
EVERY_PLATFORM_PLAN = [
    pytest.param(lambda tier: tier.plan(ROLLBACKS, THE_APPLICATION),
                 False, THE_ROLLBACK_PLANNED, id="rollback"),
    pytest.param(lambda tier: tier.plan(SCALE_OUTS, THE_APPLICATION),
                 False, THE_SCALE_OUT_PLANNED, id="scale-out"),
    pytest.param(lambda tier: tier.plan(AUTOSCALER_PINS, THE_APPLICATION),
                 True, THE_AUTOSCALER_PIN_PLANNED, id="autoscaler-pin"),
    pytest.param(lambda tier: tier.plan(ACCELERATOR_PINS, THE_APPLICATION_ON_SOME_CARD),
                 False, THE_ACCELERATOR_PIN_PLANNED, id="accelerator-pin")
]


# A claim of the server's run from before it was last taken back.
A_CLAIM_THE_RUN_MOVED_PAST = Fence(run_id=THE_RUN_HELD.run_id, epoch=THE_RUN_HELD.epoch - 1)


# A flag switched off from on, as the provider records it once it has the
# change under the name Argus writes as: after the plan's read.
THE_FLAG_SET_AND_ASKED_AGAIN = FlagUndo(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS, was_enabled=True,
                                        written_at=AFTER_THE_PROVIDER_S_PLAN)


# Every platform write a second asking answers as made, how it is planned,
# whether the case needs an autoscaler staged beside the Deployment, and the
# change it plans.
EVERY_PLATFORM_WRITE_ASKED_AGAIN = [
    pytest.param(lambda tier: tier.plan(ROLLBACKS, THE_APPLICATION),
                 lambda planned, tier: tier.make(ROLLBACKS, planned),
                 False, THE_ROLLBACK_PLANNED, id="rollback"),
    pytest.param(lambda tier: tier.plan(SCALE_OUTS, THE_APPLICATION),
                 lambda planned, tier: tier.make(SCALE_OUTS, planned),
                 False, THE_SCALE_OUT_PLANNED, id="scale-out"),
    pytest.param(lambda tier: tier.plan(AUTOSCALER_PINS, THE_APPLICATION),
                 lambda planned, tier: tier.make(AUTOSCALER_PINS, planned),
                 True, THE_AUTOSCALER_PIN_PLANNED, id="autoscaler-pin"),
    pytest.param(lambda tier: tier.plan(ACCELERATOR_PINS, THE_APPLICATION_ON_SOME_CARD),
                 lambda planned, tier: tier.make(ACCELERATOR_PINS, planned),
                 False, THE_ACCELERATOR_PIN_PLANNED, id="accelerator-pin")
]


@pytest.fixture(scope="module")
def a_write_server_for_every_test() -> Iterator[RunningWriteServer]:
    """One real `write_mcp_server` process for the whole module, started once:
    a start is seconds, and no test here is about one."""
    with a_running_write_mcp() as server:
        yield server


@pytest.fixture
def the_server_s_endpoint(a_write_server_for_every_test: RunningWriteServer) -> WriteMcpEndpoint:
    """Where the module's write server is, for a test to point its client at."""
    return a_write_server_for_every_test.endpoint


@pytest.fixture
def running_write_mcp_over_a_platform(
    a_write_server_for_every_test: RunningWriteServer
) -> Iterator[HeldByArgoCd]:
    """The real server with a deployment platform behind it as it starts, for
    the length of one test."""
    with a_world_of_its_own(a_write_server_for_every_test) as (_, platform):
        yield platform


@pytest.fixture
def running_write_mcp(a_write_server_for_every_test: RunningWriteServer) -> Iterator[HeldByUnleash]:
    """The real server with a flag provider holding no flag behind it, for the
    length of one test."""
    with a_world_of_its_own(a_write_server_for_every_test) as (provider, _):
        yield provider


@pytest.mark.component
def test_a_flag_s_plan_survives_the_wire_and_changes_nothing(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Asked holding no run, because the walk plans before it claims. What comes
    # back is the plan whole: what the flag was found in, and the provider's own
    # time for the read - a moment a resumed walk later asks the history from.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True))
        ) \
        .when(
            _asking_the_server_as(the_server_s_endpoint, None, lambda tier: tier.plan(
                FLAG_CHANGES, OnAFlag(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS, enabled=False)))
        ) \
        .then(all_of(
            _the_plan_is(FlagUndo(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS, was_enabled=True),
                         THE_PROVIDER_S_TIME),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


@pytest.mark.component
def test_switching_a_flag_off_reaches_the_provider_through_the_real_write_server(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The whole path in two calls: the typed client, a real MCP round trip for
    # the plan and another for the change made from it, the tool, the admin
    # adapter, and the provider's own wire shape - with only the provider at the
    # far end faked. And the assertion is on the provider's state, not on what
    # the client said: an action Argus reports taking and did not take is the
    # failure that matters.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True))
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _setting(SOME_FLAG, enabled=False, tier=tier)
            )
        ) \
        .then(all_of(
            the_undo_descriptor_says_it_had_been(enabled=True),
            the_provider_now_reports_enabled(running_write_mcp, [])
        ))


@pytest.mark.component
def test_switching_a_flag_on_reaches_the_provider_through_the_real_write_server(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The direction a revert-only write tier could not perform, and the one an
    # incident caused by a flag being switched off needs.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=False))
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _setting(SOME_FLAG, enabled=True, tier=tier)
            )
        ) \
        .then(all_of(
            the_undo_descriptor_says_it_had_been(enabled=False),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


@pytest.mark.component
def test_a_flag_somebody_changed_since_its_plan_arrives_as_changed_since_and_is_left_as_set(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Somebody switched it off and back on after the plan read it: the value
    # is what the plan found, and only the history says a person is acting on
    # it. The refusal reaches the walk as its own kind - the walk escalates on
    # it rather than act beside them - saying it left nothing, and the flag is
    # as they left it.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True))
        ) \
        .when(attempting(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _planned_and_then_toggled_by_somebody(running_write_mcp, tier)
            )
        )) \
        .then(all_of(
            _it_came_back_refused_as(ChangeRefusalKind.CHANGED_SINCE),
            _it_left_behind(None),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


@pytest.mark.component
def test_reading_flag_changes_reaches_the_provider_through_the_real_write_server(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Asked holding no run, because a read changes nothing a stale walk could
    # get wrong, and is answered without asking after any run.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True)),
            calling(_somebody_switched_it(running_write_mcp, enabled=False,
                                          at=INSIDE_THE_WINDOW))
        ) \
        .when(
            _asking_the_server_as(
                the_server_s_endpoint,
                None, lambda tier: tier.get_recent_flag_changes(WHOSE_FLAG_IT_IS, SINCE)
            )
        ) \
        .then(
            the_changes_are([(SOME_FLAG, False)])
        )


@pytest.mark.component
def test_asking_whether_others_changed_a_flag_reaches_the_provider_through_the_real_write_server(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The question an undo asks before it writes: the typed client, a real MCP
    # round trip, the tool, the provider's own log and the name the server was
    # told Argus writes under. Asked holding no run, as a read is.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True)),
            calling(_somebody_switched_it(running_write_mcp, enabled=False,
                                          at=INSIDE_THE_WINDOW))
        ) \
        .when(
            _asking_the_server_as(
                the_server_s_endpoint,
                None,
                lambda tier: tier.was_flag_changed_by_others_since(
                    WHOSE_FLAG_IT_IS, SOME_FLAG, SINCE
                )
            )
        ) \
        .then(
            _the_answer_is(expected=True)
        )


def _the_answer_is(*, expected: bool | None) -> Assertion[bool | None]:
    """`is` rather than `==`: `None` and `False` are the whole distinction here."""
    def assertion(answer: object) -> bool:
        if answer is not expected:
            raise AssertionError(f"Expected the answer [{expected}], got [{answer}].")

        return True

    return assertion


@pytest.mark.component
def test_a_change_the_client_made_can_be_undone_through_the_same_calls(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Undoing a refuted mitigation is the same plan and the same write with the
    # state reversed, which is the only reason one tool serves both directions.
    # If the round trip only worked one way, a refuted action could not be put
    # back.
    #
    # Every call goes over one session, which is how the walk makes them: an
    # action and the undo that follows it are calls by one worker, and a session
    # good for only the first would leave a refuted flag where it was.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: _undoing(
                _setting(SOME_FLAG, enabled=False, tier=tier), SOME_FLAG, tier
            ))
        ) \
        .then(
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        )


@pytest.mark.component
def test_restarting_a_service_reaches_the_platform_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The second write, over the same path as the first: the typed client, a
    # real MCP round trip, the tool, the platform adapter, and Argo CD's own
    # resource-action shape - with only the platform at the far end faked.
    #
    # It is also the only test that proves the confirmation is read end to end.
    # The platform replaces the pods when the action runs, so a server that
    # returned on the POST alone would answer with the process that was serving
    # before, and the assertion on what is serving now would catch it.
    some_service = "kuki-service"

    Scenario() \
        .given(
            calling(lambda: running_write_mcp_over_a_platform.hold(an_application(some_service)))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.restart_service(
                some_service))
        ) \
        .then(all_of(
            the_platform_was_asked_to_restart(
                running_write_mcp_over_a_platform, some_service
            ),
            the_process_reported_is_the_one_now_serving(
                running_write_mcp_over_a_platform, some_service
            )
        ))


@pytest.mark.component
def test_the_server_names_a_service_deployed_with_no_repository_as_it_starts(
    a_write_server_for_every_test: RunningWriteServer
) -> None:
    # Only the process's root can ask for it: what is deployed and what has a
    # repository are two settings, and nothing else reads both. The service named is
    # the one this suite deploys under another name, which no repository is declared
    # for.
    Scenario() \
        .given(server := a_write_server_for_every_test) \
        .when(lambda: server.telemetry) \
        .then(eventually(
            _one_warning_named_as_undeclared([A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME]),
            timeout=LONG_PAST_ANY_FLUSH_SECONDS
        ))


@pytest.mark.component
def test_the_server_writes_to_a_service_under_the_name_its_deployment_declares(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Only the process's root can tell the adapter what the deployment declares: one
    # that handed on no declaration would ask for the service by its own name, which
    # this platform holds nothing under.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            calling(lambda: platform.hold(an_application(THE_NAME_IT_IS_DEPLOYED_UNDER)))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.restart_service(
                A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME))
        ) \
        .then(all_of(
            the_platform_was_asked_to_restart(platform, THE_NAME_IT_IS_DEPLOYED_UNDER),
            the_process_reported_is_the_one_now_serving(platform,
                                                        THE_NAME_IT_IS_DEPLOYED_UNDER)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("ask", "with_an_autoscaler", "planned"), EVERY_PLATFORM_PLAN)
def test_a_platform_plan_survives_the_wire_and_changes_nothing(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint,
    ask: Callable[[WriteTier], Planned[Any]],
    *, with_an_autoscaler: bool,
    planned: UndoDescriptor
) -> None:
    # Asked holding no run, because the walk plans before it claims. What comes
    # back is the plan whole - a descriptor of the action's own kind, every
    # field of it - dated by the platform's own clock: the moment a resumed walk
    # later asks whether anything landed after.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            calling(_an_autoscaler_staged_on(platform, staged=with_an_autoscaler))
        ) \
        .when(
            _asking_the_server_as(the_server_s_endpoint, None, ask)
        ) \
        .then(all_of(
            _the_plan_is(planned, THE_PLATFORM_S_TIME),
            _nothing_was_written_to(platform)
        ))


@pytest.mark.component
def test_rolling_a_configuration_back_reaches_the_platform_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The third write, and the first that is more than one request. The double
    # refuses a rollback while it still reports syncing itself, so a caller that
    # asked for the rollback without suspending reconciliation first would be
    # refused by it exactly as a real server refuses it - which is what
    # makes the order of the three requests something this test can witness
    # rather than assume.
    Scenario() \
        .when(
            _asking_the_server(the_server_s_endpoint, _rolling_back)
        ) \
        .then(all_of(
            the_platform_stopped_reconciling(running_write_mcp_over_a_platform),
            the_platform_was_rolled_back_to(
                running_write_mcp_over_a_platform, THE_HISTORY_BEFORE_IT
            ),
            the_descriptor_records_what_it_came_from(
                entry=THE_HISTORY_RUNNING_NOW,
                revision=THE_REVISION_RUNNING_NOW,
                was_reconciling_itself=True
            ),
            _the_descriptor_records_it_went_to(THE_HISTORY_BEFORE_IT, THE_REVISION_BEFORE_IT)
        ))


@pytest.mark.component
def test_restoring_a_configuration_reaches_the_platform_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # What a withdrawal does to a rollback, over the same path. Both halves have
    # to arrive: a deployment whose revision is back while the reconciliation
    # Argus suspended is still suspended looks right from every angle a reader
    # has, and silently receives nothing anybody ships to it.
    #
    # Driven from a real rollback rather than from a descriptor written here,
    # because a descriptor a test invented is one nothing proves the tier would
    # ever produce - and the entry it names is the whole of what the restore
    # acts on. Put back once the rollback's sync has finished: while it runs,
    # the platform refuses another.
    Scenario() \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.put_back(
                ROLLBACKS, _rolled_back_and_landed(running_write_mcp_over_a_platform, tier)))
        ) \
        .then(all_of(
            both_halves_were_put_back(),
            the_platform_is_reconciling_itself_again(
                running_write_mcp_over_a_platform
            ),
            the_platform_was_rolled_back_to(
                running_write_mcp_over_a_platform, THE_HISTORY_RUNNING_NOW
            )
        ))


@pytest.mark.component
def test_a_rollback_somebody_deployed_over_is_left_as_they_set_it_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The whole path of the question a put-back asks before it writes: the
    # history and the images read through the adapter, against the account the
    # server was told Argus signs in as. A person deployed after Argus's
    # rollback, so neither the revision nor the sync is touched, the
    # suspension Argus made is said to stand, and the answer says what was
    # found.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.put_back(
                ROLLBACKS, _rolled_back_and_then_deployed_over(platform, tier)
            ))
        ) \
        .then(all_of(
            _it_was_left_as_somebody_set_it(mentioning=A_REVISION_SOMEBODY_DEPLOYED),
            _the_platform_was_not_rolled_back_again(platform),
            the_platform_stopped_reconciling(platform)
        ))


@pytest.mark.component
def test_a_rollback_somebody_deployed_over_since_its_plan_arrives_as_changed_since(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # This action's earlier asking suspended the sync and its answer was lost;
    # somebody has deployed since the plan. The rollback is not made over them,
    # and the refusal reaches the walk as its own kind carrying the suspension
    # this action's mark shows landed - the one change of Argus's out there,
    # recorded nowhere else - and saying that is all of it.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .when(attempting(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _planned_and_then_deployed_over_after_a_suspension(platform, tier)
            )
        )) \
        .then(all_of(
            _it_came_back_refused_as(ChangeRefusalKind.CHANGED_SINCE),
            _it_left_behind(THE_ROLLBACK_PLANNED),
            _the_platform_was_never_rolled_back(platform)
        ))


@pytest.mark.component
def test_an_unreachable_platform_arrives_as_its_own_kind_through_the_client(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The refusal's kind is said once, by the tool that refused, and travels
    # whole: the client raises the refusal the tool gave, so the walk reads the
    # kind the tool said. A client that re-read the failure to classify it
    # would be a second reading of the same field, and this test fails the day
    # one is added - it catches the kind, and a refusal of any other does not
    # satisfy it.
    running_write_mcp_over_a_platform.goes_down()

    Scenario() \
        .when(
            attempting(
                _asking_the_server(the_server_s_endpoint, _rolling_back)
            )
        ) \
        .then(all_of(_it_came_back_refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE)))


@pytest.mark.component
def test_scaling_out_from_its_plan_reaches_the_platform_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The count the plan asked for is the count the platform's Deployment now
    # declares, and reconciliation was suspended first - a count left under
    # automated sync is put straight back by the next sync.
    Scenario() \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.make(
                SCALE_OUTS, tier.plan(SCALE_OUTS, THE_APPLICATION)))
        ) \
        .then(all_of(
            _the_platform_runs(running_write_mcp_over_a_platform,
                               THE_SCALE_OUT_PLANNED.replicas_asked_for),
            the_platform_stopped_reconciling(running_write_mcp_over_a_platform),
            _it_answered_as(THE_SCALE_OUT_PLANNED)
        ))


@pytest.mark.component
def test_pinning_an_autoscaler_from_its_plan_reaches_the_platform_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The floor the plan raised to is the floor the platform's autoscaler now
    # declares, and reconciliation was suspended first - a floor left under
    # automated sync is put back by the next sync.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            calling(_an_autoscaler_staged_on(platform, staged=True))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.make(
                AUTOSCALER_PINS, tier.plan(AUTOSCALER_PINS, THE_APPLICATION)))
        ) \
        .then(all_of(
            _the_autoscaler_s_floor_is(platform, THE_AUTOSCALER_PIN_PLANNED.min_replicas_asked_for),
            the_platform_stopped_reconciling(platform),
            _it_answered_as(THE_AUTOSCALER_PIN_PLANNED)
        ))


@pytest.mark.component
def test_pinning_to_a_card_reaches_the_platform_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The one action whose subject arrives from the caller: which card to hold
    # the pods to was worked out from a placement this tier never saw. So what is
    # asserted is that the card named here is the card the platform now selects,
    # and that reconciliation was suspended first - a pin left under automated
    # sync is taken off by the next sync.
    Scenario() \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: _pinning_to(SOME_CARD, tier))
        ) \
        .then(all_of(
            _the_platform_selects(running_write_mcp_over_a_platform, SOME_CARD),
            the_platform_stopped_reconciling(running_write_mcp_over_a_platform),
            _it_answered_as(THE_ACCELERATOR_PIN_PLANNED)
        ))


@pytest.mark.component
def test_restoring_a_pin_reaches_the_platform_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Driven from a real pin rather than a descriptor written here, for the
    # rollback's reason. And from a deployment that was held to no card, which
    # is the case that matters: "there was none" crosses the wire as a null,
    # and a restore that read it as "nothing recorded" would leave the pin on.
    Scenario() \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.put_back(
                ACCELERATOR_PINS, _pinning_to(SOME_CARD, tier)))
        ) \
        .then(all_of(
            _both_halves_of_the_pin_were_put_back(),
            _the_platform_selects(running_write_mcp_over_a_platform, None),
            the_platform_is_reconciling_itself_again(
                running_write_mcp_over_a_platform
            )
        ))


@pytest.mark.component
def test_a_platform_write_carries_the_action_it_was_made_for_to_the_platform(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The whole path the mark travels: the action the walk acts for, into the
    # call's `_meta` by the client, out of it by the tool, and onto the object
    # the platform was asked to write. Read off the suspension, which is the
    # rollback's own merge patch and so what the platform keeps.
    Scenario() \
        .when(
            _asking_the_server(the_server_s_endpoint, _rolling_back)
        ) \
        .then(
            _every_sync_patch_was_for(running_write_mcp_over_a_platform, SOME_ACTION_ID)
        )


@pytest.mark.component
def test_a_platform_write_made_while_no_action_is_taken_is_refused_and_changes_nothing(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Made, it would be a write on the platform nobody could tell from a
    # person's. Refused as an ordinary refusal - the run is still held, so not a
    # lost one - and before anything was asked to change. The plan before it is
    # a read, and is answered.
    Scenario() \
        .when(attempting(
            _asking_the_server_as(the_server_s_endpoint, THE_RUN_HELD, _rolling_back),
            even=RunLost
        )) \
        .then(all_of(
            an_error_was_raised(ChangeRefused),
            _it_did_not_come_back_as(RunLost),
            _it_did_not_come_back_refused_as(ChangeRefusalKind.CHANGED_SINCE),
            _the_sync_policy_was_never_patched(running_write_mcp_over_a_platform)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("plan", "write", "with_an_autoscaler", "planned"),
                         EVERY_PLATFORM_WRITE_ASKED_AGAIN)
def test_a_platform_write_asked_again_for_the_same_action_is_answered_as_made_and_writes_nothing(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint,
    plan: Callable[[WriteTier], Planned[Any]],
    write: Callable[[Planned[Any], WriteTier], UndoDescriptor],
    *, with_an_autoscaler: bool,
    planned: UndoDescriptor
) -> None:
    # What the transport's second asking of a write is, as the tier hears it:
    # the same tool, the same plan, under the same action. The first asking
    # landed; the second finds the change at its target under this action's
    # mark and answers as made, writing nothing - so asking again is how a lost
    # answer is recovered, never how a change is made twice.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            calling(_an_autoscaler_staged_on(platform, staged=with_an_autoscaler))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, _asked_twice(platform, plan, write))
        ) \
        .then(all_of(
            _answered_again_as(planned),
            _the_second_asking_wrote_nothing()
        ))


@pytest.mark.component
def test_a_flag_set_asked_again_for_the_same_action_is_answered_as_made(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The flag's second asking, once the provider has recorded the first under
    # the name Argus writes as. Answered as made, dated by that record rather
    # than by a write of its own: the provider's clock has moved on by then, so
    # a second write would be dated later.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: _set_and_asked_again(
                running_write_mcp, THE_FLAG_SET_AND_ASKED_AGAIN, tier
            ))
        ) \
        .then(all_of(
            _answered_as_exactly(THE_FLAG_SET_AND_ASKED_AGAIN),
            the_provider_now_reports_enabled(running_write_mcp, [])
        ))


def _it_came_back_refused_as(expected: ChangeRefusalKind) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ChangeRefused) or raised.kind is not expected:
            raise AssertionError(
                f"Expected the call to raise a {expected} refusal, and what was "
                f"raised was {raised!r}."
            )

        return True

    return assertion


def _it_did_not_come_back_refused_as(
    excluded: ChangeRefusalKind
) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if isinstance(raised, ChangeRefused) and raised.kind is excluded:
            raise AssertionError(
                f"Expected the call not to raise a {excluded} refusal, and it did: "
                f"{raised!r}."
            )

        return True

    return assertion


@pytest.mark.component
def test_a_change_for_a_claim_the_run_moved_past_arrives_as_a_lost_run_and_changes_nothing(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The walk that made it stops writing on `RunLost`, so the tier's refusal
    # has to reach it as that and not as a tool that broke - and the flag has to
    # be where it was, or a second walk changed the world for somebody else's
    # incident. The plan is a read, and is answered whoever asks.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True))
        ) \
        .when(attempting(
            _asking_the_server_as(the_server_s_endpoint, A_CLAIM_THE_RUN_MOVED_PAST,
                                  lambda tier: _setting(SOME_FLAG, enabled=False, tier=tier)),
            even=RunLost
        )) \
        .then(all_of(
            an_error_was_raised(RunLost),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


@pytest.mark.component
def test_a_change_made_while_no_run_is_held_is_refused_and_changes_nothing(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # A caller that forgot to say which claim it acts for is a bug, not a walk
    # that lost its run - so it is an ordinary refusal that says it left nothing.
    Scenario() \
        .given(
            calling(_the_provider_holds(running_write_mcp, enabled=True))
        ) \
        .when(attempting(
            _asking_the_server_as(
                the_server_s_endpoint,
                None,
                lambda tier: _setting(SOME_FLAG, enabled=False, tier=tier)
            ),
            even=RunLost
        )) \
        .then(all_of(
            an_error_was_raised(ChangeRefused),
            _it_did_not_come_back_as(RunLost),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


def _setting(flag: str, *, enabled: bool, tier: WriteTier) -> UndoDescriptor:
    """`flag` planned and then set to `enabled` from its plan, as the walk
    makes a change: two calls over one session."""
    return tier.make(FLAG_CHANGES, tier.plan(
        FLAG_CHANGES, OnAFlag(flag=flag, service=WHOSE_FLAG_IT_IS, enabled=enabled)
    ))


def _undoing(undo_descriptor: UndoDescriptor,
             flag: str,
             tier: WriteTier) -> UndoDescriptor:
    assert isinstance(undo_descriptor, FlagUndo)

    return _setting(flag, enabled=undo_descriptor.was_enabled, tier=tier)


def _planned_and_then_toggled_by_somebody(provider: HeldByUnleash,
                                          tier: WriteTier) -> UndoDescriptor:
    """The flag planned to go off, then switched off and back on by somebody
    after the plan's read - the provider's history says so, its state does not
    - then set from the plan."""
    planned = tier.plan(FLAG_CHANGES, OnAFlag(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS,
                                              enabled=False))
    _somebody_switched_it_off_and_back_on(provider)()

    return tier.make(FLAG_CHANGES, planned)


def _rolling_back(tier: WriteTier) -> DeploymentRollbackUndo:
    """`SOME_APPLICATION` planned and then rolled back from its plan, as the
    walk makes a change: two calls over one session."""
    return tier.make(ROLLBACKS, tier.plan(ROLLBACKS, THE_APPLICATION))


def _rolled_back_and_landed(platform: HeldByArgoCd,
                            tier: WriteTier) -> DeploymentRollbackUndo:
    """A real rollback through the server, and its sync finished - the descriptor
    the rollback answered with."""
    rolled_back = _rolling_back(tier)
    platform.finished()

    return rolled_back


def _pinning_to(card: str, tier: WriteTier) -> AcceleratorPinUndo:
    """`SOME_APPLICATION` planned and then pinned to `card` from its plan."""
    return tier.make(ACCELERATOR_PINS, tier.plan(
        ACCELERATOR_PINS, OnAnApplicationsCard(application=SOME_APPLICATION, accelerator=card)
    ))


def _planned_and_then_deployed_over_after_a_suspension(
    platform: HeldByArgoCd, tier: WriteTier
) -> DeploymentRollbackUndo:
    """The rollback planned; then the sync off under this action's own mark, as
    an earlier asking whose answer was lost left it, and a deployment of
    somebody else's recorded after the plan; then the rollback asked again from
    the plan."""
    planned = tier.plan(ROLLBACKS, THE_APPLICATION)
    platform.application(SOME_APPLICATION).patch({
        "metadata": {"annotations": {THE_ACTION_ANNOTATION: SOME_ACTION_ID}},
        "spec": {"syncPolicy": {"automated": {"enabled": False}}}
    })
    platform.somebody_deployed(SOME_APPLICATION, A_REVISION_SOMEBODY_DEPLOYED,
                               at=AFTER_THE_PLATFORM_S_PLAN, by=SOME_PERSON_DEPLOYING)

    return tier.make(ROLLBACKS, planned)


def _an_autoscaler_staged_on(platform: HeldByArgoCd,
                             *, staged: bool) -> Callable[[], None]:
    """An autoscaler beside the Deployment at its declared floor, where
    `staged` - and none, as the platform starts, where not."""
    def step() -> None:
        if staged:
            platform.application(SOME_APPLICATION).declare(THE_AUTOSCALER)

    return step


def _every_sync_patch_was_for(platform: HeldByArgoCd,
                              action_id: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        marked = [
            patch.get("metadata", {}).get("annotations", {}).get(THE_ACTION_ANNOTATION)
            for patch in platform.written(Write.APPLICATION_PATCH)
        ]

        if not marked or any(each != action_id for each in marked):
            raise AssertionError(
                f"Expected every sync patch marked as made for [{action_id}], got the "
                f"marks {marked}."
            )

        return True

    return assertion


def _the_sync_policy_was_never_patched(
    platform: HeldByArgoCd
) -> Assertion[Exception | None]:
    def assertion(dont_care_error: Exception | None) -> bool:
        patched = platform.written(Write.APPLICATION_PATCH)

        if patched:
            raise AssertionError(
                f"Expected the sync policy left alone, and it was patched {patched}."
            )

        return True

    return assertion


def _nothing_was_written_to(platform: HeldByArgoCd) -> Assertion[object]:
    """No patch of the application or of any resource, no rollback and no
    action run: the platform holds what it held."""
    def assertion(dont_care_result: object) -> bool:
        if platform.writes:
            raise AssertionError(
                f"Expected nothing written to the platform, and it got {platform.writes}."
            )

        return True

    return assertion


def _the_platform_was_never_rolled_back(
    platform: HeldByArgoCd
) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        rolled_back_to = platform.written(Write.ROLLBACK)

        if rolled_back_to:
            raise AssertionError(
                f"Expected the platform never rolled back, and it was rolled back to "
                f"{rolled_back_to}."
            )

        return True

    return assertion


def _it_did_not_come_back_as(
    excluded: type[BaseException]
) -> Assertion[BaseException | None]:
    def assertion(raised: BaseException | None) -> bool:
        if isinstance(raised, excluded):
            raise AssertionError(
                f"Expected the call not to raise {excluded.__name__}, and it did: "
                f"{raised!r}."
            )

        return True

    return assertion


def _it_left_behind(expected: UndoDescriptor | None) -> Assertion[Exception | None]:
    """The refusal says the whole of what it left behind, and it is `expected` -
    every field of it but the moment it was written, which is the tier's to
    stamp."""
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ChangeRefused):
            raise AssertionError(f"Expected a refusal of the tool's, and {raised!r} was raised.")

        if not raised.left_behind_known:
            raise AssertionError(
                f"Expected the refusal to say the whole of what it left behind, and it did "
                f"not: {raised!r}."
            )

        if _without_its_moment(raised.undo_descriptor) != _without_its_moment(expected):
            raise AssertionError(
                f"Expected the refusal to have left behind [{expected!r}], and it carried "
                f"[{raised.undo_descriptor!r}]."
            )

        return True

    return assertion


def _without_its_moment(descriptor: UndoDescriptor | None) -> dict[str, Any] | None:
    if descriptor is None:
        return None

    return descriptor.model_dump(exclude={"written_at"})


def _the_plan_is(descriptor: UndoDescriptor, since: datetime) -> Assertion[Planned[Any]]:
    """The plan came back whole: the change it describes, every field of it,
    and the moment the state it was worked out from was read."""
    def assertion(planned: Planned[Any]) -> bool:
        wrong = {
            field: (expected, got)
            for field, expected, got in [("descriptor", descriptor, planned.descriptor),
                                         ("since", since, planned.since)]
            if expected != got
        }

        if wrong:
            raise AssertionError(
                f"Expected the plan to describe {descriptor!r} read at [{since}], and "
                f"{wrong} differed (expected, got)."
            )

        return True

    return assertion


def _it_answered_as(planned: UndoDescriptor) -> Assertion[UndoDescriptor]:
    """What the write answered is the change its plan described, every field of
    it but the moment it was written, which the write stamps."""
    def assertion(answered: UndoDescriptor) -> bool:
        if _without_its_moment(answered) != _without_its_moment(planned):
            raise AssertionError(
                f"Expected the write to answer with the change planned, {planned!r}, and "
                f"it answered {answered!r}."
            )

        return True

    return assertion


class _AskedAgain(NamedTuple):
    """What the second asking of a write answered, and what the platform had
    been asked to write after the first asking and after both."""

    answered_again: UndoDescriptor
    written_after_the_first: list[WriteTaken]
    written_after_both: list[WriteTaken]


def _asked_twice(platform: HeldByArgoCd,
                 plan: Callable[[WriteTier], Planned[Any]],
                 write: Callable[[Planned[Any], WriteTier], UndoDescriptor]
                 ) -> Callable[[WriteTier], _AskedAgain]:
    """Planned once, and written from that plan twice over one session under
    one action - the second asking as the transport makes it, once the first has
    landed."""
    def both_askings(tier: WriteTier) -> _AskedAgain:
        planned = plan(tier)
        write(planned, tier)
        platform.finished()
        written_after_the_first = _what_was_written_to(platform)

        return _AskedAgain(answered_again=write(planned, tier),
                           written_after_the_first=written_after_the_first,
                           written_after_both=_what_was_written_to(platform))

    return both_askings


def _answered_again_as(planned: UndoDescriptor) -> Assertion[_AskedAgain]:
    def assertion(asked: _AskedAgain) -> bool:
        return _it_answered_as(planned)(asked.answered_again)

    return assertion


def _the_second_asking_wrote_nothing() -> Assertion[_AskedAgain]:
    def assertion(asked: _AskedAgain) -> bool:
        if not asked.written_after_the_first:
            raise AssertionError(
                "Expected the first asking to write to the platform, and it wrote nothing."
            )

        if asked.written_after_both != asked.written_after_the_first:
            raise AssertionError(
                f"Expected the second asking to write nothing, and the platform's writes "
                f"went from {asked.written_after_the_first} to {asked.written_after_both}."
            )

        return True

    return assertion


def _set_and_asked_again(provider: HeldByUnleash,
                         recorded: FlagUndo,
                         tier: WriteTier) -> UndoDescriptor:
    """`recorded`'s flag planned away from the state it was in and set from
    its plan at `recorded`'s moment, and the same write asked again later from
    the same plan; what the second asking answered."""
    assert recorded.written_at is not None

    asked = not recorded.was_enabled
    planned = tier.plan(FLAG_CHANGES, OnAFlag(flag=recorded.flag, service=WHOSE_FLAG_IT_IS,
                                              enabled=asked))
    provider.set_the_clock(recorded.written_at)
    tier.make(FLAG_CHANGES, planned)
    provider.set_the_clock(recorded.written_at + timedelta(minutes=1))

    return tier.make(FLAG_CHANGES, planned)


def _answered_as_exactly(expected: UndoDescriptor) -> Assertion[UndoDescriptor]:
    """Every field, the moment it was written included."""
    def assertion(answered: UndoDescriptor) -> bool:
        if answered != expected:
            raise AssertionError(f"Expected the write to answer [{expected!r}], and it "
                                 f"answered [{answered!r}].")

        return True

    return assertion


def _asking_the_server[T](endpoint: WriteMcpEndpoint,
                          ask: Callable[[WriteTier], T]) -> Callable[[], T]:
    """`_asking_the_server_as` the claim that holds the server's run, acting for
    an action, as a walk's worker asks it."""
    return _asking_the_server_as(endpoint, THE_RUN_HELD, ask, acting_for=SOME_ACTION_ID)


def _asking_the_server_as[T](endpoint: WriteMcpEndpoint,
                             held: Fence | None,
                             ask: Callable[[WriteTier], T],
                             acting_for: str | None = None) -> Callable[[], T]:
    """The write tier, over a session to the subprocess the fixture started at
    `endpoint`, held for one `when` by a process holding `held` - or holding no
    run, for `None` - and acting for the action `acting_for` names, where it
    names one. The endpoint is handed over rather than left in this process's
    environment for the client to find.

    Closed on the way out, so a test leaves no session and no thread behind it.
    """
    def step() -> T:
        holding = Holding()

        with (
            write_mcp(endpoint, holding=holding,
                      receipts=create_autospec(Receipts, instance=True)) as tier,
            (holding.of(held, incident_id=DONT_CARE_INCIDENT_ID) if held is not None
             else nullcontext()),
            holding.acting_for(acting_for) if acting_for is not None else nullcontext()
        ):
            return ask(tier)

    return step


def _the_provider_holds(provider: HeldByUnleash, *, enabled: bool) -> Callable[[], None]:
    """`SOME_FLAG`, on or off, and no other."""
    def step() -> None:
        provider.hold(SOME_FLAG, enabled=enabled)

    return step


def _somebody_switched_it(provider: HeldByUnleash,
                          *, enabled: bool,
                          at: datetime) -> Callable[[], None]:
    """`SOME_FLAG` switched by a person at `at`: its state and the provider's
    history both saying so."""
    def step() -> None:
        provider.somebody_switched(SOME_FLAG, enabled=enabled, at=at, by=SOME_HUMAN)

    return step


def _somebody_switched_it_off_and_back_on(provider: HeldByUnleash) -> Callable[[], None]:
    """Both after the plan's read, so the flag is as the plan found it and only
    the history says anybody touched it."""
    def step() -> None:
        _somebody_switched_it(provider, enabled=False, at=AFTER_THE_PROVIDER_S_PLAN)()
        _somebody_switched_it(provider, enabled=True, at=AFTER_THE_PROVIDER_S_PLAN)()

    return step


def the_undo_descriptor_says_it_had_been(*, enabled: bool) -> Assertion[UndoDescriptor]:
    def assertion(undo_descriptor: UndoDescriptor) -> bool:
        if not isinstance(undo_descriptor, FlagUndo):
            raise AssertionError(
                f"Expected a flag's descriptor, got a [{undo_descriptor.kind}] one."
            )

        actual = undo_descriptor.was_enabled
        if actual is not enabled:
            raise AssertionError(f"Expected was_enabled {enabled}, got {actual}.")

        return True

    return assertion


def the_provider_now_reports_enabled(provider: HeldByUnleash,
                                     expected: list[str]) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        actual = sorted(provider.switched_on())
        if actual != sorted(expected):
            raise AssertionError(f"Expected enabled flags {sorted(expected)}, got {actual}.")

        return True

    return assertion


def the_changes_are(expected: list[tuple[str, bool]]) -> Assertion[list[FlagChange]]:
    def assertion(changes: list[FlagChange]) -> bool:
        actual = [(change.flag, change.enabled) for change in changes]
        if actual != expected:
            raise AssertionError(f"Expected changes {expected}, got {actual}.")

        return True

    return assertion


def _one_warning_named_as_undeclared(expected: list[str]) -> Assertion[Path]:
    """That the server whose telemetry is under this directory warned once of services
    deployed with no repository, and named these."""
    def assertion(telemetry: Path) -> bool:
        warned_of = [
            _the_strings_of(record, "services")
            for record in _the_records_under(telemetry)
            if record["body"]["stringValue"] == THE_UNDECLARED_WARNING
            and record["severityText"].startswith("WARN")
        ]

        if warned_of != [expected]:
            raise AssertionError(
                f"Expected one warning saying [{THE_UNDECLARED_WARNING}] and naming "
                f"{expected}, and the server's warnings of it named {warned_of}."
            )

        return True

    return assertion


def _the_records_under(telemetry: Path) -> list[dict[str, Any]]:
    """Every log record written so far, a line still being written left for later."""
    return [
        record
        for logs in telemetry.rglob("logs.jsonl")
        for line in logs.read_text(encoding="utf-8").split("\n")[:-1]
        for resource in json.loads(line)["resourceLogs"]
        for scope in resource["scopeLogs"]
        for record in scope["logRecords"]
    ]


def _the_strings_of(record: dict[str, Any], name: str) -> list[str]:
    """The list of strings a record was logged with under `name`, as OTLP writes one."""
    values = {attribute["key"]: attribute["value"] for attribute in record["attributes"]}

    return [value["stringValue"] for value in values[name]["arrayValue"]["values"]]


def the_platform_was_asked_to_restart(
    platform: HeldByArgoCd, service: str
) -> Assertion[RestartedService]:
    """The platform's own record of what it was told to do.

    Asserted on the platform rather than on what the client answered, for the
    reason the flag round trips are: an action Argus reports taking and did not
    take is the failure that matters.
    """
    def assertion(dont_care_restarted: RestartedService) -> bool:
        the_restart = WriteTaken(Write.RESOURCE_ACTION, service, "restart")

        if platform.writes != [the_restart]:
            raise AssertionError(
                f"Expected the platform to be asked to restart [{service}] and for "
                f"nothing else, and it was asked for {platform.writes}."
            )

        return True

    return assertion


def the_process_reported_is_the_one_now_serving(
    platform: HeldByArgoCd, service: str
) -> Assertion[RestartedService]:
    """What came back is the process the platform is actually serving with.

    The whole reason the tool answers with a value: a start time carried all
    the way back through the MCP round trip, matching the one the platform now
    reports, is the only evidence a caller has that the restart happened.
    """
    def assertion(restarted: RestartedService) -> bool:
        serving = max(pod.created_at.timestamp()
                      for pod in platform.application(service).pods)

        if restarted.process_start_time_seconds != serving:
            raise AssertionError(
                f"Expected the process now serving [{serving}] to be reported, "
                f"and [{restarted.process_start_time_seconds}] was."
            )

        return True

    return assertion


def the_platform_stopped_reconciling(
    platform: HeldByArgoCd
) -> Assertion[object]:
    """Reconciliation was suspended by switching `automated` off, and the rest
    of the policy is as the operator declared it.

    Argo CD reads `enabled: false` as configured and not syncing, so the
    operator's `automated` object stays where it was, `selfHeal` and all. A
    caller that removed `automated` would suspend sync and lose that with it; one
    that sent a policy to the spec route would replace the whole spec.
    """
    def assertion(dont_care_result: object) -> bool:
        policy = platform.application(SOME_APPLICATION).sync_policy

        if not platform.written(Write.APPLICATION_PATCH):
            raise AssertionError(
                "Expected the sync policy to have been patched before the "
                "change, and the platform was never asked to change it - so "
                "the change was asked for against an application still "
                "reconciling itself."
            )

        automated = policy.get("automated")

        if automated is None or automated.get("enabled") is not False:
            raise AssertionError(
                f"Expected reconciliation to be suspended by switching "
                f"`automated` off, and the platform holds [{policy}]."
            )

        if automated.get("selfHeal") is not True:
            raise AssertionError(
                f"Expected the operator's `selfHeal` to survive the suspension, "
                f"and the platform holds [{policy}]."
            )

        return True

    return assertion


def the_platform_was_rolled_back_to(
    platform: HeldByArgoCd, entry: int
) -> Assertion[object]:
    """The entry the platform was actually returned to.

    Read from the platform rather than from the descriptor, for the reason the
    restart is: what Argus says it did and what the world received are the two
    things worth keeping apart.
    """
    def assertion(dont_care_result: object) -> bool:
        rolled_back_to = platform.written(Write.ROLLBACK)

        if entry not in rolled_back_to:
            raise AssertionError(
                f"Expected the platform to be rolled back to history entry "
                f"[{entry}], and it was asked for {rolled_back_to}."
            )

        return True

    return assertion


def the_descriptor_records_what_it_came_from(
    entry: int, revision: str, *, was_reconciling_itself: bool
) -> Assertion[DeploymentRollbackUndo]:
    """Both pieces of prior state, carried back through the round trip.

    The descriptor is the only record of what a rollback cost, and it has to
    survive serialisation to be worth anything: a withdrawal reads it back
    hours later, and a field lost in transit is a change nobody can put back.
    """
    def assertion(descriptor: DeploymentRollbackUndo) -> bool:
        came_from = DeploymentRef(id=str(entry), revision=revision)

        if descriptor.was_on != came_from:
            raise AssertionError(
                f"Expected the descriptor to record coming from {came_from!r}, and "
                f"it records {descriptor.was_on!r}."
            )

        if descriptor.was_reconciling_itself is not was_reconciling_itself:
            raise AssertionError(
                f"Expected the descriptor to record that the platform was "
                f"syncing itself [{was_reconciling_itself}], and it records "
                f"[{descriptor.was_reconciling_itself}] - so a withdrawal would "
                f"leave reconciliation as Argus left it."
            )

        return True

    return assertion


def both_halves_were_put_back() -> Assertion[DeploymentRestored]:
    """A restore that managed one of the two is not a restore.

    Reported as two flags rather than one answer because the half that fails is
    the quiet one, and a caller has to be able to say which is still changed.
    """
    def assertion(restored: DeploymentRestored) -> bool:
        if not (restored.revision_put_back and restored.reconciliation_put_back):
            raise AssertionError(
                f"Expected both the revision and the sync policy to be put "
                f"back, and the tier reported revision_put_back="
                f"[{restored.revision_put_back}] reconciliation_put_back="
                f"[{restored.reconciliation_put_back}]."
            )

        return True

    return assertion


def the_platform_is_reconciling_itself_again(
    platform: HeldByArgoCd
) -> Assertion[object]:
    """The arrangement Argus found, put back as it found it.

    Asserted on the platform's own state rather than on what was written to it,
    because the thing that matters is that the deployment receives what people
    ship to it again - not that a request was made.
    """
    def assertion(dont_care_result: object) -> bool:
        if not platform.application(SOME_APPLICATION).syncs_itself:
            raise AssertionError(
                "Expected the platform to be reconciling the application "
                "itself again, and it is still suspended - so the deployment "
                "silently receives nothing anybody ships to it."
            )

        return True

    return assertion


def _the_platform_selects(platform: HeldByArgoCd,
                          card: str | None) -> Assertion[object]:
    """The card the platform's own Deployment now holds its pods to.

    Read from the platform rather than from what came back, for the reason the
    other writes are: what Argus says it did and what the world received are
    the two things worth keeping apart.
    """
    def assertion(dont_care_result: object) -> bool:
        held_to = platform.application(SOME_APPLICATION).node_selector.get(THE_CARD_LABEL)

        if held_to != card:
            raise AssertionError(
                f"Expected the platform's Deployment to be held to [{card}], and "
                f"it is held to [{held_to}]."
            )

        return True

    return assertion


def _the_platform_runs(platform: HeldByArgoCd,
                       replicas: int | None) -> Assertion[object]:
    """The count the platform's own Deployment now declares, read from the
    platform for `_the_platform_selects`'s reason."""
    def assertion(dont_care_result: object) -> bool:
        declared = platform.application(SOME_APPLICATION).replicas

        if declared != replicas:
            raise AssertionError(
                f"Expected the platform's Deployment to declare [{replicas}] replicas, "
                f"and it declares [{declared}]."
            )

        return True

    return assertion


def _the_autoscaler_s_floor_is(platform: HeldByArgoCd,
                               floor: int) -> Assertion[object]:
    """The floor the platform's own autoscaler now declares, read from the
    platform for `_the_platform_selects`'s reason."""
    def assertion(dont_care_result: object) -> bool:
        declared = platform.application(SOME_APPLICATION).autoscaler_floor

        if declared != floor:
            raise AssertionError(
                f"Expected the platform's autoscaler to declare the floor [{floor}], "
                f"and it declares [{declared}]."
            )

        return True

    return assertion


def _both_halves_of_the_pin_were_put_back() -> Assertion[AcceleratorPinRestored]:
    def assertion(restored: AcceleratorPinRestored) -> bool:
        if not (restored.pin_put_back and restored.reconciliation_put_back):
            raise AssertionError(
                f"Expected both the pin and the sync policy to be put back, and "
                f"the tier reported pin_put_back=[{restored.pin_put_back}] "
                f"reconciliation_put_back=[{restored.reconciliation_put_back}]."
            )

        return True

    return assertion


def _rolled_back_and_then_deployed_over(platform: HeldByArgoCd,
                                        tier: WriteTier) -> DeploymentRollbackUndo:
    """A real rollback through the server, and once it landed a deployment of
    somebody else's after it - the descriptor the rollback answered with, to put
    back."""
    rolled_back = _rolled_back_and_landed(platform, tier)
    platform.somebody_deployed(SOME_APPLICATION, A_REVISION_SOMEBODY_DEPLOYED,
                               at=AFTER_THE_PLATFORM_S_PLAN, by=SOME_PERSON_DEPLOYING)

    return rolled_back


def _the_descriptor_records_it_went_to(entry: int,
                                       revision: str) -> Assertion[DeploymentRollbackUndo]:
    """The deployment rolled back to - its entry and its revision - carried back
    through the round trip: what a withdrawal hours later compares the platform
    with."""
    def assertion(descriptor: DeploymentRollbackUndo) -> bool:
        went_to = DeploymentRef(id=str(entry), revision=revision)

        if descriptor.rolled_back_to != went_to:
            raise AssertionError(
                f"Expected the descriptor to record rolling back to {went_to!r}, and "
                f"it records {descriptor.rolled_back_to!r}."
            )

        return True

    return assertion


def _it_was_left_as_somebody_set_it(mentioning: str) -> Assertion[DeploymentRestored]:
    def assertion(restored: DeploymentRestored) -> bool:
        if restored.left_because is None or mentioning not in restored.left_because:
            raise AssertionError(
                f"Expected the deployment left as somebody set it, naming "
                f"[{mentioning}], and the tier reported {restored!r}."
            )

        if not restored.reconciliation_still_suspended:
            raise AssertionError(
                f"Expected the sync Argus suspended said to be still suspended, and "
                f"the tier reported {restored!r}."
            )

        return True

    return assertion


def _the_platform_was_not_rolled_back_again(
    platform: HeldByArgoCd
) -> Assertion[object]:
    """One rollback - Argus's own - and none after it: the put-back wrote
    nothing over the deployment somebody made since."""
    def assertion(dont_care_result: object) -> bool:
        rolled_back_to = platform.written(Write.ROLLBACK)

        if rolled_back_to != [THE_HISTORY_BEFORE_IT]:
            raise AssertionError(
                f"Expected only Argus's rollback to entry [{THE_HISTORY_BEFORE_IT}], "
                f"and the platform was asked for {rolled_back_to}."
            )

        return True

    return assertion


# When the provider recorded a change Argus made from a plan: after the plan's
# read, as a real change lands. And when somebody changed the flag after that.
WHEN_ARGUS_S_CHANGE_WAS_RECORDED = AFTER_THE_PROVIDER_S_PLAN
WHEN_SOMEBODY_CHANGED_IT_AFTER = WHEN_ARGUS_S_CHANGE_WAS_RECORDED + timedelta(minutes=1)


@pytest.mark.component
def test_a_flag_still_as_argus_left_it_is_said_so_through_the_real_write_server(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The whole path of the question a resumed walk asks before it watches a
    # flag it did not set: the typed client, a real MCP round trip, the tool,
    # the provider's own log from the plan's read and the name the server was
    # told Argus writes under. A read - the flag is where it was.
    Scenario() \
        .given(
            the_plan := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _a_flag_switched_off_by_argus(
                    running_write_mcp, WHEN_ARGUS_S_CHANGE_WAS_RECORDED, tier
                )
            )()
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.flag_still_argus_s(
                the_plan, _as_recorded_at(the_plan, WHEN_ARGUS_S_CHANGE_WAS_RECORDED)
            ))
        ) \
        .then(all_of(
            _it_was_found(still_argus_s=True),
            the_provider_now_reports_enabled(running_write_mcp, [])
        ))


@pytest.mark.component
def test_a_flag_somebody_changed_since_argus_set_it_is_said_so_through_the_real_write_server(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Changed since crosses the wire as itself, with what was found - not as
    # nobody-can-say, and not as a refusal: it is an answer, and the walk
    # escalates on it rather than watch somebody's flag as Argus's.
    Scenario() \
        .given(
            the_plan := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _a_flag_switched_off_by_argus(
                    running_write_mcp, WHEN_ARGUS_S_CHANGE_WAS_RECORDED, tier
                )
            )(),
            calling(_somebody_switched_it(running_write_mcp, enabled=True,
                                          at=WHEN_SOMEBODY_CHANGED_IT_AFTER))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.flag_still_argus_s(
                the_plan, _as_recorded_at(the_plan, WHEN_ARGUS_S_CHANGE_WAS_RECORDED)
            ))
        ) \
        .then(all_of(
            _it_was_found(still_argus_s=False),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


@pytest.mark.component
def test_a_flag_whose_history_shows_no_change_since_its_plan_is_said_to_be_nobody_s_to_say(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The row says Argus changed the flag, and the provider's history since the
    # plan holds no change at all: the two contradict each other, and the
    # answer crosses the wire as nobody-can-say rather than either of the others.
    Scenario() \
        .given(
            the_plan := _asking_the_server(the_server_s_endpoint, lambda tier: _a_flag_planned_off(
                running_write_mcp, tier
            ))()
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.flag_still_argus_s(
                the_plan, _as_recorded_at(the_plan, WHEN_ARGUS_S_CHANGE_WAS_RECORDED)
            ))
        ) \
        .then(all_of(
            _it_was_found(still_argus_s=None),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


@pytest.mark.component
def test_a_rollback_still_argus_s_is_said_so_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Driven from a real rollback, for the restore's reason: a descriptor a test
    # invented is one nothing proves the tier would produce. The history and
    # the images read through the adapter, against the account the server was
    # told Argus signs in as - the restore's own check, asked on its own.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_rollback_made := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _rolled_back_and_landed(platform, tier)
            )(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.still_argus_s(
                ROLLBACKS, the_rollback_made))
        ) \
        .then(all_of(
            _it_was_found(still_argus_s=True),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


@pytest.mark.component
def test_a_rollback_somebody_deployed_over_is_said_so_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # A person deployed after Argus's rollback: the answer says what was found,
    # in the words the restore leaves a rollback standing with.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_rollback_made := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _rolled_back_and_then_deployed_over(platform, tier)
            )(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.still_argus_s(
                ROLLBACKS, the_rollback_made))
        ) \
        .then(all_of(
            _it_was_found(still_argus_s=False, mentioning=A_REVISION_SOMEBODY_DEPLOYED),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


@pytest.mark.component
def test_a_scale_out_still_argus_s_is_said_so_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Asked acting for the action that made it, as a resumed walk asks it: the
    # count is the one asked for, and the Deployment carries this action's mark,
    # which travels to the tier in the call's `_meta` as a write's does.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_scale_out_made := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.make(SCALE_OUTS, tier.plan(SCALE_OUTS, THE_APPLICATION))
            )(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: tier.still_argus_s(
                SCALE_OUTS, the_scale_out_made))
        ) \
        .then(all_of(
            _it_was_found(still_argus_s=True),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


@pytest.mark.component
def test_an_autoscaler_pin_still_argus_s_is_said_so_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The autoscaler is staged inside the step that pins it: a `calling` step
    # runs after every value in `given` is built, and the pin is one of them.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_pin_made := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _an_autoscaler_pinned_on(platform, tier)
            )(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.still_argus_s(AUTOSCALER_PINS, the_pin_made)
            )
        ) \
        .then(all_of(
            _it_was_found(still_argus_s=True),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


@pytest.mark.component
def test_a_pin_to_a_card_still_argus_s_is_said_so_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_pin_made := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _pinning_to(SOME_CARD, tier)
            )(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.still_argus_s(ACCELERATOR_PINS, the_pin_made)
            )
        ) \
        .then(all_of(
            _it_was_found(still_argus_s=True),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


def _an_autoscaler_pinned_on(platform: HeldByArgoCd,
                             tier: WriteTier) -> AutoscalerUndo:
    """An autoscaler staged beside the Deployment, then pinned from its plan, as
    the walk makes a change: two calls over one session."""
    _an_autoscaler_staged_on(platform, staged=True)()

    return tier.make(AUTOSCALER_PINS, tier.plan(AUTOSCALER_PINS, THE_APPLICATION))


def _it_was_found(*, still_argus_s: bool | None,
                  mentioning: str | None = None) -> Assertion[ChangeFound]:
    """The answer crossed the wire as itself - `is` rather than `==`, since
    `None` and `False` are the whole distinction - saying what was found, where
    a case names something it must mention."""
    def assertion(found: ChangeFound) -> bool:
        if found.still_argus_s is not still_argus_s:
            raise AssertionError(
                f"Expected the change found still Argus's [{still_argus_s}], got {found!r}."
            )

        if mentioning is not None and (found.found is None or mentioning not in found.found):
            raise AssertionError(
                f"Expected what was found to name [{mentioning}], got [{found.found}]."
            )

        return True

    return assertion


def _what_was_written_to(platform: HeldByArgoCd) -> list[WriteTaken]:
    """Every write the platform has taken so far."""
    return list(platform.writes)


def _nothing_more_was_written_to(platform: HeldByArgoCd,
                                 written_by_then: list[WriteTaken]) -> Assertion[object]:
    """The platform was asked for no write beyond `written_by_then`: the check
    read, and changed nothing."""
    def assertion(dont_care_result: object) -> bool:
        written_now = _what_was_written_to(platform)

        if written_now != written_by_then:
            raise AssertionError(
                f"Expected nothing more written to the platform than {written_by_then}, "
                f"got {written_now}."
            )

        return True

    return assertion


# The flag change a claim plans: the flag found on, to be switched off.
THE_FLAG_CHANGE_PLANNED = FlagUndo(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS, was_enabled=True)


@pytest.mark.component
def test_a_flag_change_argus_made_from_its_plan_is_found_made_through_the_real_write_server(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # The whole path of the first question a resumed walk asks of a claim: the
    # change made through the real server from its plan, the provider recording
    # it under the name Argus writes as, then the read on the same plan. Made,
    # with the plan's change and when the provider recorded it - the moment the
    # walk dates the change by - and the flag left as the change left it.
    the_change_recorded_at = AFTER_THE_PROVIDER_S_PLAN

    Scenario() \
        .given(
            the_plan := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _a_flag_switched_off_by_argus(
                    running_write_mcp, the_change_recorded_at, tier
                )
            )()
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.was_made(FLAG_CHANGES, the_plan)
            )
        ) \
        .then(all_of(
            _it_was_made_as(THE_FLAG_CHANGE_PLANNED),
            _it_was_made_at(the_change_recorded_at),
            the_provider_now_reports_enabled(running_write_mcp, [])
        ))


@pytest.mark.component
def test_a_flag_change_nothing_landed_of_is_found_not_made_through_the_real_write_server(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Planned and never written: nothing in the history since the plan, so
    # nothing landed - not made across the wire, not a refusal, carrying nothing,
    # since a flag has no suspension before it - and the flag where the plan
    # found it.
    nothing_left = None

    Scenario() \
        .given(
            the_plan := _asking_the_server(the_server_s_endpoint, lambda tier: _a_flag_planned_off(
                running_write_mcp, tier
            ))()
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.was_made(FLAG_CHANGES, the_plan)
            )
        ) \
        .then(all_of(
            _nothing_landed(left_behind=nothing_left),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


@pytest.mark.component
def test_a_flag_somebody_changed_since_its_plan_arrives_as_changed_since_through_the_read(
    running_write_mcp: HeldByUnleash,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Somebody switched it off and back on after the plan read it: the read
    # refuses as the write refuses, with the write's own kind, saying it left
    # nothing - and the flag is as they left it.
    Scenario() \
        .given(
            the_plan := _asking_the_server(the_server_s_endpoint, lambda tier: _a_flag_planned_off(
                running_write_mcp, tier
            ))(),
            calling(_somebody_switched_it_off_and_back_on(running_write_mcp))
        ) \
        .when(attempting(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.was_made(FLAG_CHANGES, the_plan)
            )
        )) \
        .then(all_of(
            _it_came_back_refused_as(ChangeRefusalKind.CHANGED_SINCE),
            _it_left_behind(None),
            the_provider_now_reports_enabled(running_write_mcp, [SOME_FLAG])
        ))


@pytest.mark.component
def test_a_rollback_argus_made_from_its_plan_is_found_made_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Made, when the platform's history has this rollback's entry by the account
    # Argus signs in as - dated by that entry, which the platform stamps with its
    # own clock - and nothing more written by asking.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_plan := _asking_the_server(
                the_server_s_endpoint,
                lambda tier: _planned_and_rolled_back(platform, tier)
            )(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.was_made(ROLLBACKS, the_plan)
            )
        ) \
        .then(all_of(
            _it_was_made_as(THE_ROLLBACK_PLANNED),
            _it_was_made_at(THE_PLATFORM_S_TIME),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


@pytest.mark.component
def test_a_scale_out_argus_made_from_its_plan_is_found_made_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    # Asked acting for the action that made it, as a resumed walk asks it: the
    # count the plan asked for under this action's mark, which travels to the
    # tier in the call's `_meta`. Dated by the mark - when the write tier wrote
    # it, on the tier's own clock, which nothing here holds - so said only to be
    # dated.
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_plan := _asking_the_server(the_server_s_endpoint, lambda tier: _planned_and_made(
                tier.plan(SCALE_OUTS, THE_APPLICATION),
                lambda planned: tier.make(SCALE_OUTS, planned)
            ))(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.was_made(SCALE_OUTS, the_plan)
            )
        ) \
        .then(all_of(
            _it_was_made_as(THE_SCALE_OUT_PLANNED),
            _it_was_dated(),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


@pytest.mark.component
def test_an_autoscaler_pin_argus_made_from_its_plan_is_found_made_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_plan := _asking_the_server(the_server_s_endpoint, lambda tier: _planned_and_made(
                _an_autoscaler_planned_on(platform, tier),
                lambda planned: tier.make(AUTOSCALER_PINS, planned)
            ))(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.was_made(AUTOSCALER_PINS, the_plan)
            )
        ) \
        .then(all_of(
            _it_was_made_as(THE_AUTOSCALER_PIN_PLANNED),
            _it_was_dated(),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


@pytest.mark.component
def test_a_pin_to_a_card_argus_made_from_its_plan_is_found_made_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint
) -> None:
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_plan := _asking_the_server(the_server_s_endpoint, lambda tier: _planned_and_made(
                tier.plan(ACCELERATOR_PINS, THE_APPLICATION_ON_SOME_CARD),
                lambda planned: tier.make(ACCELERATOR_PINS, planned)
            ))(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda tier: tier.was_made(ACCELERATOR_PINS, the_plan)
            )
        ) \
        .then(all_of(
            _it_was_made_as(THE_ACCELERATOR_PIN_PLANNED),
            _it_was_dated(),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


# Every platform kind's plan, made through the server holding no run, and the
# read of whether a claim's change on that plan was made.
EVERY_PLATFORM_KIND_PLANNED_AND_ASKED_AFTER = [
    pytest.param(lambda platform, tier: tier.plan(ROLLBACKS, THE_APPLICATION),
                 lambda planned, tier: tier.was_made(ROLLBACKS, planned),
                 id="rollback"),
    pytest.param(lambda platform, tier: tier.plan(SCALE_OUTS, THE_APPLICATION),
                 lambda planned, tier: tier.was_made(SCALE_OUTS, planned),
                 id="scale-out"),
    pytest.param(lambda platform, tier: _an_autoscaler_planned_on(platform, tier),
                 lambda planned, tier: tier.was_made(AUTOSCALER_PINS, planned),
                 id="autoscaler-pin"),
    pytest.param(lambda platform, tier: tier.plan(ACCELERATOR_PINS, THE_APPLICATION_ON_SOME_CARD),
                 lambda planned, tier: tier.was_made(ACCELERATOR_PINS, planned),
                 id="accelerator-pin")
]


@pytest.mark.component
@pytest.mark.parametrize(("plan", "ask"), EVERY_PLATFORM_KIND_PLANNED_AND_ASKED_AFTER)
def test_a_platform_change_planned_and_never_made_is_found_not_made_through_the_real_write_server(
    running_write_mcp_over_a_platform: HeldByArgoCd,
    the_server_s_endpoint: WriteMcpEndpoint,
    plan: Callable[[HeldByArgoCd, WriteTier], Planned[Any]],
    ask: Callable[[Planned[Any], WriteTier], Made[Any] | NotMade[Any]]
) -> None:
    # The claim was written and its worker died before the write: the platform
    # stands as the plan found it, under no mark of this action's, so nothing
    # landed and nothing of the claim's is out there - not made across the wire,
    # not a refusal - and asking wrote nothing.
    no_suspension = None
    platform = running_write_mcp_over_a_platform

    Scenario() \
        .given(
            the_plan := _asking_the_server_as(
                the_server_s_endpoint, None, lambda tier: plan(platform, tier)
            )(),
            written_by_then := _what_was_written_to(platform)
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda tier: ask(the_plan, tier))
        ) \
        .then(all_of(
            _nothing_landed(left_behind=no_suspension),
            _nothing_more_was_written_to(platform, written_by_then)
        ))


def _as_recorded_at(planned: Planned[FlagUndo], written_at: datetime) -> FlagUndo:
    """The plan's change as the row records it once made: dated by when the
    provider recorded the write."""
    return planned.descriptor.model_copy(update={"written_at": written_at})


def _a_flag_planned_off(provider: HeldByUnleash,
                        tier: WriteTier) -> Planned[FlagUndo]:
    """`SOME_FLAG` on, as the provider holds it, and its switching off planned -
    nothing written."""
    _the_provider_holds(provider, enabled=True)()

    return tier.plan(FLAG_CHANGES, OnAFlag(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS, enabled=False))


def _a_flag_switched_off_by_argus(provider: HeldByUnleash,
                                  recorded_at: datetime,
                                  tier: WriteTier) -> Planned[FlagUndo]:
    """`SOME_FLAG` planned off, and switched off from its plan through the server
    at `recorded_at` by the provider's clock, which is when it records the
    change. The plan, as the claim carries it."""
    planned = _a_flag_planned_off(provider, tier)
    provider.set_the_clock(recorded_at)
    tier.make(FLAG_CHANGES, planned)

    return planned


def _planned_and_rolled_back(platform: HeldByArgoCd,
                             tier: WriteTier) -> Planned[DeploymentRollbackUndo]:
    """`SOME_APPLICATION`'s rollback planned and made from its plan, and its sync
    finished; the plan, as the claim carries it."""
    planned = _planned_and_made(tier.plan(ROLLBACKS, THE_APPLICATION),
                                lambda planned: tier.make(ROLLBACKS, planned))
    platform.finished()

    return planned


def _planned_and_made[D](planned: Planned[D],
                         make: Callable[[Planned[D]], object]) -> Planned[D]:
    """`planned`, once its change was made from it: the plan, as the claim
    carries it."""
    make(planned)

    return planned


def _an_autoscaler_planned_on(platform: HeldByArgoCd,
                              tier: WriteTier) -> Planned[AutoscalerUndo]:
    """An autoscaler staged beside the Deployment, and its pin planned."""
    _an_autoscaler_staged_on(platform, staged=True)()

    return tier.plan(AUTOSCALER_PINS, THE_APPLICATION)


def _it_was_made_as(planned: UndoDescriptor) -> Assertion[Made[Any] | NotMade[Any]]:
    """Made, and the change made is the plan's - every field of it but the
    moment it was written, which the tier stamps."""
    def assertion(found: Made[Any] | NotMade[Any]) -> bool:
        if not isinstance(found, Made):
            raise AssertionError(
                f"Expected the change found made as {planned!r}, got [{found!r}]."
            )

        if _without_its_moment(found.descriptor) != _without_its_moment(planned):
            raise AssertionError(
                f"Expected the change found made as {planned!r}, got {found.descriptor!r}."
            )

        return True

    return assertion


def _it_was_made_at(moment: datetime) -> Assertion[Made[Any] | NotMade[Any]]:
    def assertion(found: Made[Any] | NotMade[Any]) -> bool:
        made_at = found.made_at if isinstance(found, Made) else None

        if made_at != moment:
            raise AssertionError(f"Expected the change found made at [{moment}], got [{made_at}].")

        return True

    return assertion


def _it_was_dated() -> Assertion[Made[Any] | NotMade[Any]]:
    def assertion(found: Made[Any] | NotMade[Any]) -> bool:
        if not isinstance(found, Made) or found.made_at is None:
            raise AssertionError(f"Expected the change found made and dated, got [{found!r}].")

        return True

    return assertion


def _nothing_landed(left_behind: UndoDescriptor | None) -> Assertion[Made[Any] | NotMade[Any]]:
    """Not made, arriving as such across the wire - carrying `left_behind`, what
    of the claim's is out there all the same, or `None` where nothing is."""
    def assertion(found: Made[Any] | NotMade[Any]) -> bool:
        if not isinstance(found, NotMade):
            raise AssertionError(
                f"Expected nothing landed, leaving {left_behind!r} behind, got [{found!r}]."
            )

        if found.left_behind != left_behind:
            raise AssertionError(
                f"Expected nothing landed, leaving {left_behind!r} behind, and it left "
                f"{found.left_behind!r}."
            )

        return True

    return assertion
