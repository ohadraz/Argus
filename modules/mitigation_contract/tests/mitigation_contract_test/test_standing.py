"""Whether a change of Argus's still stands, off the row its action leaves.

One value three readers ask for, so what is pinned is the value, and beside it
the sentence the write-up and Code-Fix are both told. The page says the value in
words of its own, which its own suite holds.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import new_id
from mitigation_contract import (
    NOTHING_LEFT_TO_PUT_BACK,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    ActionProgress,
    ChangeMade,
    ChangeStanding,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    HowItStands,
    Planned,
    TakenAction,
    Undone,
    Verdict,
    as_it_was_found,
    how_it_stands,
    what_became_of,
)

DONT_CARE_MOMENT = datetime(2026, 9, 19, 11, 4, tzinfo=UTC)
A_FLAG_CHANGE = FlagUndo(flag="some-flag", was_enabled=True)
A_ROLLBACK_THAT_SUSPENDED_SYNC = DeploymentRollbackUndo(
    service="some-application",
    was_on=DeploymentRef(id="2", revision="some-revision"),
    rolled_back_to=DeploymentRef(id="1", revision="some-earlier-revision"),
    was_reconciling_itself=True,
    deployed_as=None
)
NEVER_ASKED_TO_PUT_ANYTHING_BACK = None
NEVER_JUDGED = None

SYNC_STILL_OFF = ("and the automated sync Argus suspended is still suspended: resuming it would "
                  "overwrite what was found")


def _a_change(outcome: Verdict | None = NEVER_JUDGED,
              undone: Undone | None = NEVER_ASKED_TO_PUT_ANYTHING_BACK,
              progress: ActionProgress = ActionProgress.PERFORMED,
              left_behind: FlagUndo | DeploymentRollbackUndo | None = (
                  A_ROLLBACK_THAT_SUSPENDED_SYNC),
              *, left_behind_known: bool = True) -> TakenAction:
    """The row of a change that can be put back, a rollback unless what it left
    behind is a flag's."""
    of_a_flag = isinstance(left_behind, FlagUndo)

    return TakenAction(id=new_id(), incident_id=new_id(), hypothesis_id=new_id(),
                       type=REVERT_FEATURE_FLAG if of_a_flag else ROLL_BACK_DEPLOYMENT,
                       subject="some-subject", has_a_way_back=True, undo_descriptor=left_behind,
                       outcome=outcome, taken_at=DONT_CARE_MOMENT, progress=progress,
                       left_behind_known=left_behind_known, undone=undone)


def _in_doubt(undone: Undone | None = NEVER_ASKED_TO_PUT_ANYTHING_BACK,
              planned: FlagUndo | DeploymentRollbackUndo = A_ROLLBACK_THAT_SUSPENDED_SYNC
              ) -> TakenAction:
    """The row of a change nobody can account for: claimed, with its plan, and
    nothing said since but what the cleanup did."""
    return _a_change(undone=undone, progress=ActionProgress.UNKNOWN, left_behind=None,
                     left_behind_known=False).model_copy(update={
                         "planned": Planned(descriptor=planned, since=DONT_CARE_MOMENT)})


def _a_restart() -> TakenAction:
    return _a_change(Verdict.REFUTED, left_behind=None).model_copy(
        update={"type": RESTART_SERVICE, "has_a_way_back": False})


NOT_PERFORMED = ActionProgress.NOT_PERFORMED


