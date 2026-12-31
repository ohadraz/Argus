"""One row of the `action` table, as everything that reads it sees it
(spec §11.1, §13).

The column is text and stays text - a row written before a verdict was renamed
is history, and history has to come back out of the table. What this pins is
that the text stops being text here, at the one edge every reader comes through,
rather than at each of them: the dashboard, the postmortem, memory and the
resuming walk all get the row through `class_row(TakenAction)`, so a policy
decided here is decided once.

Three states, and the third is why there are three. A spelling no `Verdict`
knows is not the absence of an outcome: absence means the worker died between
taking the action and recording what it found, which is the one case the
resuming walk cannot answer for itself. Collapsing the unreadable into it would
send a walk to ask the provider about a change whose verdict was already
reached.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting
from core import new_id, to_iso
from mitigation_contract import (
    ActionProgress,
    DeploymentRef,
    DeploymentRollbackUndo,
    Planned,
    TakenAction,
    UndoDescriptor,
    UnreadVerdict,
    Verdict,
    nobody_can_account_for,
)
from pydantic import ValidationError

SOME_SPELLING_NO_VERDICT_HAS = "dissolved"
THE_MOMENT_IT_WAS_CLAIMED = datetime(2026, 9, 19, 11, 4, tzinfo=UTC)
# The platform's clock, read before the state the plan was worked out from -
# which is before the claim.
SOME_MOMENT_THE_STATE_WAS_READ = datetime(2026, 9, 19, 11, 3, 52, tzinfo=UTC)
SOME_SERVICE = "io-shop"
SOME_DEPLOYMENT_IT_WAS_ON = "2"
SOME_REVISION_IT_WAS_ON = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
SOME_DEPLOYMENT_IT_ROLLED_BACK_TO = "1"
SOME_REVISION_IT_ROLLED_BACK_TO = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
# What the watch found that left a change owing its put-back, in its own words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"
# When the walk recorded the change made, on its own clock.
SOME_MOMENT_IT_WAS_MADE = datetime(2026, 9, 19, 11, 4, 3, tzinfo=UTC)
SOME_PLAN_AS_THE_COLUMN_HOLDS_IT = {
    "kind": "feature-flag",
    "flag": "monthly-spend-feature",
    "was_enabled": True
}


@pytest.mark.unit
def test_an_outcome_a_verdict_spells_reads_back_as_that_verdict() -> None:
    Scenario() \
        .given(
            a_row := _a_row_whose_outcome_is(Verdict.REFUTED.value)
        ) \
        .when(
            lambda: TakenAction(**a_row)
        ) \
        .then(
            _the_outcome_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_an_outcome_no_verdict_spells_reads_back_unread_rather_than_raising() -> None:
    # A row this version cannot read is a row an older one wrote, and the
    # incident holding it is one a human is already looking at. Refusing to
    # load it would take the dashboard, the postmortem and the undo down with
    # the verdict nobody can spell - so it is carried, with its spelling, and
    # the two places that decide anything on it decide what that means.
    Scenario() \
        .given(
            a_row := _a_row_whose_outcome_is(SOME_SPELLING_NO_VERDICT_HAS)
        ) \
        .when(
            lambda: TakenAction(**a_row)
        ) \
        .then(
            _the_outcome_is(UnreadVerdict(SOME_SPELLING_NO_VERDICT_HAS))
        )


@pytest.mark.unit
def test_a_row_claimed_and_never_completed_has_no_outcome_at_all() -> None:
    # The state the third one exists to stay out of. This is the worker that
    # stopped between acting and recording, and the only row whose change may
    # be out there unmeasured - which is a question for the provider, and the
    # walk asks it on this and on nothing else.
    Scenario() \
        .given(
            a_row := _a_row_whose_outcome_is(None)
        ) \
        .when(
            lambda: TakenAction(**a_row)
        ) \
        .then(
            _the_outcome_is(None)
        )


@pytest.mark.unit
def test_a_row_claimed_with_a_plan_reads_back_the_change_it_planned() -> None:
    # The column is JSON, and a resumed walk compares the estate with the
    # plan's fields - so the plan stops being JSON here, as the kind its tag
    # says, for the reason the outcome stops being text here. And the two
    # columns become the one value they are: a plan and the moment its state
    # was read, neither of which means anything without the other.
    some_plan = DeploymentRollbackUndo(
        service=SOME_SERVICE,
        was_on=DeploymentRef(id=SOME_DEPLOYMENT_IT_WAS_ON, revision=SOME_REVISION_IT_WAS_ON),
        rolled_back_to=DeploymentRef(id=SOME_DEPLOYMENT_IT_ROLLED_BACK_TO,
                                     revision=SOME_REVISION_IT_ROLLED_BACK_TO),
        was_reconciling_itself=True,
        deployed_as=None
    )
    a_row = {
        **_a_row_whose_outcome_is(None),
        "plan": {
            "kind": "deployment-revision",
            "application": some_plan.service,
            "deployed_as": None,
            "was_on": {"id": some_plan.was_on.id, "revision": some_plan.was_on.revision},
            "rolled_back_to": {"id": some_plan.rolled_back_to.id,
                               "revision": some_plan.rolled_back_to.revision},
            "was_reconciling_itself": some_plan.was_reconciling_itself,
            "written_at": None
        },
        "since": to_iso(SOME_MOMENT_THE_STATE_WAS_READ)
    }

    Scenario() \
        .given(
            a_row
        ) \
        .when(
            lambda: TakenAction(**a_row)
        ) \
        .then(
            _it_planned(Planned(descriptor=some_plan, since=SOME_MOMENT_THE_STATE_WAS_READ))
        )


@pytest.mark.unit
def test_a_row_claimed_with_no_plan_reads_back_with_none() -> None:
    # A restart and a discard plan nothing: there is nothing to compare the
    # estate with, and no moment the state was read at.
    a_row = {**_a_row_whose_outcome_is(None), "plan": None, "since": None}

    Scenario() \
        .given(
            a_row
        ) \
        .when(
            lambda: TakenAction(**a_row)
        ) \
        .then(
            _it_planned(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("plan", "since"), [
    pytest.param(SOME_PLAN_AS_THE_COLUMN_HOLDS_IT, None, id="a-plan-nobody-dated"),
    pytest.param(None, to_iso(SOME_MOMENT_THE_STATE_WAS_READ), id="a-moment-dating-nothing")
])
def test_a_row_with_half_a_plan_is_refused(plan: dict[str, Any] | None,
                                           since: str | None) -> None:
    # The schema stores both or neither, so a row with one is not a row this
    # table wrote. Read as no plan, a resumed walk would act again on a claim
    # whose change it was told nothing about; read as a plan, it would ask
    # whether anything landed after a moment nobody recorded.
    a_row = {**_a_row_whose_outcome_is(None), "plan": plan, "since": since}

    Scenario() \
        .given(
            a_row
        ) \
        .when(attempting(
            lambda: TakenAction(**a_row)
        )) \
        .then(
            an_error_was_raised(ValidationError)
        )


def _a_row_whose_outcome_is(outcome: str | None) -> dict[str, Any]:
    """One claimed action as the cursor hands it over, outcome aside."""
    return {
        "id": new_id(),
        "incident_id": new_id(),
        "hypothesis_id": new_id(),
        "type": "revert_feature_flag",
        "subject": "monthly-spend-feature",
        "has_a_way_back": True,
        "undo_descriptor": None,
        "outcome": outcome,
        "taken_at": THE_MOMENT_IT_WAS_CLAIMED
    }


def _the_outcome_is(expected: Verdict | UnreadVerdict | None) -> Assertion[TakenAction]:
    def assertion(action: TakenAction) -> bool:
        # Two rows can spell an outcome the same way and mean different things
        # by it, so the type is half the assertion: `UnreadVerdict("refuted")`
        # equals `Verdict.REFUTED` and is not one.
        if action.outcome != expected or type(action.outcome) is not type(expected):
            raise AssertionError(
                f"Expected the outcome to read back as [{expected!r}], got "
                f"[{action.outcome!r}]."
            )

        return True

    return assertion


def _it_planned(expected: Planned[UndoDescriptor] | None) -> Assertion[TakenAction]:
    def assertion(action: TakenAction) -> bool:
        if action.planned != expected:
            raise AssertionError(
                f"Expected the plan to read back as [{expected!r}], got "
                f"[{action.planned!r}]."
            )

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "made"), [
    pytest.param(ActionProgress.CLAIMED, None, id="claimed"),
    pytest.param(ActionProgress.PERFORMED, True, id="performed"),
    pytest.param(ActionProgress.PUTTING_BACK, True, id="putting-back"),
    pytest.param(ActionProgress.NOT_PERFORMED, False, id="not-performed"),
    pytest.param(ActionProgress.UNKNOWN, None, id="unknown")
])
def test_how_far_an_action_got_says_whether_its_change_was_made(progress: ActionProgress,
                                                                *, made: bool | None) -> None:
    # One answer every reader asks, so a step added later cannot fall through
    # a comparison some reader made with the steps it knew. A change owing its
    # put-back was made; a claim and a claim nobody answered may have been.
    Scenario() \
        .given(
            progress
        ) \
        .when(
            lambda: progress.its_change_was_made()
        ) \
        .then(
            _whether_it_was_made_is(expected=made)
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", list(ActionProgress))
def test_a_row_says_whether_its_change_was_made_as_its_progress_does(
        progress: ActionProgress) -> None:
    # Over every step there is, so a step added without an answer fails here.
    a_row = {**_a_row_whose_outcome_is(None), "progress": progress.value}

    Scenario() \
        .given(
            a_row
        ) \
        .when(
            lambda: TakenAction(**a_row).its_change_was_made()
        ) \
        .then(
            _whether_it_was_made_is(expected=progress.its_change_was_made())
        )


@pytest.mark.unit
@pytest.mark.parametrize(("made", "left_behind_known", "unaccounted"), [
    pytest.param(None, False, True, id="not-known-whether-made"),
    pytest.param(None, True, True, id="not-known-whether-made-whatever-was-left"),
    pytest.param(False, False, True, id="not-made-and-what-it-left-not-known"),
    pytest.param(False, True, False, id="not-made-and-what-it-left-known"),
    pytest.param(True, False, False, id="made"),
    pytest.param(True, True, False, id="made-and-what-it-left-known")
])
def test_a_change_nobody_can_say_was_made_or_what_it_left_is_one_nobody_can_account_for(
        *, made: bool | None, left_behind_known: bool, unaccounted: bool) -> None:
    # The estate is where the answer is, for these and for no others. One known
    # not to have been made can still have left something on the way - the
    # platform's own reconciliation suspended for it - so not knowing what it
    # left is not knowing what became of it.
    Scenario() \
        .given(
            made, left_behind_known
        ) \
        .when(
            lambda: nobody_can_account_for(made=made, left_behind_known=left_behind_known)
        ) \
        .then(
            _whether_nobody_can_account_for_it_is(expected=unaccounted)
        )


@pytest.mark.unit
@pytest.mark.parametrize("left_behind_known", [True, False], ids=["left-known", "left-not-known"])
@pytest.mark.parametrize("progress", list(ActionProgress))
def test_a_row_says_whether_nobody_can_account_for_its_change_by_how_far_it_got(
        progress: ActionProgress, *, left_behind_known: bool) -> None:
    # Over every step there is, so the row and a reader holding only the two
    # facts never answer differently.
    a_row = {**_a_row_whose_outcome_is(None), "progress": progress.value,
             "left_behind_known": left_behind_known}

    Scenario() \
        .given(
            a_row
        ) \
        .when(
            lambda: TakenAction(**a_row).nobody_can_account_for_it()
        ) \
        .then(
            _whether_nobody_can_account_for_it_is(
                expected=nobody_can_account_for(made=progress.its_change_was_made(),
                                                left_behind_known=left_behind_known))
        )


@pytest.mark.unit
def test_a_row_owing_its_put_back_reads_back_what_the_watch_found_and_when_it_was_made() -> None:
    # The two facts a resumed walk goes on from: why the change is owed back,
    # said as the watch said it, and when it was made, on the walk's own
    # clock - the one its minutes are read on.
    a_row = {
        **_a_row_whose_outcome_is(None),
        "progress": ActionProgress.PUTTING_BACK.value,
        "performed_at": to_iso(SOME_MOMENT_IT_WAS_MADE),
        "put_back_because": SOME_FINDING
    }

    Scenario() \
        .given(
            a_row
        ) \
        .when(
            lambda: TakenAction(**a_row)
        ) \
        .then(
            _it_owes_its_put_back(because=SOME_FINDING,
                                  performed_at=SOME_MOMENT_IT_WAS_MADE)
        )


@pytest.mark.unit
def test_a_row_claimed_and_never_moved_on_knows_neither_when_it_was_made_nor_why_it_is_owed(
) -> None:
    Scenario() \
        .given(
            a_row := _a_row_whose_outcome_is(None)
        ) \
        .when(
            lambda: TakenAction(**a_row)
        ) \
        .then(
            _it_owes_its_put_back(because=None, performed_at=None)
        )


def _whether_it_was_made_is(*, expected: bool | None) -> Assertion[bool | None]:
    def assertion(made: object) -> bool:
        # `is`, because `None` and `False` are the two answers this keeps
        # apart, and `0 == False`.
        if made is not expected:
            raise AssertionError(
                f"Expected whether the change was made to be [{expected}], got [{made}]."
            )

        return True

    return assertion


def _whether_nobody_can_account_for_it_is(*, expected: bool) -> Assertion[bool]:
    def assertion(unaccounted: object) -> bool:
        if unaccounted is not expected:
            raise AssertionError(
                f"Expected whether nobody can account for the change to be [{expected}], "
                f"got [{unaccounted}]."
            )

        return True

    return assertion


def _it_owes_its_put_back(because: str | None,
                          performed_at: datetime | None) -> Assertion[TakenAction]:
    def assertion(action: TakenAction) -> bool:
        wanted = {"put_back_because": because, "performed_at": performed_at}
        wrong = {field: (expected, getattr(action, field))
                 for field, expected in wanted.items()
                 if getattr(action, field) != expected}
        if wrong:
            raise AssertionError(
                f"Expected {wanted}, and {wrong} differed (expected, got)."
            )

        return True

    return assertion
