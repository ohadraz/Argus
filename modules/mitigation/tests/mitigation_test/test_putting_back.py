"""A refuted change's put-back is waited for before anything is tried after it.

What an attempt answers with around the wait, live or resumed. The looks themselves are
`test_arriving.py`'s, and when each kind's put-back is in force
`kinds/test_choosing.py`'s.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from typing import Final, cast
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import sleep_on_the_clock, utc_now
from core.models import Alert
from incident_events import Publisher
from investigation_contract import Evidence, FailureMode, Hypothesis
from mitigation import (
    AttemptAnswer,
    AttemptFor,
    AttemptLedger,
    Attempts,
    Course,
    HandedOver,
    Reached,
    Resuming,
    ports,
)
from mitigation.arriving import Arrival, PutBackArrivalFor
from mitigation.autonomy import admit
from mitigation_contract import (
    ActionProgress,
    AlreadyClaimed,
    Claimed,
    ClaimedAction,
    FlagUndo,
    Outcome,
    RevertFeatureFlag,
    Undone,
    Verdict,
)

from mitigation_test.framework.assertions import happened_in_order, was_asked
from mitigation_test.framework.builders import (
    AClockSleptOn,
    an_arrival_answering,
)

NOW: Final = datetime(2026, 11, 25, 11, 45, tzinfo=UTC)
# Any whole number of looks.
THE_TIME_ALLOWED: Final = timedelta(seconds=30)
SOME_FLAG: Final = "monthly-spend-feature"
SOME_SERVICE: Final = "io-shop"
A_FLAG_PUT_BACK: Final = FlagUndo(flag=SOME_FLAG, was_enabled=True)
SOME_FINDING: Final = "the service was still at the incident's level"

THE_PLATFORM_STOPPED: Final = (
    "the change did not help and was put back, but the platform stopped applying the "
    "put-back before it reached the service - so nothing tried next could be judged"
)
THE_TIME_RAN_OUT: Final = (
    "the change did not help and was put back, but the put-back had not reached the "
    "service before the time allowed ran out - so nothing tried next could be judged"
)
NOBODY_COULD_READ_IT: Final = (
    "the change did not help and was put back, but whether the put-back had reached the "
    "service could not be read before the time allowed ran out - so nothing tried next "
    "could be judged"
)
SOMEBODY_TOOK_IT_BACK: Final = (
    "the change did not help and was put back, but the put-back was itself undone before it "
    "reached the service - so nothing tried next could be judged"
)
EVERY_WAY_IT_ENDS_SHORT: Final = [
    pytest.param([Arrival.WILL_NOT_ARRIVE], THE_PLATFORM_STOPPED, id="stopped"),
    pytest.param([Arrival.TAKEN_BACK], SOMEBODY_TOOK_IT_BACK, id="taken-back"),
    pytest.param([Arrival.STILL_ARRIVING] * 4, THE_TIME_RAN_OUT, id="ran-out"),
    pytest.param([None] * 4, NOBODY_COULD_READ_IT, id="not-read")
]


@pytest.mark.unit
def test_a_refuted_change_put_back_is_settled_and_then_waited_for() -> None:
    # Settled first, so a worker that dies waiting leaves nothing to put back again.
    happened: list[str] = []

    Scenario() \
        .given(an_attempt := _an_attempt(
            _an_outcome(Verdict.REFUTED, Undone.RESTORED), happened=happened,
            put_back_is=[Arrival.STILL_ARRIVING, Arrival.ARRIVED]
        )) \
        .when(an_attempt.answered) \
        .then(all_of(_a_verdict_was_reached(Verdict.REFUTED, because=SOME_FINDING),
                     happened_in_order(happened, ["settled", "looked", "slept", "looked"])))


@pytest.mark.unit
def test_the_looks_are_slept_between_on_the_clock_the_wait_is_counted_on() -> None:
    # Ten seconds of the wall's clock are a hundred of a stack's run ten times as fast, and
    # the time allowed would pass after two or three looks. Read off what an attempt is
    # built with where nobody says, since asking for it any other way would be to wait.
    Scenario() \
        .when(lambda: (Attempts.now, Attempts.sleep)) \
        .then(the_answer_was((utc_now, sleep_on_the_clock)))


@pytest.mark.unit
@pytest.mark.parametrize(("answers", "said"), EVERY_WAY_IT_ENDS_SHORT)
def test_a_put_back_that_never_reached_the_service_hands_the_incident_over(
        answers: list[Arrival | None], said: str) -> None:
    Scenario() \
        .given(an_attempt := _an_attempt(_an_outcome(Verdict.REFUTED, Undone.RESTORED),
                                         put_back_is=answers)) \
        .when(an_attempt.answered) \
        .then(all_of(the_answer_was(HandedOver(course=Course.ATTEMPTED, detail=said)),
                     _the_row_was_settled_as(an_attempt, Verdict.REFUTED, Undone.RESTORED)))


@pytest.mark.unit
@pytest.mark.parametrize("outcome", [
    pytest.param((Verdict.CONFIRMED, None), id="confirmed"),
    pytest.param((Verdict.STOPPED, None), id="stopped"),
    pytest.param((Verdict.REFUTED, None), id="nothing-to-put-back"),
    pytest.param((Verdict.REFUTED, Undone.LEFT_AS_FOUND), id="left-as-somebody-set-it"),
    pytest.param((Verdict.ESCALATED, Undone.LEFT_STANDING), id="left-standing"),
    pytest.param((Verdict.ESCALATED, Undone.NOT_ESTABLISHED), id="not-established")
])
def test_a_change_that_was_not_put_back_is_not_waited_for(
        outcome: tuple[Verdict, Undone | None]) -> None:
    verdict, undone = outcome

    Scenario() \
        .given(an_attempt := _an_attempt(_an_outcome(verdict, undone), put_back_is=[])) \
        .when(an_attempt.answered) \
        .then(all_of(_a_verdict_was_reached(verdict, because=SOME_FINDING),
                     was_asked(an_attempt.put_back_arrivals, [])))


@pytest.mark.unit
def test_a_put_back_nobody_waits_for_any_more_leaves_the_verdict_as_it_was() -> None:
    # The walk asks for itself whether a person ended the incident, and stops there.
    Scenario() \
        .given(an_attempt := _an_attempt(_an_outcome(Verdict.REFUTED, Undone.RESTORED),
                                         put_back_is=[Arrival.STILL_ARRIVING],
                                         still_wanted=False)) \
        .when(an_attempt.answered) \
        .then(_a_verdict_was_reached(Verdict.REFUTED, because=SOME_FINDING))


@pytest.mark.unit
def test_a_walk_resumed_inside_the_wait_puts_nothing_back_again_and_waits_again() -> None:
    Scenario() \
        .given(an_attempt := _a_resumed_attempt(
            _the_claim_settled_as(Undone.RESTORED),
            put_back_is=[Arrival.STILL_ARRIVING, Arrival.ARRIVED]
        )) \
        .when(an_attempt.answered) \
        .then(all_of(_a_verdict_was_reached(Verdict.REFUTED, because=SOME_FINDING),
                     was_asked(an_attempt.put_back_arrivals, [call(A_FLAG_PUT_BACK)]),
                     was_asked(_a_mock(an_attempt.attempts.estate.settle), [])))


@pytest.mark.unit
@pytest.mark.parametrize(("answers", "said"), EVERY_WAY_IT_ENDS_SHORT)
def test_a_walk_resumed_inside_the_wait_hands_the_incident_over_again(
        answers: list[Arrival | None], said: str) -> None:
    Scenario() \
        .given(an_attempt := _a_resumed_attempt(_the_claim_settled_as(Undone.RESTORED),
                                                put_back_is=answers)) \
        .when(an_attempt.answered) \
        .then(the_answer_was(HandedOver(course=Course.RESUMED, detail=said)))


@pytest.mark.unit
def test_a_resumed_walk_whose_change_was_left_as_somebody_set_it_waits_for_nothing() -> None:
    Scenario() \
        .given(an_attempt := _a_resumed_attempt(_the_claim_settled_as(Undone.LEFT_AS_FOUND),
                                                put_back_is=[])) \
        .when(an_attempt.answered) \
        .then(was_asked(an_attempt.put_back_arrivals, []))


@pytest.mark.unit
def test_a_change_put_back_by_a_resumed_walk_is_waited_for_too() -> None:
    owed_back = ClaimedAction(
        action_id="6f1c1d2e-0000-4000-8000-0000000000a0", outcome=None, claimed_at=NOW,
        progress=ActionProgress.PUTTING_BACK, undo_descriptor=A_FLAG_PUT_BACK,
        performed_at=NOW, put_back_because=SOME_FINDING
    )

    Scenario() \
        .given(an_attempt := _a_resumed_attempt(owed_back,
                                                put_back_is=[Arrival.WILL_NOT_ARRIVE])) \
        .when(an_attempt.answered) \
        .then(the_answer_was(HandedOver(course=Course.ATTEMPTED, detail=THE_PLATFORM_STOPPED)))


# ---------------------------------------------------------------------------
# What the cases are built with
# ---------------------------------------------------------------------------


class _AnAttempt:
    """An attempt and what it was built with, asked with `answered`."""

    def __init__(self, attempts: Attempts, put_back_arrivals: MagicMock, *,
                 still_wanted: bool) -> None:
        self.attempts = attempts
        self.put_back_arrivals = put_back_arrivals
        self._still_wanted = still_wanted

    def answered(self) -> AttemptAnswer:
        action = RevertFeatureFlag(flag=SOME_FLAG, enabled=False,
                                   undo_descriptor=A_FLAG_PUT_BACK)
        incident_id = "some-incident"

        return self.attempts.attempt(
            AttemptFor(
                incident_id=incident_id,
                alert=Alert(service=SOME_SERVICE, alert_name="HighErrorRate"),
                hypothesis=Hypothesis(
                    incident_id=incident_id, summary="kukibuki hypothesis",
                    failure_mode=FailureMode.FEATURE_FLAG_TOGGLE, confidence=0.75,
                    supporting_evidence=[Evidence(claim="some log line", at=None)]
                ),
                action=action, incident_began=None
            ),
            admit(action, alerting_service=SOME_SERVICE, dependencies=[]),
            still_wanted=lambda: self._still_wanted
        )


def _an_attempt(outcome: Outcome,
                *,
                put_back_is: Sequence[Arrival | None],
                happened: list[str] | None = None,
                still_wanted: bool = True) -> _AnAttempt:
    """An attempt that wins its claim and whose action comes to `outcome`."""
    ledger = _a_ledger(happened)
    ledger.claim.return_value = Claimed(action_id="6f1c1d2e-0000-4000-8000-0000000000a1")
    take = cast(MagicMock, create_autospec(ports.TakeAction, instance=True))
    take.return_value = outcome

    return _built_over(ledger, take, put_back_is, happened, still_wanted=still_wanted)


def _a_resumed_attempt(claimed: ClaimedAction,
                       *,
                       put_back_is: Sequence[Arrival | None]) -> _AnAttempt:
    """An attempt refused its claim, `claimed` being what the earlier one left."""
    ledger = _a_ledger(None)
    ledger.claim.return_value = AlreadyClaimed()
    ledger.claimed_action.return_value = claimed

    return _built_over(ledger, create_autospec(ports.TakeAction, instance=True), put_back_is,
                       None, still_wanted=True)


def _a_ledger(happened: list[str] | None) -> MagicMock:
    ledger = cast(MagicMock, create_autospec(AttemptLedger, instance=True))

    if happened is not None:
        ledger.settle.side_effect = lambda *_, **__: happened.append("settled")

    return ledger


def _built_over(ledger: MagicMock,
                take: MagicMock,
                put_back_is: Sequence[Arrival | None],
                happened: list[str] | None,
                *,
                still_wanted: bool) -> _AnAttempt:
    clock = AClockSleptOn(NOW, happened)
    put_back_arrivals = cast(MagicMock, create_autospec(PutBackArrivalFor, instance=True))
    put_back_arrivals.return_value = an_arrival_answering(put_back_is, happened)
    settle = cast(MagicMock, create_autospec(ports.SettleTheRefutation, instance=True))
    settle.return_value = _an_outcome(Verdict.REFUTED, Undone.RESTORED)

    return _AnAttempt(
        Attempts(
            ledger=ledger, take=take, plan=_nothing_to_plan,
            estate=Resuming(
                whether_it_was_made=create_autospec(ports.WhetherItWasMade, instance=True),
                still_argus_s=create_autospec(ports.StillArgusS, instance=True),
                watch=create_autospec(ports.WatchWhatWasPerformed, instance=True),
                settle=settle, metrics_window=timedelta(hours=6)
            ),
            acting_for=_acting_for_whichever,
            publisher=create_autospec(Publisher, instance=True),
            put_back_arrivals=put_back_arrivals, put_back_waited_for=THE_TIME_ALLOWED,
            now=clock.now, sleep=clock.sleep
        ),
        put_back_arrivals,
        still_wanted=still_wanted
    )


def _the_claim_settled_as(undone: Undone) -> ClaimedAction:
    """The claim of an attempt that was refuted, its change put back as `undone` says."""
    return ClaimedAction(
        action_id="6f1c1d2e-0000-4000-8000-0000000000a0", outcome=Verdict.REFUTED,
        claimed_at=NOW, progress=ActionProgress.PERFORMED, undo_descriptor=A_FLAG_PUT_BACK,
        performed_at=NOW, put_back_because=SOME_FINDING, undone=undone
    )


def _an_outcome(verdict: Verdict, undone: Undone | None) -> Outcome:
    return Outcome(verdict=verdict, detail="dont care", because=SOME_FINDING,
                   undo_descriptor=A_FLAG_PUT_BACK, judged=True, performed=True,
                   left_behind_known=True, undone=undone,
                   reconciliation_put_back=None)


def _nothing_to_plan(*_: object, **__: object) -> None:
    return None


def _acting_for_whichever(_: str, /) -> AbstractContextManager[None]:
    return nullcontext()


def _a_mock(port: object) -> MagicMock:
    return cast(MagicMock, port)


# ---------------------------------------------------------------------------
# What is asserted
# ---------------------------------------------------------------------------


def _a_verdict_was_reached(verdict: Verdict, *, because: str | None) -> Assertion[AttemptAnswer]:
    def check(answer: AttemptAnswer) -> bool:
        if not isinstance(answer, Reached):
            raise AssertionError(f"Expected the verdict [{verdict}], got [{answer}].")

        if (answer.verdict, answer.because) != (verdict, because):
            raise AssertionError(f"Expected [{verdict}] because [{because}], got "
                                 f"[{answer.verdict}] because [{answer.because}].")

        return True

    return check


def _the_row_was_settled_as(an_attempt: _AnAttempt,
                            outcome: Verdict,
                            undone: Undone) -> Assertion[object]:
    def check(_: object) -> bool:
        settled = _a_mock(an_attempt.attempts.ledger).settle.call_args.kwargs["settled"]
        got = (settled.verdict, settled.undone)

        if got != (outcome, undone):
            raise AssertionError(f"Expected the row settled as [{outcome}] and [{undone}], "
                                 f"got {got}.")

        return True

    return check