@pytest.mark.unit
@pytest.mark.parametrize(("the_row", "made", "now", "said"), [
    pytest.param(_a_change(Verdict.CONFIRMED), ChangeMade.MADE, ChangeStanding.STILL_IN_PLACE,
                 "still in place", id="confirmed"),
    pytest.param(_a_change(Verdict.ESCALATED, Undone.NOT_ESTABLISHED),
                 ChangeMade.MADE, ChangeStanding.STILL_IN_PLACE, "still in place",
                 id="could-not-be-put-back"),
    pytest.param(_a_change(Verdict.REFUTED, Undone.NOT_ESTABLISHED),
                 ChangeMade.MADE, ChangeStanding.STILL_IN_PLACE, "still in place",
                 id="refuted-and-could-not-be-put-back"),
    pytest.param(_a_change(), ChangeMade.MADE, ChangeStanding.MAY_STILL_BE_IN_PLACE,
                 "may still be in place", id="made-and-never-judged"),
    pytest.param(_a_change(Verdict.REFUTED, Undone.RESTORED),
                 ChangeMade.MADE, ChangeStanding.PUT_BACK, "put back when it did not help",
                 id="refuted-and-put-back"),
    pytest.param(_a_change(Verdict.ESCALATED, Undone.RESTORED),
                 ChangeMade.MADE, ChangeStanding.PUT_BACK, "put back",
                 id="taken-back-unjudged-and-what-was-left-put-back"),
    pytest.param(_a_change(Verdict.CONFIRMED, Undone.RESTORED),
                 ChangeMade.MADE, ChangeStanding.PUT_BACK, "put back",
                 id="put-back-by-the-cleanup"),
    pytest.param(_a_change(Verdict.REFUTED, Undone.LEFT_AS_FOUND),
                 ChangeMade.MADE, ChangeStanding.LEFT_AS_FOUND,
                 "left as found when it did not help: it had been changed since Argus set it",
                 id="refuted-and-left-as-found"),
    pytest.param(_a_change(Verdict.STOPPED, Undone.LEFT_AS_FOUND),
                 ChangeMade.MADE, ChangeStanding.LEFT_AS_FOUND,
                 "left as found: it had been changed since Argus set it",
                 id="left-as-found-by-the-cleanup"),
    pytest.param(_a_change(Verdict.ESCALATED, Undone.LEFT_STANDING),
                 ChangeMade.MADE, ChangeStanding.LEFT_STANDING,
                 f"left as it was found, changed since Argus set it, {SYNC_STILL_OFF}",
                 id="left-standing"),
    pytest.param(_a_change(Verdict.REFUTED), ChangeMade.MADE, ChangeStanding.NOT_PUT_BACK,
                 "did not help, and was not put back: the incident was ended before it could be, "
                 "so it is still in place", id="refuted-and-ended-before-its-put-back"),
    pytest.param(_a_restart(), ChangeMade.MADE, ChangeStanding.NOTHING_TO_PUT_BACK,
                 NOTHING_LEFT_TO_PUT_BACK, id="a-restart"),
    pytest.param(_a_change(Verdict.ESCALATED, progress=NOT_PERFORMED, left_behind=A_FLAG_CHANGE),
                 ChangeMade.NEVER_SEEN_IN_EFFECT, ChangeStanding.STILL_IN_PLACE,
                 "made at the provider but never seen in effect; still in place",
                 id="a-flag-never-seen-in-effect"),
    pytest.param(_a_change(Verdict.ESCALATED, Undone.RESTORED, NOT_PERFORMED, A_FLAG_CHANGE),
                 ChangeMade.NEVER_SEEN_IN_EFFECT, ChangeStanding.PUT_BACK,
                 "made at the provider but never seen in effect; put back",
                 id="a-flag-never-seen-in-effect-and-put-back"),
    pytest.param(_a_change(Verdict.ESCALATED, progress=NOT_PERFORMED),
                 ChangeMade.NOT_MADE, ChangeStanding.STILL_IN_PLACE,
                 "not made; what it changed on the way is still in place",
                 id="refused-after-suspending-sync"),
    pytest.param(_a_change(Verdict.ESCALATED, Undone.RESTORED, NOT_PERFORMED),
                 ChangeMade.NOT_MADE, ChangeStanding.PUT_BACK,
                 "not made; what it changed on the way was put back",
                 id="refused-after-suspending-sync-and-put-back"),
    pytest.param(_a_change(Verdict.ESCALATED, progress=NOT_PERFORMED, left_behind=None),
                 ChangeMade.NOT_MADE, ChangeStanding.NOTHING_CHANGED, "nothing was changed",
                 id="refused-before-changing-anything"),
    pytest.param(_a_change(Verdict.ESCALATED, progress=NOT_PERFORMED, left_behind=None,
                           left_behind_known=False),
                 ChangeMade.NOT_KNOWN, ChangeStanding.NOT_KNOWN,
                 "not known whether anything was changed", id="its-answer-was-lost"),
    pytest.param(_a_change(Verdict.ESCALATED, progress=NOT_PERFORMED, left_behind_known=False),
                 ChangeMade.NOT_KNOWN, ChangeStanding.STILL_IN_PLACE,
                 "not known whether it was made; what it changed on the way is still in place",
                 id="its-answer-was-lost-after-suspending-sync"),
    pytest.param(_in_doubt(), ChangeMade.NOT_KNOWN, ChangeStanding.MAY_STILL_BE_IN_PLACE,
                 "not known whether it was made", id="in-doubt-and-never-asked-after"),
    pytest.param(_in_doubt(Undone.NOT_ESTABLISHED),
                 ChangeMade.NOT_KNOWN, ChangeStanding.MAY_STILL_BE_IN_PLACE,
                 "not known whether it was made", id="in-doubt-and-could-not-be-asked-after"),
    pytest.param(_in_doubt(Undone.RESTORED), ChangeMade.NOT_KNOWN, ChangeStanding.PUT_BACK,
                 "not known whether it was made; whatever it changed was put back",
                 id="in-doubt-and-put-back"),
    pytest.param(_in_doubt(Undone.LEFT_AS_FOUND),
                 ChangeMade.NOT_KNOWN, ChangeStanding.LEFT_AS_FOUND,
                 "not known whether it was made; left as found: it had been changed since Argus "
                 "planned its change", id="in-doubt-and-left-as-found"),
    pytest.param(_in_doubt(Undone.LEFT_STANDING),
                 ChangeMade.NOT_KNOWN, ChangeStanding.LEFT_STANDING,
                 "not known whether it was made; left as it was found, changed since Argus "
                 f"planned its change, {SYNC_STILL_OFF}", id="in-doubt-and-left-standing"),
    pytest.param(_in_doubt(Undone.NO_UNDO_WAS_OWED),
                 ChangeMade.NOT_MADE, ChangeStanding.NOTHING_CHANGED, "nothing was changed",
                 id="a-deployment-s-change-not-found"),
    pytest.param(_in_doubt(Undone.NO_UNDO_WAS_OWED, planned=A_FLAG_CHANGE),
                 ChangeMade.NOT_KNOWN, ChangeStanding.NOT_THERE,
                 "the change was not there when Argus asked after it, so nothing was put back",
                 id="a-flag-s-change-not-found")
])
def test_how_a_change_stands_is_read_off_its_row_and_said_in_one_sentence(
        the_row: TakenAction, made: ChangeMade, now: ChangeStanding, said: str) -> None:
    # Told by the verdict or by how far the attempt got, a change the cleanup put
    # back is still in place, and a refuted one whose put-back never ran is back -
    # and either sends a responder to the wrong thing.
    Scenario() \
        .given(the_row) \
        .when(lambda: (how_it_stands(the_row), what_became_of(the_row))) \
        .then(the_answer_was((HowItStands(made=made, now=now), said)))


