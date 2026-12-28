"""The windows Mitigation reads its histories over, and what it may be set to.

The two histories a round reads - the flags' and the deployments' - are each
asked for over a window of their own, worked out here, and each leaves a receipt.

What a deployment may set Mitigation's settings to is here too, since they are
declared in the module under test. Each bound is asked from both sides: a value
beyond it is refused, and the value at its edge - the bound itself where the
bound admits it, the nearest value inside it where it does not - is kept as it
was given.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, create_autospec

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
    nothing_was_collected,
    raising,
    the_answer_was,
    the_error_mentioned,
    the_same_error_reached_the_caller,
)
from core import to_iso
from core.replay import CallType, Replay, ReplayEntry
from evidence_contract import ChangeEvent, FlagChange, FlagHistory
from mitigation.tools import (
    DeploymentsBetween,
    FlagChangesSince,
    MitigationSettings,
    fetch_recent_deployments,
    fetch_recent_flag_changes,
)
from pydantic import ValidationError

from mitigation_test.framework.builders import a_deployment, receipts_nobody_reads

SOME_FLAG = "kukibuki"
THE_MOMENT_IT_WAS_CLAIMED = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)

# The tiers' names for the two histories a round reads its window from - the
# write tier's flag history and the read tier's deploy history.
FLAG_HISTORY_TOOL = "get_recent_flag_changes"
DEPLOY_HISTORY_TOOL = "get_change_events"

SOME_INCIDENT_ID = "3f9b2c71-8e4d-4a06-b5c2-d17e9a0f6b38"
SOME_APPLICATION = "io-shop"


@pytest.mark.unit
def test_the_window_asked_for_reaches_back_one_lookback_from_now() -> None:
    # The window is decided here rather than by the caller, so that proposing
    # an action stays free of both configuration and I/O.
    some_lookback = timedelta(minutes=30)
    some_moment = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)

    Scenario() \
        .given(
            fetch := _a_provider_reporting()
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_mitigation_settings(lookback=some_lookback),
                fetch=fetch,
                now=lambda: some_moment,
                onset=None,
                replay=receipts_nobody_reads()
            )
        ) \
        .then(
            _it_asked_from(fetch, to_iso(some_moment - some_lookback))
        )


@pytest.mark.unit
def test_the_window_ends_at_an_onset_the_alert_stated() -> None:
    # A lookback measured back from now asks what somebody *just* changed, which
    # is the right question for an incident happening now and the wrong one for
    # an incident found by a check that runs weekly. There the flag moved a week
    # ago, a window ending now does not reach it, and Mitigation proposes
    # nothing - so the incident escalates with no action to recommend, which is
    # the one outcome this kind of incident must not produce.
    #
    # Anchored rather than widened. The sixty minutes is short on purpose: a
    # wide window makes "two flags changed, so no action" the common case.
    some_lookback = timedelta(minutes=30)
    a_week_earlier = THE_MOMENT_IT_WAS_CLAIMED - timedelta(days=7)

    Scenario() \
        .given(
            fetch := _a_provider_reporting()
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_mitigation_settings(lookback=some_lookback),
                fetch=fetch,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=a_week_earlier,
                replay=receipts_nobody_reads()
            )
        ) \
        .then(
            _it_asked_from(fetch, to_iso(a_week_earlier - some_lookback))
        )


@pytest.mark.unit
def test_a_change_made_after_the_onset_is_not_in_the_window() -> None:
    # The provider is asked from a moment and answers to the present, so a
    # window anchored a week back carries a week of changes unless something
    # closes it. A change made after the incident began did not cause it -
    # the rule the Investigator's own default window already applies.
    an_onset = THE_MOMENT_IT_WAS_CLAIMED - timedelta(days=7)
    the_one_that_moved_at_the_onset = _a_change_at(an_onset - timedelta(minutes=2))

    Scenario() \
        .given(
            fetch := _a_provider_reporting(
                the_one_that_moved_at_the_onset,
                _a_change_at(an_onset + timedelta(days=3))
            )
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_mitigation_settings(),
                fetch=fetch,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=an_onset,
                replay=receipts_nobody_reads()
            ).changes
        ) \
        .then(
            _it_returned_only(the_one_that_moved_at_the_onset)
        )


@pytest.mark.unit
def test_a_change_inside_the_onset_s_minute_is_in_the_window() -> None:
    # The onset is dated to its minute, and a flag switched on a few seconds
    # into the minute it broke began it. Ended at the minute's start, the window
    # would drop a flag the Investigator blames, leaving Mitigation nothing to revert.
    an_onset = THE_MOMENT_IT_WAS_CLAIMED - timedelta(days=7)
    the_one_that_moved_inside_its_minute = _a_change_at(an_onset + timedelta(seconds=5))

    Scenario() \
        .given(
            fetch := _a_provider_reporting(the_one_that_moved_inside_its_minute)
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_mitigation_settings(),
                fetch=fetch,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=an_onset,
                replay=receipts_nobody_reads()
            ).changes
        ) \
        .then(
            _it_returned_only(the_one_that_moved_inside_its_minute)
        )


@pytest.mark.unit
def test_changes_argus_made_itself_are_left_out() -> None:
    # Once Argus can act more than once on an incident its own revert lands in
    # this window, and a window carrying it turns the unambiguous case - one
    # flag changed, so that is the one to revert - into two, and refuses.
    somebody_elses = _a_change(made_by_argus=False)

    Scenario() \
        .given(
            fetch := _a_provider_reporting(
                _a_change(made_by_argus=True), somebody_elses
            )
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_mitigation_settings(),
                fetch=fetch,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=receipts_nobody_reads()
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
                _some_mitigation_settings(),
                fetch=fetch,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=receipts_nobody_reads()
            ).changes
        ) \
        .then(
            _it_returned_only(a_change_nobody_can_attribute)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("onset", "since", "until"), [
    (None, THE_MOMENT_IT_WAS_CLAIMED - timedelta(minutes=30), THE_MOMENT_IT_WAS_CLAIMED),
    (datetime(2026, 8, 28, 22, 15, tzinfo=UTC), datetime(2026, 8, 28, 21, 45, tzinfo=UTC),
     datetime(2026, 8, 28, 22, 16, tzinfo=UTC))
], ids=["ending-now", "ending-with-a-stated-onset-s-minute"])
def test_the_history_says_the_window_it_was_read_over(onset: datetime | None,
                                                      since: datetime,
                                                      until: datetime) -> None:
    # What the walk says it read: none changed over these minutes, rather than
    # "lately", which has no span. Ending where the filter ended it, so the
    # window said is the one the changes were kept from.
    Scenario() \
        .given(
            fetch := _a_provider_reporting()
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_mitigation_settings(lookback=timedelta(minutes=30)),
                fetch=fetch,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=onset,
                replay=receipts_nobody_reads()
            )
        ) \
        .then(
            the_answer_was(FlagHistory(changes=[], since=since, until=until))
        )


@pytest.mark.unit
def test_the_deploy_history_is_asked_for_the_lookback_before_a_stated_onset() -> None:
    # The window the flag history is asked for, and for the same reason: a
    # change a weekly check dated landed a week before the alert, and a window
    # ending now reaches nothing that old.
    some_lookback = timedelta(minutes=30)
    a_week_earlier = THE_MOMENT_IT_WAS_CLAIMED - timedelta(days=7)

    Scenario() \
        .given(
            fetch := _a_deploy_history_reporting()
        ) \
        .when(
            lambda: fetch_recent_deployments(
                _some_mitigation_settings(lookback=some_lookback),
                fetch=fetch,
                service=SOME_APPLICATION,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=a_week_earlier,
                replay=receipts_nobody_reads()
            )
        ) \
        .then(
            _it_asked_for_the_window(
                fetch, SOME_APPLICATION, a_week_earlier - some_lookback,
                a_week_earlier + timedelta(minutes=1)
            )
        )


@pytest.mark.unit
def test_the_deploy_history_window_ends_now_where_no_onset_was_stated() -> None:
    some_lookback = timedelta(minutes=30)

    Scenario() \
        .given(
            fetch := _a_deploy_history_reporting()
        ) \
        .when(
            lambda: fetch_recent_deployments(
                _some_mitigation_settings(lookback=some_lookback),
                fetch=fetch,
                service=SOME_APPLICATION,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=receipts_nobody_reads()
            )
        ) \
        .then(
            _it_asked_for_the_window(
                fetch,
                SOME_APPLICATION,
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
                _some_mitigation_settings(),
                fetch=fetch,
                service=SOME_APPLICATION,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=receipts_nobody_reads()
            )
        ) \
        .then(
            _it_returned_the_deployments(the_deployment)
        )


@pytest.mark.unit
def test_the_deploy_history_is_asked_to_leave_out_argus_s_own_deployments() -> None:
    # Argus's own flag reverts are left out, and for the same reason: where no
    # onset was stated the window ends now, so a round after Argus rolled back
    # would read its rollback as the newest deployment - and propose rolling
    # that back. Which deployments are Argus's is the platform adapter's to say,
    # so the history is asked to leave them out rather than told Argus's name.
    Scenario() \
        .given(
            fetch := _a_deploy_history_reporting()
        ) \
        .when(
            lambda: fetch_recent_deployments(
                _some_mitigation_settings(),
                fetch=fetch,
                service=SOME_APPLICATION,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=receipts_nobody_reads()
            )
        ) \
        .then(
            _it_asked_for_others_deployments_alone(fetch)
        )


# ---- receipts (spec §4 principle 6) ----


@pytest.mark.unit
def test_the_flag_history_read_leaves_a_receipt_under_the_write_tier_s_name() -> None:
    # What the round read its window from is a call out of the process, and a
    # later reader of the incident has to find what the provider answered
    # without asking it again. Filed for the tier's call, not for this function:
    # the window and the filter are this side's arithmetic over that answer.
    some_lookback = timedelta(minutes=30)
    somebody_elses = _a_change(made_by_argus=False)
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            fetch := _a_provider_reporting(somebody_elses)
        ) \
        .when(
            lambda: fetch_recent_flag_changes(
                _some_mitigation_settings(lookback=some_lookback),
                fetch=fetch,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=Replay(SOME_INCIDENT_ID, receipts.take)
            )
        ) \
        .then(
            _one_receipt(receipts,
                         tool=FLAG_HISTORY_TOOL,
                         arguments={"since": to_iso(THE_MOMENT_IT_WAS_CLAIMED - some_lookback)},
                         answer=[somebody_elses.model_dump(mode="json")])
        )


@pytest.mark.unit
def test_the_deploy_history_read_leaves_a_receipt_under_the_read_tier_s_name() -> None:
    some_lookback = timedelta(minutes=30)
    the_deployment = a_deployment()
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            fetch := _a_deploy_history_reporting(the_deployment)
        ) \
        .when(
            lambda: fetch_recent_deployments(
                _some_mitigation_settings(lookback=some_lookback),
                fetch=fetch,
                service=SOME_APPLICATION,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=Replay(SOME_INCIDENT_ID, receipts.take)
            )
        ) \
        .then(
            _one_receipt(receipts,
                         tool=DEPLOY_HISTORY_TOOL,
                         arguments={
                             "service": SOME_APPLICATION,
                             "window_start": to_iso(THE_MOMENT_IT_WAS_CLAIMED - some_lookback),
                             "window_end": to_iso(THE_MOMENT_IT_WAS_CLAIMED),
                             "excluding_argus_s_own": True
                         },
                         answer=[the_deployment.model_dump(mode="json")])
        )


@pytest.mark.unit
def test_a_flag_history_that_could_not_be_read_leaves_no_receipt() -> None:
    # Nothing came back, so there is nothing to keep: a receipt of an answer
    # nobody gave would read as one in the log.
    the_provider_s_refusal = RuntimeError("the flag provider could not be reached")
    receipts: Kept[ReplayEntry] = Kept()
    fetch = _a_provider_reporting()

    Scenario() \
        .given(
            calling(raising(fetch, the_provider_s_refusal))
        ) \
        .when(
            attempting(lambda: fetch_recent_flag_changes(
                _some_mitigation_settings(),
                fetch=fetch,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=Replay(SOME_INCIDENT_ID, receipts.take)
            ))
        ) \
        .then(all_of(
            the_same_error_reached_the_caller(the_provider_s_refusal),
            nothing_was_collected(receipts)
        ))


@pytest.mark.unit
def test_a_deploy_history_that_could_not_be_read_leaves_no_receipt() -> None:
    the_platform_s_refusal = RuntimeError("the deployment platform could not be reached")
    receipts: Kept[ReplayEntry] = Kept()
    fetch = _a_deploy_history_reporting()

    Scenario() \
        .given(
            calling(raising(fetch, the_platform_s_refusal))
        ) \
        .when(
            attempting(lambda: fetch_recent_deployments(
                _some_mitigation_settings(),
                fetch=fetch,
                service=SOME_APPLICATION,
                now=lambda: THE_MOMENT_IT_WAS_CLAIMED,
                onset=None,
                replay=Replay(SOME_INCIDENT_ID, receipts.take)
            ))
        ) \
        .then(all_of(
            the_same_error_reached_the_caller(the_platform_s_refusal),
            nothing_was_collected(receipts)
        ))


def _one_receipt(receipts: Kept[ReplayEntry], *, tool: str,
                 arguments: dict[str, object], answer: object) -> Assertion[object]:
    """That exactly one receipt was kept: a tool call against this incident,
    filed under `tool` with `arguments`, carrying `answer` as JSON."""
    def assertion(dont_care_result: object) -> bool:
        kept = receipts.only()
        wanted = (SOME_INCIDENT_ID, CallType.MCP, tool, {"arguments": arguments},
                  {"answer": answer})
        got = (kept.incident_id, kept.call_type, kept.target, kept.request, kept.response)

        if got != wanted:
            raise AssertionError(f"Expected the receipt {wanted}, got {got}.")

        return True

    return assertion


def _it_asked_from(fetch: MagicMock, moment: str) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        if fetch.call_args.kwargs != {"since": moment}:
            raise AssertionError(
                f"Expected the provider to be asked from [{moment}], "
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
        occurred_at=to_iso(THE_MOMENT_IT_WAS_CLAIMED), actor=dont_care_actor,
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
        flag=SOME_FLAG, enabled=True, occurred_at=to_iso(moment), actor="some-human",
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


def _some_mitigation_settings(
    lookback: timedelta = timedelta(minutes=30)
) -> MitigationSettings:
    """How Mitigation behaves, as this suite sets it.

    The lookback is what these tests are about - how far back the window
    reaches. Whose a change was is not here: the adapter that read it says so
    on the change. The wait is never reached here, since nothing in this file
    takes an action, and neither is the cap - nothing here proposes a second
    attempt on anything.
    """
    a_wait_nothing_here_reaches = 180.0

    return as_handed(MitigationSettings)(
        mitigation_change_lookback_minutes=int(lookback.total_seconds() // 60),
        mitigation_verification_timeout_seconds=a_wait_nothing_here_reaches,
        metrics_reporting_lag_minutes=0,
        mitigation_attempts_per_subject=1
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
            "window_start": to_iso(starting),
            "window_end": to_iso(ending)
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


# Each bound as `MitigationSettings` declares it, mirrored rather than read off
# the field: where the line is drawn is the claim.
THE_LOOKBACK_FLOOR = 0  # mitigation_change_lookback_minutes: gt
THE_VERIFICATION_TIMEOUT_FLOOR = 0.0  # mitigation_verification_timeout_seconds: gt
THE_ATTEMPTS_FLOOR = 0  # mitigation_attempts_per_subject: gt
THE_REPORTING_LAG_FLOOR = 0  # metrics_reporting_lag_minutes: ge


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
                 id="no-attempts-per-subject"),
    # A source reporting a minute before it ends reports one that has not
    # happened.
    pytest.param("metrics_reporting_lag_minutes", THE_REPORTING_LAG_FLOOR - 1,
                 id="a-lag-below-nothing")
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
                 id="one-attempt-per-subject"),
    # No lag: a source that reports the minute in progress, as the Target
    # Environment's stand-in does.
    pytest.param("metrics_reporting_lag_minutes", THE_REPORTING_LAG_FLOOR,
                 id="no-lag")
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
