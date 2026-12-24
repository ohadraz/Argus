from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import as_handed
from argus_testkit.assertions import Assertion, the_same_error_reached_the_caller
from argus_testkit.scenario import Scenario, attempting
from core import Holding, RunLost
from mcp_transport import (
    Asking,
    LostAfterSending,
    McpClient,
    McpToolError,
    McpUnreachable,
    WriteMcpEndpoint,
)
from mitigation_contract import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    ChangeRefusal,
    ChangeRefused,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    OutcomeUnknown,
    Planned,
    ReplicaUndo,
    a_change_made_since,
    with_what_it_left,
)
from write_mcp_client import WriteTier, write_mcp

from write_mcp_client_test.a_running_deployment_platform import (
    SOME_APPLICATION,
    THE_AUTOSCALER_CEILING,
    THE_AUTOSCALER_FLOOR,
    THE_COUNT_RUNNING,
    THE_HISTORY_BEFORE_IT,
    THE_HISTORY_RUNNING_NOW,
    THE_PLATFORM_S_TIME,
    THE_REVISION_BEFORE_IT,
    THE_REVISION_RUNNING_NOW,
)
from write_mcp_client_test.a_running_write_server import THE_PROVIDER_S_TIME

SINCE = "2026-08-20T11:00:00Z"


SOME_CARD = "Tesla-V100-SXM2-16GB"
SOME_FLAG = "monthly-spend-feature"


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


# A plan and a descriptor nothing in a case reads, for the cases about how a
# write is asked rather than what it writes.
DONT_CARE_PLANNED_FLAG = Planned(descriptor=FlagUndo(flag=SOME_FLAG, was_enabled=True),
                                 since=THE_PROVIDER_S_TIME)


DONT_CARE_SERVICE = "dont-care-service"
DONT_CARE_CACHE_KEY = "dont-care:cache:key"
DONT_CARE_BRANCH = "argus/dont-care"
DONT_CARE_BASE = "main"
DONT_CARE_TEXT = "dont care"

# Where a write tier is, waiting for its answers a bound that is not the one
# the settings default to - so a client built waiting it waited for what its
# endpoint said, and not for a figure of its own.
SOME_ANSWER_BOUND = 690.0
DONT_CARE_HOST = "dont-care-host"
DONT_CARE_PORT = 8199
AN_ENDPOINT_WAITING_SOME_BOUND = as_handed(WriteMcpEndpoint)(
    write_mcp_host=DONT_CARE_HOST,
    write_mcp_port=DONT_CARE_PORT,
    write_mcp_answered_within_seconds=SOME_ANSWER_BOUND
)


# The two writes a second asking would make twice: neither leaves a mark a
# second asking could find. A restart is Argo CD's own resource action, and a
# discard removes what it names.
EVERY_WRITE_NOT_TO_BE_ASKED_TWICE = [
    pytest.param(lambda tier: tier.restart_service(DONT_CARE_SERVICE),
                 id="restart"),
    pytest.param(lambda tier: tier.discard_cache_entries([DONT_CARE_CACHE_KEY]),
                 id="discard")
]


