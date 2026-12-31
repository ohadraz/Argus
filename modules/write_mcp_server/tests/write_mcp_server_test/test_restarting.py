"""Restarting a service through the platform, and confirming a new process serves.

What is worth pinning is the confirmation. The platform accepts a restart before a
single pod has rolled, so a restart is reported only once the start time of the
process serving the service has moved - and read for the service restarted, never
the one that was paged. Every way that confirmation can fail is a restart that did
not happen, as far as anything downstream may assume.

How Argo CD is asked - the action body, the tree, which pod is newest, the
credential - is the adapter's, and pinned in its own suite.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from itertools import chain, repeat
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    dont_care_sleep,
    it_waited,
    one_record_was_logged,
    the_error_mentioned,
)
from deployment_platform import (
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
    DeploymentPlatformWrites,
)
from mcp_transport import WriteMcpEndpoint
from mitigation_contract import ChangeRefusalKind, RestartedService
from write_mcp_server.restarting import ServiceNotRestarted, restart_service

from write_mcp_server_test.framework.refusals import (
    it_is_refused_as_unreachable,
    it_left_behind,
    it_was_refused_as,
    what_it_left_is_known,
)

DONT_CARE_SERVICE = "dont-care-service"

# Two start times that are unmistakably different processes, as seconds since the
# epoch - what a restart is confirmed by is a number that can be compared.
THE_PROCESS_THAT_WAS_SERVING = 1_787_223_600.0
THE_PROCESS_THAT_CAME_UP = 1_787_224_200.0


@pytest.mark.unit
def test_the_service_restarted_is_the_one_asked_about_not_a_configured_one() -> None:
    # The resource name used to be configuration, which was true for as long as
    # the only service Argus could restart was the one it was paged about. A
    # mitigation addressed at a dependency makes a fixed name actively wrong: the
    # platform would restart the wrong thing and report success.
    a_dependency_of_the_alerting_service = "kuki-pricing"
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: restart_service(
            a_dependency_of_the_alerting_service, platform, sleep=dont_care_sleep
        )) \
        .then(_the_restart_was_asked_of(a_dependency_of_the_alerting_service, platform))


@pytest.mark.unit
def test_what_is_serving_is_read_before_the_restart_is_asked_for() -> None:
    # The reading before is what the reading after is compared against. Taken
    # after the action, it could already be the new process, and a restart that
    # landed would be waited on until it timed out.
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: _restarting(platform)) \
        .then(_it_was_asked_in_order(
            platform, "newest_pod_started_at", "restart", "newest_pod_started_at"
        ))


@pytest.mark.unit
def test_a_restart_returns_only_once_a_new_process_is_serving() -> None:
    # The action returns as soon as the platform has patched the template,
    # which is before a single pod has rolled. A caller that trusted the action
    # would re-read the metrics against the process that is still leaking,
    # watch memory stay where it was, and refute a hypothesis that was right.
    platform = a_platform_that_rolls_after(stale_readings=2)

    Scenario() \
        .given(platform) \
        .when(lambda: _restarting(platform)) \
        .then(all_of(
            _the_service_was_looked_at(times=4, platform=platform),
            _the_process_that_came_up_is(DONT_CARE_SERVICE, THE_PROCESS_THAT_CAME_UP)
        ))


@pytest.mark.unit
def test_a_process_still_serving_is_looked_at_again_only_after_a_wait() -> None:
    # Taken with no wait between them, the looks would ask the platform as fast as it
    # answers, for as long as a pod takes to roll.
    looks_at_the_old_process = 2
    waits = Kept[float]()

    Scenario() \
        .given(platform := a_platform_that_rolls_after(stale_readings=looks_at_the_old_process)) \
        .when(lambda: restart_service(DONT_CARE_SERVICE, platform, sleep=waits.take)) \
        .then(it_waited(waits, times=looks_at_the_old_process))


@pytest.mark.unit
def test_a_restart_that_never_takes_is_given_up_on_soon_where_the_platform_answers_at_once(
) -> None:
    # A paused deployment makes no new pod, and somebody is waiting to hear of it. A
    # new pod shows as soon as it is made, so a longer wait would find nothing more.
    soon = timedelta(minutes=2)
    a_clock = _AClock()

    Scenario() \
        .given(platform := a_platform_whose_process_never_changes(on=a_clock)) \
        .when(attempting(lambda: restart_service(DONT_CARE_SERVICE, platform,
                                                 sleep=a_clock.moves_on, now=a_clock))) \
        .then(all_of(
            an_error_was_raised(ServiceNotRestarted),
            _it_took_less_than(soon, a_clock)
        ))


@pytest.mark.unit
def test_a_restart_ends_before_its_client_stops_waiting_though_the_platform_answers_slowly(
) -> None:
    # Outlasted, the client hands a restart that is still being made to a person, and
    # the database then lets go of the run it is made for. How long a platform is waited
    # for is its adapter's figure, and the next one's may be more than Argo CD's ten
    # seconds.
    some_slow_answer = timedelta(seconds=15)
    the_client_waits = timedelta(
        seconds=as_handed(WriteMcpEndpoint)().write_mcp_answered_within_seconds)
    a_clock = _AClock()

    Scenario() \
        .given(platform := a_platform_whose_process_never_changes(
            answering_in=some_slow_answer, on=a_clock)) \
        .when(attempting(lambda: restart_service(DONT_CARE_SERVICE, platform,
                                                 sleep=a_clock.moves_on, now=a_clock))) \
        .then(all_of(
            an_error_was_raised(ServiceNotRestarted),
            _it_took_less_than(the_client_waits, a_clock)
        ))


@pytest.mark.unit
def test_the_pod_looked_at_is_the_one_belonging_to_the_service_restarted() -> None:
    # The whole reason the confirmation moved off the metrics. A restart
    # addressed at a dependency has to be confirmed against that dependency's
    # pod: asked about the shop instead, the reading never moves, and a restart
    # that landed perfectly well is reported as one that never happened.
    a_dependency_of_the_alerting_service = "kuki-pricing"
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: restart_service(
            a_dependency_of_the_alerting_service, platform, sleep=dont_care_sleep
        )) \
        .then(_every_look_was_at(a_dependency_of_the_alerting_service, platform))


@pytest.mark.unit
def test_a_restart_answers_with_the_process_that_came_up() -> None:
    # The whole reason this returns a value rather than an acknowledgement: a
    # restart that was accepted and never happened is indistinguishable, from
    # the symptoms alone, from one that happened and did not help.
    some_service = "kuki-service"
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: restart_service(some_service, platform, sleep=dont_care_sleep)) \
        .then(_the_process_that_came_up_is(some_service, THE_PROCESS_THAT_CAME_UP))


@pytest.mark.unit
def test_a_platform_that_refuses_the_action_is_not_reported_as_restarted() -> None:
    platform = a_platform()
    platform.restart.side_effect = DeploymentPlatformRefused("permission denied")

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(an_error_was_raised(ServiceNotRestarted))


@pytest.mark.unit
def test_an_unreachable_platform_is_not_reported_as_restarted() -> None:
    platform = a_platform()
    platform.restart.side_effect = DeploymentPlatformUnavailable("connection refused")

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(an_error_was_raised(ServiceNotRestarted))


@pytest.mark.unit
def test_a_service_still_served_by_the_same_process_is_not_reported_as_restarted() -> None:
    # The rollout that never completed, and the one failure this is really
    # guarding: the platform said yes, and nothing happened. Reported
    # optimistically it would have Mitigation read a leak still climbing as
    # evidence that restarting does not help.
    platform = a_platform_whose_process_never_changes()

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(an_error_was_raised(ServiceNotRestarted))


@pytest.mark.unit
def test_a_service_that_reported_no_process_before_is_taken_at_its_first_reading_after() -> None:
    # Nothing to see a change against, so there is no change to wait for. A
    # service that was reporting no start time at all is one whose first
    # reading after the action is the only answer available - waiting for that
    # reading to differ from nothing would wait for ever.
    platform = a_platform()
    platform.newest_pod_started_at.side_effect = [None, THE_PROCESS_THAT_CAME_UP]

    Scenario() \
        .given(platform) \
        .when(lambda: _restarting(platform)) \
        .then(all_of(
            _the_service_was_looked_at(times=2, platform=platform),
            _the_process_that_came_up_is(DONT_CARE_SERVICE, THE_PROCESS_THAT_CAME_UP)
        ))


@pytest.mark.unit
def test_a_service_that_cannot_be_read_after_the_action_is_not_reported_as_restarted() -> None:
    # Unconfirmed is not confirmed. The action may well have landed, but
    # nothing here saw it land, and every caller above this treats the answer
    # as evidence that it did.
    platform = a_platform_whose_reading_fails_after_the_action()

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(an_error_was_raised(ServiceNotRestarted))


@pytest.mark.unit
def test_a_look_that_failed_after_the_action_is_followed_by_the_next() -> None:
    # The platform took the restart, and one lost answer says nothing of whether it
    # landed. Given up on there, a restart that worked is reported as one that did not.
    platform = a_platform_whose_reading_fails_after_the_action(times=1)

    Scenario() \
        .given(platform) \
        .when(lambda: _restarting(platform)) \
        .then(all_of(
            _the_service_was_looked_at(times=3, platform=platform),
            _the_process_that_came_up_is(DONT_CARE_SERVICE, THE_PROCESS_THAT_CAME_UP)
        ))


@pytest.mark.unit
def test_a_service_that_stopped_being_readable_is_said_as_one_nobody_could_confirm() -> None:
    # Said as still served by the old process, it would claim a look nobody had.
    some_service = "kuki-service"
    platform = a_platform_whose_reading_fails_after_the_action()

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: restart_service(some_service, platform,
                                                 sleep=dont_care_sleep))) \
        .then(all_of(
            an_error_was_raised(ServiceNotRestarted),
            the_error_mentioned(f"could not confirm [{some_service}] restarted: "
                                f"connection refused")
        ))


@pytest.mark.unit
def test_looks_that_fail_one_after_another_are_logged_once(
    caplog: pytest.LogCaptureFixture
) -> None:
    some_service = "kuki-service"
    platform = a_platform_whose_reading_fails_after_the_action(times=3)

    Scenario() \
        .given(platform) \
        .when(lambda: restart_service(some_service, platform, sleep=dont_care_sleep)) \
        .then(one_record_was_logged(caplog, "write_mcp_server.restarting", logging.WARNING,
                                    "what is serving could not be read",
                                    values={"service": some_service},
                                    failure=DeploymentPlatformUnavailable))


@pytest.mark.unit
def test_a_platform_that_could_not_be_read_before_the_action_is_unreachable() -> None:
    # The first thing a restart does is ask what is serving, so on a platform
    # that is down this is where it finds out. Nothing has been asked for yet,
    # which is what makes the report honest.
    platform = a_platform()
    platform.newest_pod_started_at.side_effect = DeploymentPlatformUnavailable("connection refused")

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(all_of(
            _it_is_reported_as_an_unreachable_platform(),
            _no_restart_was_asked_for(platform)
        ))


@pytest.mark.unit
def test_a_platform_that_never_received_the_action_is_unreachable() -> None:
    platform = a_platform()
    platform.restart.side_effect = DeploymentPlatformUnavailable(
        "connection refused", known_not_applied=True
    )

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(all_of(
            _it_is_reported_as_an_unreachable_platform(),
            what_it_left_is_known(expected=True)
        ))


@pytest.mark.unit
def test_a_platform_that_refused_the_read_is_known_to_have_changed_nothing() -> None:
    # Nothing had been asked for, so however the read failed, nothing changed.
    platform = a_platform()
    platform.newest_pod_started_at.side_effect = DeploymentPlatformRefused("permission denied")

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(all_of(
            it_was_refused_as(ServiceNotRestarted),
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_restart_the_platform_rejected_is_known_to_have_changed_nothing() -> None:
    # Read and refused, so no pod was asked to roll.
    platform = a_platform()
    platform.restart.side_effect = DeploymentPlatformRefused(
        "permission denied", known_not_applied=True
    )

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_restart_whose_answer_was_lost_is_not_said_to_have_changed_nothing() -> None:
    # Pods may be rolling this second. Marked unreachable, the walk would judge
    # its next action against a service that may be coming back on its own.
    platform = a_platform()
    platform.restart.side_effect = DeploymentPlatformUnavailable(
        "timed out", known_not_applied=False
    )

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=False)
        ))


@pytest.mark.unit
def test_a_restart_that_could_not_be_confirmed_is_not_said_to_have_changed_nothing() -> None:
    # The platform took the action; whether a pod rolled is what nobody saw.
    platform = a_platform_whose_reading_fails_after_the_action()

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(what_it_left_is_known(expected=False))


@pytest.mark.unit
def test_a_platform_that_refused_the_action_is_not_reported_as_unreachable() -> None:
    # A credential this platform will not accept for this action. It is
    # answering, so the scale-out and the pin are still worth reaching for, and
    # what a person has to look at is this refusal rather than the platform.
    platform = a_platform()
    platform.restart.side_effect = DeploymentPlatformRefused("permission denied")

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(_it_is_not_reported_as_an_unreachable_platform())


@pytest.mark.unit
def test_a_restart_that_could_not_be_confirmed_is_not_reported_as_unreachable() -> None:
    # The restriction the kind carries. The platform took the action and then
    # stopped answering, so a restart may well be rolling right now - and a walk
    # told only that the platform is unavailable would pass over the remaining
    # actions believing the estate untouched.
    platform = a_platform_whose_reading_fails_after_the_action()

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(_it_is_not_reported_as_an_unreachable_platform())


@pytest.mark.unit
def test_a_process_that_never_changed_is_not_reported_as_unreachable() -> None:
    # The platform answered everything it was asked and the rollout did not
    # arrive. Nothing here is evidence about reachability, and reporting it as
    # such would take three other actions away over a restart that stalled.
    platform = a_platform_whose_process_never_changes()

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: _restarting(platform))) \
        .then(_it_is_not_reported_as_an_unreachable_platform())


@pytest.mark.unit
def test_a_restart_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # A change to production. The process it brought up is in the answer; the
    # log is where a person finds that it happened at all.
    some_service = "kuki-service"

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            platform := a_platform()
        ) \
        .when(lambda: restart_service(some_service, platform, sleep=dont_care_sleep)) \
        .then(
            one_record_was_logged(caplog, "write_mcp_server.restarting", logging.INFO,
                                  "service restarted",
                                  values={"service": some_service})
        )


@pytest.mark.unit
def test_a_restart_never_confirmed_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The platform said yes and nothing rolled. Pods may still be on their
    # way, and nothing in Argus will look again.
    some_service = "kuki-service"
    a_clock = _AClock()

    Scenario() \
        .given(
            platform := a_platform_whose_process_never_changes()
        ) \
        .when(
            attempting(lambda: restart_service(some_service, platform, sleep=a_clock.moves_on,
                                               now=a_clock))
        ) \
        .then(
            one_record_was_logged(caplog, "write_mcp_server.restarting", logging.WARNING,
                                  "restart not confirmed in time",
                                  values={"service": some_service})
        )


def _restarting(platform: Any) -> RestartedService:
    clock = _AClock()

    return restart_service(DONT_CARE_SERVICE, platform, sleep=clock.moves_on, now=clock)


class _AClock:
    """A stopwatch that only what a case says takes time moves on: a wait handed
    `moves_on` as its sleep, or a platform's answer."""

    def __init__(self) -> None:
        self._reads = 0.0

    def __call__(self) -> float:
        return self._reads

    def moves_on(self, seconds: float) -> None:
        self._reads += seconds