@pytest.mark.unit
@pytest.mark.parametrize(("undone", "now", "said"), [
    pytest.param(Undone.RESTORED, ChangeStanding.PUT_BACK,
                 "not made; what it changed on the way was put back", id="put-back"),
    pytest.param(Undone.LEFT_AS_FOUND, ChangeStanding.LEFT_AS_FOUND,
                 "not made; what it changed on the way was left as found: it had been changed "
                 "since Argus set it", id="left-as-found")
])
def test_what_putting_it_back_did_outweighs_how_far_a_refuted_attempt_says_it_got(
        undone: Undone, now: ChangeStanding, said: str) -> None:
    # No attempt writes such a row. Were one read, what put it back is the later
    # word: said to be still in place, it sends somebody after what is gone.
    Scenario() \
        .given(the_row := _a_change(Verdict.REFUTED, undone, NOT_PERFORMED)) \
        .when(lambda: (how_it_stands(the_row).now, what_became_of(the_row))) \
        .then(the_answer_was((now, said)))


@pytest.mark.unit
@pytest.mark.parametrize("undone", list(Undone), ids=str)
@pytest.mark.parametrize("planned", [A_FLAG_CHANGE, A_ROLLBACK_THAT_SUSPENDED_SYNC],
                         ids=["a-flag-s", "a-deployment-s"])
def test_a_row_read_as_it_was_found_reads_the_same_when_read_so_again(
        undone: Undone, planned: FlagUndo | DeploymentRollbackUndo) -> None:
    # A reader that already read the row so asks how it stands, which reads it so
    # itself.
    Scenario() \
        .given(once := as_it_was_found(_in_doubt(undone, planned))) \
        .when(lambda: as_it_was_found(once)) \
        .then(all_of(the_answer_was(once), _it_stands_as(once)))


def _it_stands_as(the_row: TakenAction) -> Assertion[TakenAction]:
    def assertion(again: TakenAction) -> bool:
        expected, found = how_it_stands(the_row), how_it_stands(again)
        if found != expected:
            raise AssertionError(f"Expected the row to stand as [{expected}], got [{found}].")

        return True

    return assertion