# Every other write: each finds its own mark at its target, or what it wrote,
# and answers a second asking as made.
EVERY_WRITE_ASKED_AGAIN_AS_MADE = [
    pytest.param(lambda tier: tier.set_feature_flag(
        DONT_CARE_PLANNED_FLAG, enabled=not DONT_CARE_PLANNED_FLAG.descriptor.was_enabled),
                 id="flag"),
    pytest.param(lambda tier: tier.roll_back_deployment(
        Planned(descriptor=THE_ROLLBACK_PLANNED, since=THE_PLATFORM_S_TIME)),
                 id="rollback"),
    pytest.param(lambda tier: tier.restore_deployment(THE_ROLLBACK_PLANNED),
                 id="rollback-put-back"),
    pytest.param(lambda tier: tier.scale_out(
        Planned(descriptor=THE_SCALE_OUT_PLANNED, since=THE_PLATFORM_S_TIME)),
                 id="scale-out"),
    pytest.param(lambda tier: tier.restore_replica_count(THE_SCALE_OUT_PLANNED),
                 id="scale-out-put-back"),
    pytest.param(lambda tier: tier.pin_autoscaler(
        Planned(descriptor=THE_AUTOSCALER_PIN_PLANNED, since=THE_PLATFORM_S_TIME)),
                 id="autoscaler-pin"),
    pytest.param(lambda tier: tier.restore_autoscaler_floor(THE_AUTOSCALER_PIN_PLANNED),
                 id="autoscaler-pin-put-back"),
    pytest.param(lambda tier: tier.pin_to_accelerator(
        Planned(descriptor=THE_ACCELERATOR_PIN_PLANNED, since=THE_PLATFORM_S_TIME)),
                 id="accelerator-pin"),
    pytest.param(lambda tier: tier.restore_accelerator_pin(THE_ACCELERATOR_PIN_PLANNED),
                 id="accelerator-pin-put-back"),
    pytest.param(lambda tier: tier.commit_to_new_branch(
        DONT_CARE_BRANCH, DONT_CARE_BASE, {DONT_CARE_TEXT: DONT_CARE_TEXT}, DONT_CARE_TEXT),
                 id="branch"),
    pytest.param(lambda tier: tier.open_pull_request(
        DONT_CARE_BRANCH, DONT_CARE_BASE, DONT_CARE_TEXT, DONT_CARE_TEXT),
                 id="pull-request")
]


# Every read the write tier serves: the plans, whether a claim's change was
# made, whether a change made is still Argus's, and the flag provider's log.
DONT_CARE_PLANNED_ROLLBACK = Planned(descriptor=THE_ROLLBACK_PLANNED, since=THE_PLATFORM_S_TIME)
DONT_CARE_PLANNED_SCALE_OUT = Planned(descriptor=THE_SCALE_OUT_PLANNED,
                                      since=THE_PLATFORM_S_TIME)


DONT_CARE_PLANNED_AUTOSCALER_PIN = Planned(descriptor=THE_AUTOSCALER_PIN_PLANNED,
                                           since=THE_PLATFORM_S_TIME)


DONT_CARE_PLANNED_ACCELERATOR_PIN = Planned(descriptor=THE_ACCELERATOR_PIN_PLANNED,
                                            since=THE_PLATFORM_S_TIME)


EVERY_READ_OF_THE_WRITE_TIER = [
    pytest.param(lambda tier: tier.plan_flag(SOME_FLAG, enabled=False), id="plan-flag"),
    pytest.param(lambda tier: tier.plan_rollback(SOME_APPLICATION),
                 id="plan-rollback"),
    pytest.param(lambda tier: tier.plan_scale_out(SOME_APPLICATION),
                 id="plan-scale-out"),
    pytest.param(lambda tier: tier.plan_autoscaler_pin(SOME_APPLICATION),
                 id="plan-autoscaler-pin"),
    pytest.param(lambda tier: tier.plan_accelerator_pin(SOME_APPLICATION, SOME_CARD),
                 id="plan-accelerator-pin"),
    pytest.param(lambda tier: tier.whether_flag_was_made(DONT_CARE_PLANNED_FLAG),
                 id="whether-flag-was-made"),
    pytest.param(lambda tier: tier.whether_rollback_was_made(DONT_CARE_PLANNED_ROLLBACK),
                 id="whether-rollback-was-made"),
    pytest.param(lambda tier: tier.whether_scale_out_was_made(DONT_CARE_PLANNED_SCALE_OUT),
                 id="whether-scale-out-was-made"),
    pytest.param(lambda tier: tier.whether_autoscaler_pin_was_made(
        DONT_CARE_PLANNED_AUTOSCALER_PIN), id="whether-autoscaler-pin-was-made"),
    pytest.param(lambda tier: tier.whether_accelerator_pin_was_made(
        DONT_CARE_PLANNED_ACCELERATOR_PIN), id="whether-accelerator-pin-was-made"),
    pytest.param(lambda tier: tier.flag_still_argus_s(
        DONT_CARE_PLANNED_FLAG, DONT_CARE_PLANNED_FLAG.descriptor),
                 id="flag-still-argus-s"),
    pytest.param(lambda tier: tier.rollback_still_argus_s(THE_ROLLBACK_PLANNED),
                 id="rollback-still-argus-s"),
    pytest.param(lambda tier: tier.scale_out_still_argus_s(THE_SCALE_OUT_PLANNED),
                 id="scale-out-still-argus-s"),
    pytest.param(lambda tier: tier.autoscaler_pin_still_argus_s(THE_AUTOSCALER_PIN_PLANNED),
                 id="autoscaler-pin-still-argus-s"),
    pytest.param(lambda tier: tier.accelerator_pin_still_argus_s(THE_ACCELERATOR_PIN_PLANNED),
                 id="accelerator-pin-still-argus-s"),
    pytest.param(lambda tier: tier.get_recent_flag_changes(SINCE),
                 id="recent-flag-changes"),
    pytest.param(lambda tier: tier.was_flag_changed_by_others_since(
        SOME_FLAG, THE_PROVIDER_S_TIME), id="flag-changed-by-others")
]