def a_platform() -> Any:
    """A platform that accepts the action, serving a process that then rolls."""
    platform = create_autospec(DeploymentPlatformWrites, instance=True)
    platform.newest_pod_started_at.side_effect = [
        THE_PROCESS_THAT_WAS_SERVING, THE_PROCESS_THAT_CAME_UP
    ]

    return platform


def a_platform_that_rolls_after(stale_readings: int) -> Any:
    """A rollout that takes a few looks to arrive, as every real one does."""
    platform = a_platform()
    platform.newest_pod_started_at.side_effect = (
        [THE_PROCESS_THAT_WAS_SERVING] * (stale_readings + 1)
        + [THE_PROCESS_THAT_CAME_UP]
    )

    return platform


def a_platform_whose_process_never_changes(*, answering_in: timedelta = timedelta(0),
                                           on: _AClock | None = None) -> Any:
    """A platform that accepts the action and rolls nothing, each of its answers taking
    `answering_in` of the clock `on`."""
    clock = on or _AClock()

    def took_the_action(dont_care_service: str) -> None:
        clock.moves_on(answering_in.total_seconds())

    def still_the_same_process(dont_care_service: str) -> float:
        clock.moves_on(answering_in.total_seconds())

        return THE_PROCESS_THAT_WAS_SERVING

    platform = a_platform()
    platform.restart.side_effect = took_the_action
    platform.newest_pod_started_at.side_effect = still_the_same_process

    return platform


