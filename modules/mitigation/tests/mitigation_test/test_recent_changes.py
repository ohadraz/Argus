"""The windows Mitigation reads its histories over.

The two histories a round reads - the flags' and the deployments' - are asked for over
one window, worked out here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    as_handed,
    attempting,
    calling,
    raising,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from evidence_contract import ChangeEvent, EvidenceWindows, FlagChange, FlagHistory, Window
from mitigation.recent_changes import (
    DeploymentsBetween,
    FlagChangesSince,
    fetch_recent_deployments,
    fetch_recent_flag_changes,
)

from mitigation_test.framework.builders import a_deployment

SOME_FLAG = "kukibuki"
SOME_SERVICE = "kuki-service"
THE_MOMENT_IT_WAS_CLAIMED = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)

SOME_OTHER_SERVICE = "io-shop"


@pytest.mark.unit
def test_the_service_s_history_is_asked_for_one_lookback_back_from_now() -> None:
    # The window is decided here rather than by the caller, so that proposing
    # an action stays free of both configuration and I/O. The service is the
    # caller's: a flag of another's in the answer is one reverted for nothing.
    some_lookback = timedelta(hours=4)
    some_moment = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)

    Scenario() \
        .given(
            fetch := _a_provider_reporting()
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_windows(lookback=some_lookback),
                fetch=fetch,
                service=SOME_SERVICE,
                now=lambda: some_moment,
                onset=None
            )
        ) \
        .then(
            _it_asked_from(fetch, some_moment - some_lookback)
        )


@pytest.mark.unit
def test_the_lookback_is_counted_back_from_the_onset() -> None:
    # Counted back from now it reaches no change of an incident a weekly check found, or of
    # one worked on hours after it began: the flag that began it moved before that. There
    # Mitigation would propose nothing about a flag that is still on.
    some_lookback = timedelta(hours=4)
    a_week_earlier = THE_MOMENT_IT_WAS_CLAIMED - timedelta(days=7)

    Scenario() \
        .given(
            fetch := _a_provider_reporting()
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_windows(lookback=some_lookback),
                fetch=fetch,
                service=SOME_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=a_week_earlier
            )
        ) \
        .then(
            _it_asked_from(fetch, a_week_earlier - some_lookback)
        )


@pytest.mark.unit
def test_a_change_made_since_the_onset_is_in_the_window() -> None:
    # It did not begin the incident, and it says whether the change that did still
    # stands: left out, a flag a person has put back is switched on again.
    an_onset = THE_MOMENT_IT_WAS_CLAIMED - timedelta(minutes=10)
    the_one_it_began_with = _a_change_at(an_onset - timedelta(hours=5))
    the_one_made_since = _a_change_at(an_onset + timedelta(minutes=8))

    Scenario() \
        .given(
            fetch := _a_provider_reporting(the_one_it_began_with, the_one_made_since)
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_windows(),
                fetch=fetch,
                service=SOME_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=an_onset
            ).changes
        ) \
        .then(
            _it_returned_only(the_one_it_began_with, the_one_made_since)
        )


@pytest.mark.unit
def test_changes_argus_made_itself_are_left_out() -> None:
    # Once Argus can act more than once on an incident its own revert lands in
    # this window, and read as somebody's it would say that the flag was put back.
    somebody_elses = _a_change(made_by_argus=False)

    Scenario() \
        .given(
            fetch := _a_provider_reporting(
                _a_change(made_by_argus=True), somebody_elses
            )
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_windows(),
                fetch=fetch,
                service=SOME_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None
            ).changes
        ) \
        .then(
            _it_returned_only(somebody_elses)
        )


@pytest.mark.unit
def test_a_change_nobody_can_say_was_argus_own_is_kept() -> None:
    # Where Argus and its operators share one credential the provider cannot
    # tell whose a change was. Dropping it would act on a guess, and the costly
    # mistake is discarding a human's change - the real evidence.
    a_change_nobody_can_attribute = _a_change(made_by_argus=None)

    Scenario() \
        .given(
            fetch := _a_provider_reporting(a_change_nobody_can_attribute)
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_windows(),
                fetch=fetch,
                service=SOME_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None
            ).changes
        ) \
        .then(
            _it_returned_only(a_change_nobody_can_attribute)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("onset", "since"), [
    (None, THE_MOMENT_IT_WAS_CLAIMED - timedelta(hours=4)),
    (datetime(2026, 8, 28, 22, 15, tzinfo=UTC), datetime(2026, 8, 28, 18, 15, tzinfo=UTC))
], ids=["no-minute-dates-the-incident", "counted-back-from-the-onset"])
def test_the_history_says_the_window_it_was_read_over(onset: datetime | None,
                                                      since: datetime) -> None:
    # What the walk says it read: none changed over these minutes, rather than
    # "lately", which has no span. The window said is the one the changes were kept from.
    Scenario() \
        .given(
            fetch := _a_provider_reporting()
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_windows(lookback=timedelta(hours=4)),
                fetch=fetch,
                service=SOME_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=onset
            )
        ) \
        .then(
            the_answer_was(FlagHistory(changes=[], since=since,
                                       until=THE_MOMENT_IT_WAS_CLAIMED))
        )


@pytest.mark.unit
def test_the_deploy_history_is_asked_from_the_lookback_before_the_onset_to_now() -> None:
    # The window the flag history is asked for, and for the same reasons: which of the
    # two is undone must not turn on which of them reached further.
    some_lookback = timedelta(hours=4)
    a_week_earlier = THE_MOMENT_IT_WAS_CLAIMED - timedelta(days=7)

    Scenario() \
        .given(
            fetch := _a_deploy_history_reporting()
        ) \
        .when(
            lambda: fetch_recent_deployments(
                _some_windows(lookback=some_lookback),
                fetch=fetch,
                service=SOME_OTHER_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=a_week_earlier
            )
        ) \
        .then(
            _it_asked_for_the_window(
                fetch, SOME_OTHER_SERVICE, a_week_earlier - some_lookback,
                THE_MOMENT_IT_WAS_CLAIMED
            )
        )


@pytest.mark.unit
def test_the_deploy_history_is_asked_back_from_now_where_no_minute_dates_the_incident() -> None:
    some_lookback = timedelta(hours=4)

    Scenario() \
        .given(
            fetch := _a_deploy_history_reporting()
        ) \
        .when(
            lambda: fetch_recent_deployments(
                _some_windows(lookback=some_lookback),
                fetch=fetch,
                service=SOME_OTHER_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None
            )
        ) \
        .then(
            _it_asked_for_the_window(
                fetch,
                SOME_OTHER_SERVICE,
                THE_MOMENT_IT_WAS_CLAIMED - some_lookback,
                THE_MOMENT_IT_WAS_CLAIMED
            )
        )


@pytest.mark.unit
def test_the_deployments_the_history_reported_are_what_comes_back() -> None:
    the_deployment = a_deployment()

    Scenario() \
        .given(
            fetch := _a_deploy_history_reporting(the_deployment)
        ) \
        .when(
            lambda: fetch_recent_deployments(
                _some_windows(),
                fetch=fetch,
                service=SOME_OTHER_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None
            )
        ) \
        .then(
            _it_returned_the_deployments(the_deployment)
        )


@pytest.mark.unit
def test_the_deploy_history_is_asked_to_leave_out_argus_s_own_deployments() -> None:
    # Argus's own flag reverts are left out, and for the same reason: the window
    # ends now, so a round after Argus rolled back would read its rollback as the
    # newest deployment. Which deployments are Argus's is the platform adapter's to say,
    # so the history is asked to leave them out rather than told Argus's name.
    Scenario() \
        .given(
            fetch := _a_deploy_history_reporting()
        ) \
        .when(
            lambda: fetch_recent_deployments(
                _some_windows(),
                fetch=fetch,
                service=SOME_OTHER_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None
            )
        ) \
        .then(
            _it_asked_for_others_deployments_alone(fetch)
        )


@pytest.mark.unit
def test_a_flag_history_that_could_not_be_read_is_never_an_empty_one() -> None:
    # The walk tells a history nobody could read from one with no change in it by
    # the error alone.
    the_provider_s_refusal = RuntimeError("the flag provider could not be reached")
    fetch = _a_provider_reporting()

    Scenario() \
        .given(
            calling(raising(fetch, the_provider_s_refusal))
        ) \
        .when(
            attempting(lambda: fetch_recent_flag_changes(
                _some_windows(),
                fetch=fetch,
                service=SOME_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None
            ))
        ) \
        .then(
            the_same_error_reached_the_caller(the_provider_s_refusal)
        )


@pytest.mark.unit
def test_a_deploy_history_that_could_not_be_read_is_never_an_empty_one() -> None:
    the_platform_s_refusal = RuntimeError("the deployment platform could not be reached")
    fetch = _a_deploy_history_reporting()

    Scenario() \
        .given(
            calling(raising(fetch, the_platform_s_refusal))
        ) \
        .when(
            attempting(lambda: fetch_recent_deployments(
                _some_windows(),
                fetch=fetch,
                service=SOME_OTHER_SERVICE,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None
            ))
        ) \
        .then(
            the_same_error_reached_the_caller(the_platform_s_refusal)
        )


def _it_asked_from(fetch: MagicMock, moment: datetime) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        if fetch.call_args.kwargs != {"service": SOME_SERVICE, "since": moment}:
            raise AssertionError(
                f"Expected the provider to be asked for [{SOME_SERVICE}] from [{moment}], "
                f"got {fetch.call_args.kwargs}."
            )

        return True

    return assertion


def _a_change(*, made_by_argus: bool | None) -> FlagChange:
    """A change whose only interesting property is whether the provider's
    adapter said Argus made it. The actor it was read off is the adapter's
    business, and nothing here reads it."""
    dont_care_actor = "dont-care-actor"

    return FlagChange(
        flag=SOME_FLAG, enabled=True,
        occurred_at=THE_MOMENT_IT_WAS_CLAIMED, actor=dont_care_actor,
        made_by_argus=made_by_argus
    )


def _a_change_at(moment: datetime) -> FlagChange:
    """A change by somebody other than Argus, at a moment that matters.

    Separate from `_a_change` because the two tests care about different
    halves of the same record: that one is about who moved the flag, this is
    about when - and a builder taking both would make every call site state a
    fact it does not care about.
    """
    return FlagChange(
        flag=SOME_FLAG, enabled=True, occurred_at=moment, actor="some-human",
        made_by_argus=False
    )


def _a_provider_reporting(*changes: FlagChange) -> MagicMock:
    fetch: MagicMock = create_autospec(FlagChangesSince)
    fetch.return_value = list(changes)

    return fetch


def _it_returned_only(*expected: FlagChange) -> Assertion[list[FlagChange]]:
    def assertion(changes: list[FlagChange]) -> bool:
        if tuple(changes) != expected:
            raise AssertionError(
                f"Expected the window to carry {expected}, got {tuple(changes)}."
            )

        return True

    return assertion


def _some_windows(lookback: timedelta = timedelta(hours=4)) -> EvidenceWindows:
    """The windows evidence is read over, of which this file reads the lookback alone:
    how far back a change is looked for, wider than the widest log window as every
    deployment's is."""
    return as_handed(EvidenceWindows)(
        change_lookback_minutes=int(lookback.total_seconds() // 60)
    )


def _a_deploy_history_reporting(*deployments: ChangeEvent) -> MagicMock:
    fetch: MagicMock = create_autospec(DeploymentsBetween)
    fetch.return_value = list(deployments)

    return fetch


def _it_asked_for_the_window(fetch: MagicMock,
                             service: str,
                             starting: datetime,
                             ending: datetime) -> Assertion[list[ChangeEvent]]:
    def assertion(dont_care_deployments: list[ChangeEvent]) -> bool:
        expected = {
            "service": service,
            "window": Window(start=starting, end=ending)
        }
        asked = {name: value for name, value in fetch.call_args.kwargs.items()
                 if name in expected}

        if asked != expected:
            raise AssertionError(
                f"Expected the deploy history to be asked for {expected}, "
                f"got {fetch.call_args.kwargs}."
            )

        return True

    return assertion


def _it_asked_for_others_deployments_alone(fetch: MagicMock) -> Assertion[list[ChangeEvent]]:
    def assertion(dont_care_deployments: list[ChangeEvent]) -> bool:
        if fetch.call_args.kwargs.get("excluding_argus_s_own") is not True:
            raise AssertionError(
                f"Expected the deploy history to be asked to leave Argus's own "
                f"deployments out, got {fetch.call_args.kwargs}."
            )

        return True

    return assertion


def _it_returned_the_deployments(
    *expected: ChangeEvent
) -> Assertion[list[ChangeEvent]]:
    def assertion(deployments: list[ChangeEvent]) -> bool:
        if tuple(deployments) != expected:
            raise AssertionError(
                f"Expected the deployments {expected}, got {tuple(deployments)}."
            )

        return True

    return assertion