# Every call the tier has, whatever it asks: each is said to its caller in the
# domain's words, never the wire's.
EVERY_CALL_OF_THE_WRITE_TIER = [
    *EVERY_WRITE_NOT_TO_BE_ASKED_TWICE,
    *EVERY_WRITE_ASKED_AGAIN_AS_MADE,
    *EVERY_READ_OF_THE_WRITE_TIER
]


# A refusal saying everything a refusal can - which it was, what it left, and
# that the change had landed - so a translation that dropped any of it shows.
SOMEBODY_S_CHANGE_SINCE = a_change_made_since("somebody scaled it since the plan",
                                              THE_SCALE_OUT_PLANNED, performed=True)

# What the transport said of a tool that failed without a refusal, and of a
# change sent and never answered.
SOME_FAILURE = "[scale_out] failed: the platform's answer could not be read"
SOME_LOSS = "[restart_service] was sent and no answer came back"

# The two failures that are not the tier's answer, and reach the caller as they
# came: a walk whose run is another claim's, and a tier nobody could reach.
EVERY_FAILURE_THAT_IS_NOT_THE_TIER_S_ANSWER = [
    pytest.param(lambda: RunLost("a newer claim holds the run"), id="lost-run"),
    pytest.param(lambda: McpUnreachable("no session to the write tier could be had"),
                 id="tier-unreachable")
]


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_WRITE_NOT_TO_BE_ASKED_TWICE)
def test_a_write_a_second_asking_would_make_twice_is_asked_not_to_be_asked_again(
    asking: Callable[[WriteTier], object]
) -> None:
    # The transport asks a call once more over a new session where the first
    # got no answer. For a restart, that is a second restart: so this write
    # says it is not to be asked again, and a lost answer reaches the walk as
    # lost rather than as a service restarted twice.
    Scenario() \
        .given(
            session := _a_session_answering_anything()
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_asked(session, kind=Asking.CHANGE_ASKED_ONCE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_WRITE_ASKED_AGAIN_AS_MADE)
def test_a_write_a_second_asking_answers_as_made_is_left_to_be_asked_again(
    asking: Callable[[WriteTier], object]
) -> None:
    # The other half: a write whose second asking finds what the first made is
    # how a lost answer is recovered, and marking it not to be asked again
    # would hand an incident to a person over a change that is known.
    Scenario() \
        .given(
            session := _a_session_answering_anything()
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_asked(session, kind=Asking.CHANGE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_READ_OF_THE_WRITE_TIER)
def test_a_read_of_the_write_tier_is_asked_as_a_read(
    asking: Callable[[WriteTier], object]
) -> None:
    # A plan, whether a claim's change was made, whether a change is still
    # Argus's: none changes anything, so a lost answer is no change nobody can
    # account for - asked again, and failing as that asking failed.
    Scenario() \
        .given(
            session := _a_session_answering_anything()
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_asked(session, kind=Asking.READ)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_CALL_OF_THE_WRITE_TIER)
def test_a_refusal_the_tier_answered_with_reaches_the_caller_as_the_refusal_it_gave(
    asking: Callable[[WriteTier], object]
) -> None:
    # The Mitigator and the walk decide on which refusal it was and what it
    # left, never on how it travelled - so what reaches them is the refusal the
    # tool raised, whole, as the domain's own exception.
    Scenario() \
        .given(
            session := _a_session_raising(McpToolError(SOMEBODY_S_CHANGE_SINCE.words,
                                                       SOMEBODY_S_CHANGE_SINCE))
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_refused_with(SOMEBODY_S_CHANGE_SINCE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_CALL_OF_THE_WRITE_TIER)
def test_a_tool_that_failed_without_a_refusal_reaches_the_caller_vouching_for_nothing(
    asking: Callable[[WriteTier], object]
) -> None:
    # A tool that raised for a reason nobody foresaw said nothing about the
    # estate. It is a refusal all the same, in its own words - but one that
    # cannot vouch for what it left, since a failure nobody accounted for is
    # not one that changed nothing.
    Scenario() \
        .given(
            session := _a_session_raising(McpToolError(SOME_FAILURE))
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_refused_with(with_what_it_left(SOME_FAILURE, None))
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_CALL_OF_THE_WRITE_TIER)
def test_a_call_sent_and_never_answered_reaches_the_caller_as_an_outcome_nobody_knows(
    asking: Callable[[WriteTier], object]
) -> None:
    # Neither a refusal - nothing answered - nor a tier nobody reached: the
    # change may have been made, and the walk records the claim as nobody can
    # say, in the transport's words.
    Scenario() \
        .given(
            session := _a_session_raising(LostAfterSending(SOME_LOSS))
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_unknown_saying(SOME_LOSS)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_failure", EVERY_FAILURE_THAT_IS_NOT_THE_TIER_S_ANSWER)
def test_a_failure_that_is_not_the_tier_s_answer_reaches_the_caller_as_it_came(
    a_failure: Callable[[], BaseException]
) -> None:
    # A lost run stops the walk, and a tier nobody reached passes over every
    # action: neither is a refusal, and read as one the walk would try the next
    # candidate on a run that is not its own, or on a tier that is not there.
    failure = a_failure()

    Scenario() \
        .given(
            session := _a_session_raising(failure)
        ) \
        .when(
            attempting(lambda: WriteTier(session).restart_service(DONT_CARE_SERVICE),
                       even=RunLost)
        ) \
        .then(
            the_same_error_reached_the_caller(failure)
        )


@pytest.mark.unit
def test_a_write_client_waits_for_an_answer_as_long_as_its_endpoint_says() -> None:
    # Above the slowest tool this tier serves, a restart: waited for less, a
    # restart still being made is handed to a person as lost. The figure is the
    # endpoint's, which the settings give it, and not one the client keeps.
    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: write_mcp(AN_ENDPOINT_WAITING_SOME_BOUND, holding=Holding(),
                              builds_client=builds)
        ) \
        .then(
            _it_was_built_waiting(builds, SOME_ANSWER_BOUND)
        )


@pytest.mark.unit
def test_a_write_client_makes_its_calls_for_the_run_its_process_holds() -> None:
    # The very holding the process walks its runs under, and not one like it:
    # the client reads the claim off it as each call is made, so one built on
    # any other would name no claim, and every change would be refused.
    the_process_holding = Holding()

    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: write_mcp(AN_ENDPOINT_WAITING_SOME_BOUND, holding=the_process_holding,
                              builds_client=builds)
        ) \
        .then(
            _it_was_built_holding(builds, the_process_holding)
        )


@pytest.mark.unit
def test_leaving_the_tier_closes_its_session() -> None:
    # A process holds the tier for its life and leaves it on the way out; a
    # session left open is a thread and a socket nobody owns.
    Scenario() \
        .given(
            session := create_autospec(McpClient, instance=True)
        ) \
        .when(
            lambda: _held_and_left(WriteTier(session))
        ) \
        .then(
            _the_session_was_closed(session)
        )


def _held_and_left(tier: WriteTier) -> None:
    with tier:
        pass


def _the_session_was_closed(session: Any) -> Assertion[None]:
    def assertion(dont_care_left: None) -> bool:
        if session.close.call_count != 1:
            raise AssertionError(
                f"Expected leaving the tier to close its session once, and it was closed "
                f"{session.close.call_count} time(s)."
            )

        return True

    return assertion


def _a_session_answering_anything() -> Any:
    """A session whose every call is answered, with something no write reads -
    for the cases about how a write is asked rather than what comes back."""
    return create_autospec(McpClient, instance=True)


def _a_session_raising(failure: BaseException) -> Any:
    """A session whose every call fails with `failure`, as the transport
    raises it."""
    session = create_autospec(McpClient, instance=True)
    session.call.side_effect = failure

    return session


def _it_was_refused_with(expected: ChangeRefusal) -> Assertion[Exception | None]:
    """The domain's refusal was raised, carrying `expected` whole and saying
    its words."""
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ChangeRefused):
            raise AssertionError(
                f"Expected the call to raise a ChangeRefused carrying {expected!r}, and it "
                f"raised {raised!r}."
            )

        if raised.refusal != expected or str(raised) != expected.words:
            raise AssertionError(
                f"Expected the refusal raised to carry {expected!r} and say "
                f"[{expected.words}], and it carried {raised.refusal!r} saying [{raised}]."
            )

        return True

    return assertion


def _it_was_unknown_saying(expected: str) -> Assertion[Exception | None]:
    """An outcome nobody knows was raised, in the transport's words."""
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, OutcomeUnknown) or str(raised) != expected:
            raise AssertionError(
                f"Expected the call to raise OutcomeUnknown saying [{expected}], and it "
                f"raised {raised!r}."
            )

        return True

    return assertion