def a_platform_whose_reading_fails_after_the_action(times: int | None = None) -> Any:
    """A platform that takes the action and then fails `times` looks in a row - every one,
    where nobody says how many - before the process that came up is read."""
    lost = DeploymentPlatformUnavailable("connection refused")
    platform = a_platform()
    platform.newest_pod_started_at.side_effect = chain(
        [THE_PROCESS_THAT_WAS_SERVING],
        repeat(lost) if times is None else repeat(lost, times),
        [THE_PROCESS_THAT_CAME_UP]
    )

    return platform


def _it_is_reported_as_an_unreachable_platform() -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ServiceNotRestarted):
            raise AssertionError(
                f"Expected the restart to be refused, and what was raised was "
                f"{raised!r}."
            )

        if raised.refusal.kind is not ChangeRefusalKind.PLATFORM_UNREACHABLE:
            raise AssertionError(
                f"Expected the refusal to report a platform that could not be "
                f"reached, and it was [{raised.refusal.kind}]: [{raised}]."
            )

        return True

    return assertion


def _it_is_not_reported_as_an_unreachable_platform() -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ServiceNotRestarted):
            raise AssertionError(
                f"Expected the restart to be refused, and what was raised was "
                f"{raised!r}."
            )

        if raised.refusal.kind is ChangeRefusalKind.PLATFORM_UNREACHABLE:
            raise AssertionError(
                f"Expected the refusal to be reported as this action's own, and "
                f"it reported a platform that could not be reached: [{raised}]."
            )

        return True

    return assertion