def _it_was_asked(session: Any, *, kind: Asking) -> Assertion[object]:
    """The one call made said what kind of call it is - a read, a change that
    may be asked again, or a change asked once - and said it outright, rather
    than leaving it to whatever the transport assumes."""
    def assertion(dont_care_result: object) -> bool:
        if not session.call.called:
            raise AssertionError(f"Expected one call asked as [{kind}], and none was made.")

        said = session.call.call_args.kwargs.get("asking", "nothing")

        if said is not kind:
            raise AssertionError(
                f"Expected [{session.call.call_args.args[0]}] asked as [{kind}], and it was "
                f"asked as [{said}]."
            )

        return True

    return assertion


def _it_was_built_waiting(builds: Any, seconds: float) -> Assertion[object]:
    """The one client built was told to wait `seconds` for each answer."""
    def assertion(dont_care_client: object) -> bool:
        if builds.call_args is None:
            raise AssertionError(
                f"Expected a client built waiting [{seconds}]s for an answer, and none was "
                f"built."
            )

        waits = builds.call_args.kwargs.get("answered_within")

        if waits != seconds:
            raise AssertionError(
                f"Expected the client built waiting [{seconds}]s for an answer, and it "
                f"was built waiting [{waits}]s."
            )

        return True

    return assertion


def _it_was_built_holding(builds: Any, expected: Holding) -> Assertion[object]:
    """The one client built was handed `expected` itself, to read the claim held
    from."""
    def assertion(dont_care_client: object) -> bool:
        if builds.call_args is None:
            raise AssertionError(
                "Expected a client built on the holding its process walks under, and none "
                "was built."
            )

        held = builds.call_args.kwargs.get("holding")

        if held is not expected:
            raise AssertionError(
                f"Expected the client built on the very holding its process walks under, "
                f"[{expected!r}], and it was built on [{held!r}]."
            )

        return True

    return assertion