def _it_took_less_than(bound: timedelta, clock: _AClock) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        took = timedelta(seconds=clock())

        if took >= bound:
            raise AssertionError(f"Expected the restart to end within [{bound}], and it took "
                                 f"[{took}].")

        return True

    return assertion


def _the_restart_was_asked_of(service: str, platform: Any) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        asked = [call.args for call in platform.restart.call_args_list]

        if asked != [(service,)]:
            raise AssertionError(
                f"Expected one restart of [{service}], and the platform was "
                f"asked {asked}."
            )

        return True

    return assertion


def _no_restart_was_asked_for(platform: Any) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if platform.restart.called:
            raise AssertionError(
                f"Expected no restart to be asked for, and the platform was asked "
                f"{platform.restart.call_args_list}."
            )

        return True

    return assertion


def _it_was_asked_in_order(platform: Any, *expected: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        asked = [name for name, _args, _kwargs in platform.method_calls]

        if asked != list(expected):
            raise AssertionError(
                f"Expected the platform to be asked {list(expected)} in that "
                f"order, and it was asked {asked}."
            )

        return True

    return assertion


def _the_service_was_looked_at(times: int, platform: Any) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        looks = platform.newest_pod_started_at.call_count

        if looks != times:
            raise AssertionError(
                f"Expected the service to be looked at {times} times, "
                f"and it was looked at {looks}."
            )

        return True

    return assertion


def _every_look_was_at(expected: str, platform: Any) -> Assertion[object]:
    """Every reading taken about the service being restarted, not only the last.

    The look before the action is the one that matters most: it is what the
    reading afterwards is compared against, and a pair of readings taken about
    two different applications would report a restart whenever either of them
    happened to roll.
    """
    def assertion(dont_care_result: object) -> bool:
        looked_at = [
            call.args[0] for call in platform.newest_pod_started_at.call_args_list
        ]

        if set(looked_at) != {expected}:
            raise AssertionError(
                f"Expected every look to be at [{expected}], and they were at "
                f"{looked_at}."
            )

        return True

    return assertion


def _the_process_that_came_up_is(service: str,
                                 started_at: float) -> Assertion[RestartedService]:
    def assertion(restarted: RestartedService) -> bool:
        expected = RestartedService(service=service, process_start_time_seconds=started_at)

        if restarted != expected:
            raise AssertionError(
                f"Expected the restart to answer with {expected}, "
                f"and it answered with {restarted}."
            )

        return True

    return assertion
