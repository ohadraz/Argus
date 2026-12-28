"""Putting back everything an incident changed, once nobody wants it walked.

The other half of a withdrawal. Marking the incident stops the walk; this is
what makes stopping honest - a walk halted mid-flight has production in a state
it chose for a reason that no longer applies, and nobody but Argus knows what
that state replaced.

Every recorded change goes through the same conditional undo, except one the
walk already settled after refuting it - put back, or left as somebody else had
since set it - which its verdict's line has already said. What the unwind did is
kept on the change's row as well, so a second pass passes over what the first
settled; where it puts a change back again, it finds only Argus's own restore
since Argus wrote, and restores to the state the flag is already in.

A change nobody can account for goes to an undo of its own instead. Its row holds
what Argus set out to do and not what it did, so the estate is asked first
(`mitigation`'s `test_unaccounted.py`).

What became of each change is published rather than written as a note. There is
one event per change, because an incident that moved three flags and restored
two of them is not a withdrawal that worked, and the one left behind is
somebody's to go and look at.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Generator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import UTC, datetime
from typing import TypedDict, Unpack, cast
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
    the_error_mentioned,
)
from core import new_id
from core.replay import CallType, Recorder, Replay, ReplayEntry
from core.stored import NewerShape, Unreadable
from incident_events import ChangeUndone, IncidentEvent
from mitigation import UndoAttempt
from mitigation_contract import (
    RESTART_SERVICE,
    ActionProgress,
    FlagUndo,
    Planned,
    ReplicaUndo,
    TakenAction,
    UndoDescriptor,
    Undone,
    UnreadableAction,
    Verdict,
)
from orchestrator import unwinding
from orchestrator.unwinding import say_what_may_still_stand, unwind_incident

from orchestrator_test.framework.assertions import happened_in_order

_DONT_CARE_INCIDENT_ID = "buki-123"
_DONT_CARE_VERDICT = Verdict.CONFIRMED
_DONT_CARE_FLAG = "dont-care-flag"
_DONT_CARE_SERVICE = "dont-care-service"

# Where the unwind's own lines are logged from.
_THE_UNWIND = "orchestrator.unwinding"

# What an undo says of a change it settled, whichever way.
_HOW_IT_WAS_SETTLED = "is as the undo found it, or as it was before Argus"


@pytest.fixture
def undo() -> MagicMock:
    return cast(MagicMock, create_autospec(unwinding.UndoChange, instance=True))


@pytest.fixture
def undo_unaccounted() -> MagicMock:
    return cast(MagicMock, create_autospec(unwinding.UndoUnaccountedChange, instance=True))


@pytest.fixture
def published() -> list[IncidentEvent]:
    return []


@pytest.mark.unit
def test_every_change_the_incident_recorded_is_put_back(
    undo: MagicMock, published: list[IncidentEvent]
) -> None:
    a_first_change = _an_undo_descriptor_for("monthly-spend-feature")
    a_second_change = _an_undo_descriptor_for("checkout-kill-switch")
    undo.return_value = _restored("dont care")

    Scenario() \
        .given(
            an_incident_that_changed := _an_incident_that_changed(
                a_first_change, a_second_change)
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_changed),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _the_changes_put_back(undo, a_first_change, a_second_change)
        )


@pytest.mark.unit
@pytest.mark.parametrize("settled_as",
                         [Undone.RESTORED, Undone.LEFT_AS_FOUND, Undone.LEFT_STANDING,
                          Undone.NO_UNDO_WAS_OWED],
                         ids=["restored", "left-as-found", "left-standing", "no-undo-owed"])
def test_a_change_the_walk_already_settled_is_passed_over(
    settled_as: Undone, undo: MagicMock, published: list[IncidentEvent]
) -> None:
    # The walk put it back after refuting it, or left it as somebody else had
    # since set it - with Argus's suspension of sync still standing or not -
    # and its verdict's line said so. A second pass would find the subject
    # still theirs and decide the same; put back again it is said again. The
    # change beside it, which nothing settled, is still put back.
    a_settled_change = _a_taken_action_carrying(
        _an_undo_descriptor_for("monthly-spend-feature"), undone=settled_as
    )
    an_unsettled_change = _an_undo_descriptor_for("checkout-kill-switch")
    undo.return_value = _restored("checkout-kill-switch")

    Scenario() \
        .given(
            an_incident := [a_settled_change, _a_taken_action_carrying(an_unsettled_change)]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _the_changes_put_back(undo, an_unsettled_change),
            _one_change_was_reported(published)
        ))


@pytest.mark.unit
def test_a_change_the_walk_could_not_establish_is_tried_again(
    undo: MagicMock, published: list[IncidentEvent]
) -> None:
    # The walk's own undo could not say what the flag holds, so the change may
    # still be out there - and this is the last thing that happens to it.
    a_change_left_unestablished = _an_undo_descriptor_for("monthly-spend-feature")
    undo.return_value = _restored("monthly-spend-feature")

    Scenario() \
        .given(
            an_incident := [_a_taken_action_carrying(a_change_left_unestablished,
                                                     undone=Undone.NOT_ESTABLISHED)]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _the_changes_put_back(undo, a_change_left_unestablished)
        )


@pytest.mark.unit
def test_an_action_that_changed_nothing_has_nothing_to_put_back(
    undo: MagicMock, published: list[IncidentEvent]
) -> None:
    # An action the gate refused, or one that could not be performed at all.
    # There is no descriptor because there was no change, and calling the undo
    # for it would ask the provider about a flag nobody set.
    Scenario() \
        .given(
            an_incident_that_changed_nothing := (
                _an_incident_whose_taken_action_carries_no_descriptor()
            )
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_changed_nothing),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _nothing_was_undone(undo),
            _nothing_was_reported(published)
        ))


@pytest.mark.unit
def test_a_change_made_with_nothing_kept_to_undo_it_is_said(
    undo: MagicMock,
    published: list[IncidentEvent],
    caplog: pytest.LogCaptureFixture
) -> None:
    # A resumed walk that found a dead worker's change landed knows it was
    # made and not what it replaced. Passed over in silence, the withdrawal
    # would read as tidy to a person who has to go and look. Said as not
    # established, the answer an undo gives where it cannot say what the
    # subject holds, and logged as one.
    said = "was changed, and nothing was kept to put it back"

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            an_incident_that_kept_nothing := [
                _a_taken_action_carrying(None, progress=ActionProgress.PERFORMED)
            ]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_kept_nothing),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _nothing_was_undone(undo),
            _one_change_was_reported(published),
            _the_report_names(published, Undone.NOT_ESTABLISHED),
            _the_report_is_about(published, _DONT_CARE_FLAG),
            _the_report_says(published, detail=said),
            one_record_was_logged(caplog, _THE_UNWIND, logging.ERROR,
                                  "change could not be put back",
                                  values={"subject": _DONT_CARE_FLAG, "detail": said})
        ))


@pytest.mark.unit
def test_a_change_with_nothing_kept_to_undo_it_is_said_once_however_many_passes_meet_it(
    published: list[IncidentEvent]
) -> None:
    # A run that is tried again unwinds again, and nothing about this change is any
    # different the second time: said by each pass, one change reads as several.
    Scenario() \
        .given(
            the_change_as_the_first_pass_left_it := _a_taken_action_carrying(
                None, progress=ActionProgress.PERFORMED, undone=Undone.NOT_ESTABLISHED)
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([the_change_as_the_first_pass_left_it]),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _nothing_was_reported(published)
        )


@pytest.mark.unit
def test_what_each_undo_found_is_published_on_the_incident(
    undo: MagicMock, published: list[IncidentEvent]
) -> None:
    # A human reading a withdrawn incident has to be able to tell what state
    # Argus left behind without going and looking at the environment. The
    # outcome travels as the value rather than inside the sentence: a flag
    # somebody else now owns and a flag nobody could read are different
    # findings, and only one of them is anybody's to act on.
    some_detail = "flag [monthly-spend-feature] was left as found"
    undo.return_value = UndoAttempt(
        subject="monthly-spend-feature",
        outcome=Undone.LEFT_AS_FOUND,
        detail=some_detail
    )

    Scenario() \
        .given(
            an_incident_that_changed := _an_incident_that_changed(
                _an_undo_descriptor_for("monthly-spend-feature"))
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_changed),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _one_change_was_reported(published),
            _the_report_says(published, detail=some_detail),
            _the_report_names(published, Undone.LEFT_AS_FOUND),
            _the_report_is_about(published, "monthly-spend-feature")
        ))


@pytest.mark.unit
def test_one_change_that_cannot_be_read_does_not_stop_the_others(
    undo: MagicMock, published: list[IncidentEvent]
) -> None:
    # The unwind is the last thing that happens to an incident. A flag the
    # provider could not answer for is a flag left behind either way, and
    # letting it take the rest with it leaves more behind, not less.
    undo.side_effect = [
        UndoAttempt(
            subject="monthly-spend-feature",
            outcome=Undone.NOT_ESTABLISHED,
            detail="dont care"
        ),
        _restored("checkout-kill-switch")
    ]

    Scenario() \
        .given(
            an_incident_that_changed := _an_incident_that_changed(
                _an_undo_descriptor_for("monthly-spend-feature"),
                _an_undo_descriptor_for("checkout-kill-switch"))
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_changed),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _both_changes_were_attempted(undo),
            _both_were_reported(published)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "said"), [
    (ActionProgress.PERFORMED,
     "was changed, and its record could not be read to put it back"),
    (ActionProgress.CLAIMED,
     "may have been changed, and its record could not be read to put it back"),
    (None, "may have been changed, and its record could not be read to put it back")
], ids=["made", "maybe-made", "progress-unknown"])
def test_a_change_nobody_can_read_is_said_and_stops_none_of_the_others(
    progress: ActionProgress | None,
    said: str,
    undo: MagicMock,
    published: list[IncidentEvent],
    caplog: pytest.LogCaptureFixture
) -> None:
    # Raised at the first row, every other change of the incident's would stay
    # in production, and nothing on its account would say so: a person who
    # withdrew it would take it for tidy.
    some_flag = "monthly-spend-feature"
    a_change_that_can_be_read = _an_undo_descriptor_for("checkout-kill-switch")
    undo.return_value = _restored("checkout-kill-switch")

    Scenario() \
        .given(
            an_incident := _an_incident_of(
                _an_unreadable_change_to(some_flag, progress=progress),
                _a_taken_action_carrying(a_change_that_can_be_read)
            )
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _the_changes_put_back(undo, a_change_that_can_be_read),
            _both_were_reported(published),
            _the_report_names(published, Undone.NOT_ESTABLISHED),
            _the_report_is_about(published, some_flag),
            _the_report_says(published, said),
            one_record_was_logged(caplog, _THE_UNWIND, logging.ERROR,
                                  "change could not be put back: its record cannot be read",
                                  values={"subject": some_flag})
        ))


@pytest.mark.unit
def test_a_change_a_newer_argus_wrote_is_left_to_a_later_try_once_the_rest_are_put_back(
    undo: MagicMock, published: list[IncidentEvent]
) -> None:
    # A worker of that release can put it back, so the run has to be tried
    # again - which the worker does for this failure. Not before the others are
    # put back: no such worker may come. The failed run names which change it
    # waits on and what stopped this release reading it.
    a_change_that_can_be_read = _an_undo_descriptor_for("checkout-kill-switch")
    undo.return_value = _restored("checkout-kill-switch")
    some_flag_a_newer_argus_changed = "monthly-spend-feature"
    some_why = "NewerShape: a shape this release does not know"

    Scenario() \
        .given(
            an_incident := _an_incident_of(
                _an_unreadable_change_to(some_flag_a_newer_argus_changed, newer=True,
                                         why=some_why),
                _a_taken_action_carrying(a_change_that_can_be_read)
            )
        ) \
        .when(attempting(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        )) \
        .then(all_of(
            an_error_was_raised(NewerShape),
            the_error_mentioned(f"[{some_flag_a_newer_argus_changed}]"),
            the_error_mentioned(some_why),
            lambda _: _the_changes_put_back(undo, a_change_that_can_be_read)(None),
            lambda _: _both_were_reported(published)(None)
        ))


@pytest.mark.unit
def test_a_change_nobody_can_read_is_said_once_however_many_passes_meet_it(
    published: list[IncidentEvent]
) -> None:
    # Its row keeps what the first pass said of it, so the next says nothing
    # again - and still leaves it to a later try.
    Scenario() \
        .given(
            a_change_already_said := _an_unreadable_change_to(
                _DONT_CARE_FLAG, newer=True, undone=Undone.NOT_ESTABLISHED)
        ) \
        .when(attempting(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_change_already_said]),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        )) \
        .then(all_of(
            an_error_was_raised(NewerShape),
            lambda _: _nothing_was_reported(published)(None)
        ))


@pytest.mark.unit
def test_an_unreadable_change_that_left_nothing_to_put_back_is_passed_over(
    published: list[IncidentEvent]
) -> None:
    # Put back already, of a kind that leaves nothing, never made with nothing
    # kept, claimed with no plan - and so with nothing written - or answered for
    # with nothing kept: no release has anything to do for them, so none is said
    # or waited for, whoever wrote its row.
    Scenario() \
        .given(
            rows_passed_over := [
                _an_unreadable_change_to(_DONT_CARE_FLAG, newer=True, undone=Undone.RESTORED),
                _an_unreadable_change_to(_DONT_CARE_FLAG, newer=True, has_a_way_back=False),
                _an_unreadable_change_to(_DONT_CARE_FLAG, newer=True, keeps_a_put_back=False,
                                         progress=ActionProgress.NOT_PERFORMED),
                _an_unreadable_change_to(_DONT_CARE_FLAG, newer=True, keeps_a_put_back=False,
                                         progress=ActionProgress.CLAIMED),
                _an_unreadable_change_to(_DONT_CARE_FLAG, newer=True, keeps_a_put_back=False,
                                         undone_is_unknown=True)
            ]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(rows_passed_over),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _nothing_was_reported(published)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "said"), [
    (ActionProgress.PERFORMED, "was changed, and nothing was kept to put it back"),
    (None, "may have been changed, and nothing was kept to put it back")
], ids=["made", "a-progress-in-a-newer-word"])
def test_an_unreadable_change_nothing_was_kept_for_is_said_as_any_other_and_not_waited_for(
    progress: ActionProgress | None, said: str, published: list[IncidentEvent]
) -> None:
    # No release can put it back, so a later try would end as this one does -
    # and the account would give a second reason for the same change. One whose
    # progress is a word only a newer release knows is said too: the word may be
    # that release's for a change made, and a claim's having written nothing
    # before its plan says nothing of it.
    Scenario() \
        .given(
            a_change_nothing_was_kept_for := _an_unreadable_change_to(
                _DONT_CARE_FLAG, newer=True, keeps_a_put_back=False, progress=progress)
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_change_nothing_was_kept_for]),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _the_report_names(published, Undone.NOT_ESTABLISHED),
            _the_report_says(published, said)
        ))


@pytest.mark.unit
def test_a_change_answered_for_in_a_newer_word_is_left_to_the_argus_that_knows_it(
    published: list[IncidentEvent]
) -> None:
    # The undo that wrote the word said its own line. Said again here, a change
    # already settled would read as one that still stands, and the word that
    # says otherwise would be written over.
    Scenario() \
        .given(
            a_change_already_answered_for := _an_unreadable_change_to(
                _DONT_CARE_FLAG, newer=True, undone_is_unknown=True)
        ) \
        .when(attempting(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_change_already_answered_for]),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        )) \
        .then(all_of(
            an_error_was_raised(NewerShape),
            lambda _: _nothing_was_reported(published)(None)
        ))


@pytest.mark.unit
def test_an_unreadable_attempt_that_kept_what_it_changed_on_the_way_is_said(
    published: list[IncidentEvent]
) -> None:
    # It never performed its action, and its row still holds what would put
    # something back - so something may be out there.
    Scenario() \
        .given(
            an_attempt_cut_short := _an_unreadable_change_to(
                _DONT_CARE_FLAG, progress=ActionProgress.NOT_PERFORMED)
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([an_attempt_cut_short]),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _the_report_names(published, Undone.NOT_ESTABLISHED)
        )


@pytest.mark.unit
def test_withdrawing_an_incident_that_discarded_figures_says_none_was_owed(
    undo: MagicMock, published: list[IncidentEvent]
) -> None:
    # The third kind of row this walks past, where the docstring above names
    # two. A restart left nothing to put back at all; a refused action was of a
    # kind that leaves something and recorded no descriptor. A discard is
    # neither: the figures are gone from the store, and nothing is owed back
    # because writing the old ones in again would recreate the incident.
    #
    # So it is said rather than passed over in silence. Silence here is the same
    # silence an action that never happened produces, and a person reading a
    # withdrawn incident is left unable to tell which of the two they have.
    #
    # Said as owing no undo and never as one that could not be established. That
    # outcome is what the page and the postmortem read as a change nobody could
    # account for, and it would send somebody to look at a store that is exactly
    # as it should be.
    #
    # The undo is not called, which is the half that would cost something. There
    # is no descriptor to hand it, so a call here could only be a question about
    # a change Argus never recorded making.
    some_shop = "io-shop"

    Scenario() \
        .given(
            an_incident_that_discarded := (
                _an_incident_that_discarded_cached_figures(some_shop)
            )
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_discarded),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _nothing_was_undone(undo),
            _one_change_was_reported(published),
            _the_report_names(published, Undone.NO_UNDO_WAS_OWED),
            _the_report_is_about(published, some_shop),
            _the_report_begins(published, "needed nothing put back")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "said"), [
    (ActionProgress.PERFORMED, "needed nothing put back: what it removed was derived"),
    (ActionProgress.CLAIMED, "needed nothing put back: what it may have removed was derived"),
    (ActionProgress.UNKNOWN, "needed nothing put back: what it may have removed was derived"),
    (ActionProgress.NOT_PERFORMED,
     "needed nothing put back: what it may have removed was derived")
], ids=["made", "claimed", "unknown", "not-made-as-far-as-anybody-knows"])
def test_discarded_figures_are_said_as_surely_as_the_row_knows_they_were(
    progress: ActionProgress, said: str, published: list[IncidentEvent]
) -> None:
    # Told as removed where nobody can say, the account would hold a change
    # that may never have been made. And passed over, one that ended with nobody
    # knowing what it left would read as one that removed nothing.
    Scenario() \
        .given(
            an_incident_that_discarded := (
                _an_incident_that_discarded_cached_figures("io-shop", progress=progress)
            )
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_discarded),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(all_of(
            _the_report_names(published, Undone.NO_UNDO_WAS_OWED),
            _the_report_begins(published, said)
        ))


@pytest.mark.unit
def test_figures_that_were_never_discarded_are_passed_over(
    published: list[IncidentEvent]
) -> None:
    # The gate refused it, or it never reached the provider: nothing was
    # removed, and a line here would say something was.
    Scenario() \
        .given(
            an_incident_that_discarded_nothing := _an_incident_that_discarded_cached_figures(
                "io-shop", progress=ActionProgress.NOT_PERFORMED, left_behind_known=True)
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_discarded_nothing),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _nothing_was_reported(published)
        )


@pytest.mark.unit
def test_a_restart_that_was_made_is_passed_over(published: list[IncidentEvent]) -> None:
    # A restart has no way back, as the discard has none, and the two are told
    # apart by the kind: the discard changed something real and is said to owe
    # nothing back, and a restart changed nothing that outlives it, so there is
    # nothing to say.
    Scenario() \
        .given(
            an_incident_that_restarted := _an_incident_that_restarted()
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_restarted),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _nothing_was_reported(published)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("outcome", "line", "values"), [
    (Undone.RESTORED, "change put back", {"outcome": Undone.RESTORED}),
    (Undone.LEFT_AS_FOUND, "change left as found", {"detail": _HOW_IT_WAS_SETTLED})
], ids=["put-back", "left-as-found"])
def test_a_change_settled_by_the_unwind_is_logged_as_what_became_of_it(
    outcome: Undone, line: str, values: dict[str, object],
    undo: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    # Put back, or left to whoever changed it since: either way settled, and
    # what production was left in is on the record. The two leave it in different
    # states, so one is never logged as the other.
    some_flag = "monthly-spend-feature"
    undo.return_value = UndoAttempt(subject=some_flag, outcome=outcome,
                                    detail=_HOW_IT_WAS_SETTLED)

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            an_incident_that_changed := _an_incident_that_changed(
                _an_undo_descriptor_for(some_flag))
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_changed),
                undo=undo,
                record_undone=_kept_nowhere,
                **_unwound_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, _THE_UNWIND, logging.INFO, line,
                                  values={"subject": some_flag, **values})
        )


@pytest.mark.unit
def test_a_change_the_unwind_could_not_settle_is_logged_as_an_error(
    undo: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    # Production may still be the way the incident left it, and nothing else
    # is coming to put it back: somebody has to go and look.
    some_flag = "monthly-spend-feature"
    some_detail = "the provider did not answer"
    undo.return_value = UndoAttempt(
        subject=some_flag, outcome=Undone.NOT_ESTABLISHED, detail=some_detail
    )

    Scenario() \
        .given(
            an_incident_that_changed := _an_incident_that_changed(
                _an_undo_descriptor_for(some_flag))
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_changed),
                undo=undo,
                record_undone=_kept_nowhere,
                **_unwound_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, _THE_UNWIND, logging.ERROR,
                                  "change could not be put back",
                                  values={"subject": some_flag, "detail": some_detail})
        )


@pytest.mark.unit
def test_a_change_the_unwind_left_standing_is_logged_as_an_error(
    undo: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    # Settled - a second pass would decide the same - and still an error: the
    # subject is somebody else's now while the reconciliation Argus suspended
    # stays suspended, which a person has to decide about.
    some_application = "io-shop"
    some_detail = "was left as they set it - the reconciliation Argus suspended still stands"
    undo.return_value = UndoAttempt(
        subject=some_application, outcome=Undone.LEFT_STANDING, detail=some_detail
    )

    Scenario() \
        .given(
            an_incident_that_changed := _an_incident_that_changed(
                _an_undo_descriptor_for(_DONT_CARE_FLAG))
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_changed),
                undo=undo,
                record_undone=_kept_nowhere,
                **_unwound_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, _THE_UNWIND, logging.ERROR,
                                  "change left standing",
                                  values={"subject": some_application, "detail": some_detail})
        )


@pytest.mark.unit
@pytest.mark.parametrize("outcome",
                         [Undone.RESTORED, Undone.LEFT_AS_FOUND, Undone.NOT_ESTABLISHED],
                         ids=["restored", "left-as-found", "not-established"])
def test_what_the_unwind_did_with_a_change_is_kept_on_its_row(
    outcome: Undone, undo: MagicMock
) -> None:
    # The walk page shows a change by its row. Said only on the timeline, a
    # change a withdrawal put back read on the list of candidates as the step
    # that stopped. And a second pass asks the row before putting a change back.
    kept: list[tuple[str, Undone]] = []
    undo.return_value = UndoAttempt(subject=_DONT_CARE_FLAG, outcome=outcome,
                                    detail="dont care")

    Scenario() \
        .given(
            a_change := _a_taken_action_carrying(_an_undo_descriptor_for(_DONT_CARE_FLAG))
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_change]),
                undo=undo,
                record_undone=_keeping(kept),
                **_unwound_with()
            )
        ) \
        .then(
            _what_was_kept_is(kept, [(a_change.id, outcome)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("reconciliation_put_back", [True, False, None],
                         ids=["its-reconciliation-came-back", "its-reconciliation-did-not",
                              "nobody-can-say"])
def test_whether_the_unwind_restored_a_change_s_reconciliation_is_kept_on_its_row(
    *, reconciliation_put_back: bool | None, undo: MagicMock
) -> None:
    # A put-back with two halves is not established where either fails, and
    # the outcome alone cannot say which remains: kept beside it, so the
    # account does not name a stopped sync the unwind resumed.
    kept: list[tuple[str, Undone, bool | None]] = []
    undo.return_value = UndoAttempt(subject=_DONT_CARE_FLAG, outcome=Undone.NOT_ESTABLISHED,
                                    detail="dont care",
                                    reconciliation_put_back=reconciliation_put_back)

    Scenario() \
        .given(
            a_change := _a_taken_action_carrying(_an_undo_descriptor_for(_DONT_CARE_FLAG))
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_change]),
                undo=undo,
                record_undone=_keeping_whether_its_reconciliation_came_back(kept),
                **_unwound_with()
            )
        ) \
        .then(
            _what_was_kept_is(kept, [(a_change.id, Undone.NOT_ESTABLISHED,
                                      reconciliation_put_back)])
        )


@pytest.mark.unit
def test_a_row_no_undo_was_asked_of_is_kept_saying_nothing_of_its_reconciliation() -> None:
    # Nothing was put back, so nothing answered about a sync.
    kept: list[tuple[str, Undone, bool | None]] = []

    Scenario() \
        .given(
            rows_no_undo_is_asked_of := [
                *_an_incident_that_discarded_cached_figures("io-shop"),
                _a_taken_action_carrying(None)
            ]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(rows_no_undo_is_asked_of),
                undo=_an_undo_never_asked(),
                record_undone=_keeping_whether_its_reconciliation_came_back(kept),
                **_unwound_with()
            )
        ) \
        .then(
            _what_was_kept_is(kept, [
                (rows_no_undo_is_asked_of[0].id, Undone.NO_UNDO_WAS_OWED, None),
                (rows_no_undo_is_asked_of[1].id, Undone.NOT_ESTABLISHED, None)
            ])
        )


@pytest.mark.unit
def test_a_change_owing_nothing_back_is_kept_as_owing_nothing() -> None:
    kept: list[tuple[str, Undone]] = []

    Scenario() \
        .given(
            an_incident_that_discarded := (
                _an_incident_that_discarded_cached_figures("io-shop")
            )
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_discarded),
                undo=_an_undo_never_asked(),
                record_undone=_keeping(kept),
                **_unwound_with()
            )
        ) \
        .then(
            _what_was_kept_is(kept, [(an_incident_that_discarded[0].id,
                                      Undone.NO_UNDO_WAS_OWED)])
        )


@pytest.mark.unit
def test_a_change_with_nothing_kept_to_undo_it_is_kept_as_not_established() -> None:
    kept: list[tuple[str, Undone]] = []

    Scenario() \
        .given(
            a_change_that_kept_nothing := _a_taken_action_carrying(None)
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_change_that_kept_nothing]),
                undo=_an_undo_never_asked(),
                record_undone=_keeping(kept),
                **_unwound_with()
            )
        ) \
        .then(
            _what_was_kept_is(kept, [(a_change_that_kept_nothing.id, Undone.NOT_ESTABLISHED)])
        )


@pytest.mark.unit
def test_a_row_the_unwind_passes_over_is_left_as_it_was() -> None:
    # One the walk settled already says what became of it, and one that
    # changed nothing has nothing to say: writing either would put an answer
    # on a row that no undo here gave.
    kept: list[tuple[str, Undone]] = []

    Scenario() \
        .given(
            rows_passed_over := [
                _a_taken_action_carrying(_an_undo_descriptor_for(_DONT_CARE_FLAG),
                                         undone=Undone.RESTORED),
                _a_taken_action_carrying(None, progress=ActionProgress.NOT_PERFORMED)
            ]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(rows_passed_over),
                undo=_an_undo_never_asked(),
                record_undone=_keeping(kept),
                **_unwound_with()
            )
        ) \
        .then(
            _what_was_kept_is(kept, [])
        )


@pytest.mark.unit
def test_each_change_is_put_back_while_acting_for_the_row_that_made_it(
    undo: MagicMock
) -> None:
    # Every write a putting back makes is marked with the row of the action it
    # puts back, so the platform's object names the row that says both what was
    # done to it and what undid it.
    happened: list[str] = []
    a_first_change = _a_taken_action_carrying(_an_undo_descriptor_for("monthly-spend-feature"))
    a_second_change = _a_taken_action_carrying(_an_undo_descriptor_for("checkout-kill-switch"))
    undo.side_effect = _undoing_noted_into(happened)

    Scenario() \
        .given(
            an_incident := [a_first_change, a_second_change]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=undo,
                record_undone=_kept_nowhere,
                **_unwound_with(acting_for=_acting_for_noted_into(happened))
            )
        ) \
        .then(
            happened_in_order(happened, [
                f"acting for {a_first_change.id}",
                "put back monthly-spend-feature",
                f"no longer acting for {a_first_change.id}",
                f"acting for {a_second_change.id}",
                "put back checkout-kill-switch",
                f"no longer acting for {a_second_change.id}"
            ])
        )


@pytest.mark.unit
def test_each_change_is_put_back_under_the_incident_s_receipts(undo: MagicMock) -> None:
    # A withdrawal's put-backs are writes like any other, and the last calls an
    # incident makes: each is filed under the incident it puts back, into the
    # recorder the unwind is given.
    undo.return_value = _restored("dont care")
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            an_incident_that_changed := _an_incident_that_changed(
                _an_undo_descriptor_for("monthly-spend-feature"),
                _an_undo_descriptor_for("checkout-kill-switch"))
        ) \
        .when(
            lambda: unwind_incident(
                _SOME_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_that_changed),
                undo=undo,
                record_undone=_kept_nowhere,
                **_unwound_with(recorder=receipts.take)
            )
        ) \
        .then(
            _each_put_back_was_handed_the_receipts_of(_SOME_INCIDENT_ID, undo, receipts)
        )


# How far a row got where nobody can say what became of its change - the last of
# them with what its attempt left on the way not known either.
_NOBODY_CAN_ACCOUNT_FOR_IT = [
    pytest.param(ActionProgress.CLAIMED, id="claimed"),
    pytest.param(ActionProgress.UNKNOWN, id="unknown"),
    pytest.param(ActionProgress.NOT_PERFORMED, id="not-made-as-far-as-anybody-knows")
]


@pytest.mark.unit
@pytest.mark.parametrize("progress", _NOBODY_CAN_ACCOUNT_FOR_IT)
@pytest.mark.parametrize("something_was_kept", [False, True],
                         ids=["nothing-kept", "something-kept"])
def test_a_change_nobody_can_account_for_is_asked_after_rather_than_put_back(
    progress: ActionProgress, undo_unaccounted: MagicMock, published: list[IncidentEvent],
    *, something_was_kept: bool
) -> None:
    # Its plan is what Argus set out to do. Put back as though it had been done,
    # a change that never landed would be written over whoever changed the
    # subject instead. What the row keeps as left behind goes with it: a refusal
    # said that much was there.
    some_flag = "monthly-spend-feature"
    the_plan = _a_plan_to_change(some_flag)
    what_was_kept = _an_undo_descriptor_for(some_flag) if something_was_kept else None
    what_came_of_it = _restored(some_flag)
    undo_unaccounted.return_value = what_came_of_it

    Scenario() \
        .given(
            an_incident := [_a_taken_action_carrying(what_was_kept, progress=progress,
                                                     planned=the_plan)]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with(undo_unaccounted=undo_unaccounted)
            )
        ) \
        .then(all_of(
            _it_was_asked_after(undo_unaccounted, the_plan, what_was_kept),
            _one_change_was_reported(published),
            _the_report_is_about(published, some_flag),
            _the_report_names(published, what_came_of_it.outcome),
            _the_report_says(published, what_came_of_it.detail)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("progress",
                         [ActionProgress.PERFORMED, ActionProgress.PUTTING_BACK,
                          ActionProgress.NOT_PERFORMED],
                         ids=["made", "owed-back", "only-what-it-left-on-the-way"])
def test_a_change_that_is_accounted_for_is_put_back_without_being_asked_after(
    progress: ActionProgress, undo: MagicMock
) -> None:
    # Its row says what is out there, so nothing has to be asked - and one asked
    # after here fails the case.
    some_change = _an_undo_descriptor_for("monthly-spend-feature")
    undo.return_value = _restored("dont care")

    Scenario() \
        .given(
            an_incident := [_a_taken_action_carrying(
                some_change, progress=progress, left_behind_known=True,
                planned=_a_plan_to_change("monthly-spend-feature"))]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=undo,
                record_undone=_kept_nowhere,
                **_unwound_with()
            )
        ) \
        .then(
            _the_changes_put_back(undo, some_change)
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", _NOBODY_CAN_ACCOUNT_FOR_IT)
def test_a_claim_with_no_plan_is_passed_over(
    progress: ActionProgress, published: list[IncidentEvent]
) -> None:
    # No write goes out before its plan is on the claim, so nothing was changed,
    # and a line saying something may have been would send a person to look.
    Scenario() \
        .given(
            an_incident := [_a_taken_action_carrying(None, progress=progress, planned=None)]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=_an_undo_never_asked(),
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _nothing_was_reported(published)
        )


@pytest.mark.unit
def test_a_change_is_asked_after_while_acting_for_the_row_that_planned_it(
    undo_unaccounted: MagicMock
) -> None:
    # The write tier tells Argus's change from a person's by the mark of the
    # action it is asked for. Acting for none, it would find no change of Argus's
    # wherever it looked.
    happened: list[str] = []
    the_change = _a_taken_action_carrying(None, progress=ActionProgress.CLAIMED,
                                          planned=_a_plan_to_change("monthly-spend-feature"))

    def asking_noted(*dont_care: object, **dont_care_keywords: object) -> UndoAttempt:
        happened.append("asked after it")

        return _restored("dont care")

    undo_unaccounted.side_effect = asking_noted

    Scenario() \
        .given(
            an_incident := [the_change]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=_an_undo_never_asked(),
                record_undone=_kept_nowhere,
                **_unwound_with(undo_unaccounted=undo_unaccounted,
                                acting_for=_acting_for_noted_into(happened))
            )
        ) \
        .then(
            happened_in_order(happened, [
                f"acting for {the_change.id}",
                "asked after it",
                f"no longer acting for {the_change.id}"
            ])
        )


@pytest.mark.unit
def test_a_change_is_asked_after_under_the_incident_s_receipts(
    undo_unaccounted: MagicMock
) -> None:
    undo_unaccounted.return_value = _restored("dont care")
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            an_incident := [_a_taken_action_carrying(
                None, progress=ActionProgress.CLAIMED,
                planned=_a_plan_to_change("monthly-spend-feature"))]
        ) \
        .when(
            lambda: unwind_incident(
                _SOME_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=_an_undo_never_asked(),
                record_undone=_kept_nowhere,
                **_unwound_with(undo_unaccounted=undo_unaccounted, recorder=receipts.take)
            )
        ) \
        .then(
            _each_put_back_was_handed_the_receipts_of(_SOME_INCIDENT_ID, undo_unaccounted,
                                                      receipts)
        )


@pytest.mark.unit
def test_a_change_found_never_made_is_kept_as_owing_nothing_and_not_logged_as_put_back(
    undo_unaccounted: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    # Kept on the row, so the next pass passes over it. And a log saying it was
    # put back would be read as saying there had been a change to put back.
    some_flag = "monthly-spend-feature"
    some_detail = "was found without the change"
    undo_unaccounted.return_value = UndoAttempt(
        subject=some_flag, outcome=Undone.NO_UNDO_WAS_OWED, detail=some_detail
    )
    kept: list[tuple[str, Undone]] = []
    the_change = _a_taken_action_carrying(None, progress=ActionProgress.CLAIMED,
                                          planned=_a_plan_to_change(some_flag))

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            an_incident := [the_change]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident),
                undo=_an_undo_never_asked(),
                record_undone=_keeping(kept),
                **_unwound_with(undo_unaccounted=undo_unaccounted)
            )
        ) \
        .then(all_of(
            _what_was_kept_is(kept, [(the_change.id, Undone.NO_UNDO_WAS_OWED)]),
            one_record_was_logged(caplog, _THE_UNWIND, logging.INFO,
                                  "change not found, so nothing was put back",
                                  values={"subject": some_flag, "detail": some_detail})
        ))


# What a case files through the receipts the undo was handed, to see where they
# lead: a tool, and nothing it asked or was told.
_A_PROBE = "a-probe"
_SOME_INCIDENT_ID = "2b9d4f1e-7c3a-4e8b-a6d5-0f1e2c3b4a59"


def _each_put_back_was_handed_the_receipts_of(incident_id: str,
                                              undo: MagicMock,
                                              receipts: Kept[ReplayEntry]) -> Assertion[None]:
    """That every put-back was handed receipts filing into the unwind's recorder
    under this incident - seen by filing one through each and reading where it
    went."""
    def assertion(_unwound: None) -> bool:
        handed = [asked.kwargs.get("replay") for asked in undo.call_args_list]

        if not handed or not all(isinstance(one, Replay) for one in handed):
            raise AssertionError(f"Expected every put-back handed receipts, got {handed}.")

        for one in handed:
            cast(Replay, one).record(call_type=CallType.MCP, target=_A_PROBE,
                                     request={}, response={})
        filed = [entry.incident_id for entry in receipts.taken]

        if filed != [incident_id] * len(handed):
            raise AssertionError(
                f"Expected the receipts handed to file under [{incident_id}] into the "
                f"unwind's recorder, they filed {filed}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_row_no_undo_is_asked_of_is_acted_for_by_nobody() -> None:
    # Nothing is written for it, so nothing is marked - and an action acted for
    # with nothing written would put its id on whatever was asked next.
    happened: list[str] = []

    Scenario() \
        .given(
            rows_no_undo_is_asked_of := [
                *_an_incident_that_discarded_cached_figures("io-shop"),
                _a_taken_action_carrying(None),
                _a_taken_action_carrying(None, progress=ActionProgress.NOT_PERFORMED)
            ]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(rows_no_undo_is_asked_of),
                undo=_an_undo_never_asked(),
                record_undone=_kept_nowhere,
                **_unwound_with(acting_for=_acting_for_noted_into(happened))
            )
        ) \
        .then(
            happened_in_order(happened, [])
        )


class _UnwoundWith(TypedDict):
    """What an incident is unwound with, beside what it recorded, how each change
    is put back and where what became of it is kept."""

    undo_unaccounted: unwinding.UndoUnaccountedChange
    acting_for: unwinding.ActingFor
    recorder: Recorder


class _Instead(TypedDict, total=False):
    """Any of `_UnwoundWith`, named by a case that unwinds with it instead."""

    undo_unaccounted: unwinding.UndoUnaccountedChange
    acting_for: unwinding.ActingFor
    recorder: Recorder


def _unwound_with(**instead: Unpack[_Instead]) -> _UnwoundWith:
    """What an incident is unwound with, as a case about something else needs it:
    no change that has to be asked after, so one that is fails the case; acting
    for whichever change is put back; and a recorder whose receipts nobody reads.
    A case names what it unwinds with instead."""
    built = _UnwoundWith(undo_unaccounted=_asking_after_no_change(),
                         acting_for=_acting_for_whichever,
                         recorder=create_autospec(Recorder, instance=True))
    built.update(instead)

    return built


def _acting_for_whichever(dont_care_action_id: str) -> AbstractContextManager[None]:
    """Where a case about something else acts for the change being put back."""
    return nullcontext()


def _acting_for_noted_into(
    happened: list[str]
) -> Callable[[str], AbstractContextManager[None]]:
    """Acts for whichever row it is handed, noting into `happened` when each
    began and ended."""
    @contextmanager
    def acting_for(action_id: str) -> Generator[None]:
        happened.append(f"acting for {action_id}")

        try:
            yield
        finally:
            happened.append(f"no longer acting for {action_id}")

    return acting_for


def _undoing_noted_into(happened: list[str]) -> Callable[..., UndoAttempt]:
    """An undo that puts each flag back, noting into `happened` when it did."""
    def undoing(undo_descriptor: UndoDescriptor, /, **dont_care_keywords: object) -> UndoAttempt:
        flag = undo_descriptor.flag if isinstance(undo_descriptor, FlagUndo) else None
        happened.append(f"put back {flag}")

        return _restored(str(flag))

    return undoing


def _kept_nowhere(dont_care_action_id: str, dont_care_said: ChangeUndone, /, *,
                  reconciliation_put_back: bool | None) -> None:
    """Where a case about neither the row nor the line keeps what the unwind
    did."""


def _saying_into(published: list[IncidentEvent]) -> unwinding.RecordUndone:
    """Where a case about what is said keeps the line, and nothing else."""
    def record_undone(dont_care_action_id: str, said: ChangeUndone, /, *,
                      reconciliation_put_back: bool | None) -> None:
        published.append(said)

    return record_undone


def _keeping(kept: list[tuple[str, Undone]]) -> unwinding.RecordUndone:
    """Where a case about the row keeps which row, and what it was kept as."""
    def record_undone(action_id: str, said: ChangeUndone, /, *,
                      reconciliation_put_back: bool | None) -> None:
        kept.append((action_id, said.outcome))

    return record_undone


def _keeping_whether_its_reconciliation_came_back(
    kept: list[tuple[str, Undone, bool | None]]
) -> unwinding.RecordUndone:
    """Where a case about the row keeps which row, what it was kept as, and
    whether the sync Argus suspended was said to have come back."""
    def record_undone(action_id: str, said: ChangeUndone, /, *,
                      reconciliation_put_back: bool | None) -> None:
        kept.append((action_id, said.outcome, reconciliation_put_back))

    return record_undone


def _an_undo_never_asked() -> unwinding.UndoChange:
    """For the rows no undo is asked of: a call is a question about a change
    there is nothing to act on."""
    def undo(undo_descriptor: UndoDescriptor, /, *,
             replay: Replay | None = None) -> UndoAttempt:
        raise AssertionError(f"Expected no undo to be asked, got [{undo_descriptor}].")

    return undo


def _asking_after_no_change() -> unwinding.UndoUnaccountedChange:
    """For an incident whose every change is accounted for: a call is a question
    about one whose row already says what became of it."""
    def undo_unaccounted(planned: Planned[UndoDescriptor], dont_care_kept: UndoDescriptor | None,
                         /, *, replay: Replay) -> UndoAttempt:
        raise AssertionError(f"Expected no change to be asked after, got [{planned}].")

    return undo_unaccounted


def _it_was_asked_after(undo_unaccounted: MagicMock,
                        planned: Planned[UndoDescriptor],
                        kept: UndoDescriptor | None) -> Assertion[None]:
    """Asked after once: on this plan, and with this kept as left behind."""
    def assertion(_unwound: None) -> bool:
        asked = [call.args for call in undo_unaccounted.call_args_list]

        if asked != [(planned, kept)]:
            raise AssertionError(
                f"Expected the change to be asked after once, on [{planned}] with [{kept}] "
                f"kept, got {asked}."
            )

        return True

    return assertion


def _what_was_kept_is(kept: Sequence[tuple[object, ...]],
                      expected: Sequence[tuple[object, ...]]) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        if kept != expected:
            raise AssertionError(
                f"Expected the rows to keep {expected}, they kept {kept}."
            )

        return True

    return assertion


def _the_changes_put_back(undo: MagicMock,
                          *expected: UndoDescriptor) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        attempted = [call.args[0] for call in undo.call_args_list]

        if attempted != list(expected):
            raise AssertionError(
                f"Expected the changes {expected} to be put back, got {attempted}."
            )

        return True

    return assertion


def _nothing_was_undone(undo: MagicMock) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        if undo.call_count:
            raise AssertionError(
                f"Expected nothing to be put back, got "
                f"{[call.args[0] for call in undo.call_args_list]}."
            )

        return True

    return assertion


def _nothing_was_reported(published: list[IncidentEvent]) -> Assertion[None]:
    """A change nobody made leaves nothing to say about it. An event here would
    put a restore on the timeline for a flag that was never set."""
    def assertion(_unwound: None) -> bool:
        if _the_changes_undone_in(published):
            raise AssertionError(
                f"Expected nothing to be published, got "
                f"{[event.kind for event in published]}."
            )

        return True

    return assertion


def _one_change_was_reported(published: list[IncidentEvent]) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        reported = _the_changes_undone_in(published)

        if len(reported) != 1:
            raise AssertionError(
                f"Expected one change to be reported, got [{len(reported)}]."
            )

        return True

    return assertion


def _the_report_says(published: list[IncidentEvent], detail: str) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        said = _the_changes_undone_in(published)[0].detail

        if said != detail:
            raise AssertionError(
                f"Expected the report to read [{detail!r}], got [{said!r}]."
            )

        return True

    return assertion


def _the_report_begins(published: list[IncidentEvent], words: str) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        said = _the_changes_undone_in(published)[0].detail

        if not said.startswith(words):
            raise AssertionError(
                f"Expected the report to begin [{words}], got [{said}]."
            )

        return True

    return assertion


def _the_report_names(published: list[IncidentEvent],
                      outcome: Undone) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        reported = _the_changes_undone_in(published)[0].outcome

        if reported is not outcome:
            raise AssertionError(
                f"Expected the report to name [{outcome}], got [{reported}]."
            )

        return True

    return assertion


def _the_report_is_about(published: list[IncidentEvent],
                         flag: str) -> Assertion[None]:
    """The subject travels with the answer: an unwind reports several of these
    at once, and a reader has to be able to tell which is which."""
    def assertion(_unwound: None) -> bool:
        about = _the_changes_undone_in(published)[0].subject

        if about != flag:
            raise AssertionError(
                f"Expected the report to be about [{flag}], got [{about}]."
            )

        return True

    return assertion


def _both_changes_were_attempted(undo: MagicMock) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        if undo.call_count != 2:
            raise AssertionError(
                f"Expected both changes to be attempted, got [{undo.call_count}]."
            )

        return True

    return assertion


def _both_were_reported(published: list[IncidentEvent]) -> Assertion[None]:
    def assertion(_unwound: None) -> bool:
        reported = _the_changes_undone_in(published)

        if len(reported) != 2:
            raise AssertionError(
                f"Expected both attempts to be reported, got [{len(reported)}]."
            )

        return True

    return assertion


def _the_changes_undone_in(published: list[IncidentEvent]) -> list[ChangeUndone]:
    """Only the restores, in the order they were published.

    Read here rather than in five assertions: every claim below starts by
    holding these, and a filter written five times is five chances to disagree
    about what counts.
    """
    return [event for event in published if isinstance(event, ChangeUndone)]


def _restored(flag: str) -> UndoAttempt:
    return UndoAttempt(
        subject=flag, outcome=Undone.RESTORED, detail=f"flag [{flag}] was put back"
    )


def _an_undo_descriptor_for(flag: str, *, was_enabled: bool = True) -> UndoDescriptor:
    return FlagUndo(
        flag=flag,
        was_enabled=was_enabled,
        environment="production"
    )


def _an_incident_that_changed(*descriptors: UndoDescriptor) -> list[TakenAction]:
    return [_a_taken_action_carrying(descriptor) for descriptor in descriptors]


def _an_incident_whose_taken_action_carries_no_descriptor() -> list[TakenAction]:
    """An attempt that ended before its action was done - so nothing to keep."""
    return [_a_taken_action_carrying(None, progress=ActionProgress.NOT_PERFORMED)]


def _an_incident_that_discarded_cached_figures(
    service: str, progress: ActionProgress = ActionProgress.PERFORMED,
    *, left_behind_known: bool = False
) -> list[TakenAction]:
    """The one kind of action that changed something persistent and recorded no
    way back.

    `has_a_way_back` is false here for the reason it is false for a restart, and
    the two are not the same situation: a restart changed nothing, and this
    changed something whose old value nobody should want written in again. Which
    of them a row is is the type, which is why this builder sets one where
    `_a_taken_action_carrying` does not have to.
    """
    return [
        TakenAction(
            id=new_id(),
            incident_id=_DONT_CARE_INCIDENT_ID,
            hypothesis_id=new_id(),
            type="discard-cache-entries",
            subject=service,
            has_a_way_back=False,
            undo_descriptor=None,
            outcome=_DONT_CARE_VERDICT,
            taken_at=datetime.now(UTC),
            progress=progress,
            left_behind_known=left_behind_known
        )
    ]


def _an_incident_that_restarted() -> list[TakenAction]:
    """A restart that was made: no way back, and nothing kept, as the claim
    records every restart."""
    return [
        TakenAction(
            id=new_id(),
            incident_id=_DONT_CARE_INCIDENT_ID,
            hypothesis_id=new_id(),
            type=RESTART_SERVICE,
            subject=_DONT_CARE_SERVICE,
            has_a_way_back=False,
            undo_descriptor=None,
            outcome=_DONT_CARE_VERDICT,
            taken_at=datetime.now(UTC),
            progress=ActionProgress.PERFORMED
        )
    ]


def _reading(recorded: Sequence[TakenAction | UnreadableAction]) -> unwinding.TakenActionsOf:
    """The incident's own changes, as the unwind asks for them."""
    def taken_actions_of(_incident_id: str) -> Sequence[TakenAction | UnreadableAction]:
        return recorded

    return taken_actions_of


def _an_incident_of(
    *recorded: TakenAction | UnreadableAction
) -> list[TakenAction | UnreadableAction]:
    """An incident's own changes, whether or not each can be read."""
    return list(recorded)


def _an_unreadable_change_to(flag: str,
                             *,
                             newer: bool = False,
                             has_a_way_back: bool = True,
                             keeps_a_put_back: bool = True,
                             progress: ActionProgress | None = ActionProgress.PERFORMED,
                             undone: Undone | None = None,
                             undone_is_unknown: bool = False,
                             why: str = "dont care") -> UnreadableAction:
    """A change whose row could not be read - one a newer Argus wrote, where
    `newer`, and otherwise one nobody can read."""
    return UnreadableAction(
        id=new_id(),
        subject=flag,
        has_a_way_back=has_a_way_back,
        keeps_a_put_back=keeps_a_put_back,
        progress=progress,
        undone=undone,
        undone_is_unknown=undone_is_unknown,
        unreadable=Unreadable(why=why, newer=newer)
    )


def _a_taken_action_carrying(undo_descriptor: UndoDescriptor | None,
                             progress: ActionProgress = ActionProgress.PERFORMED,
                             undone: Undone | None = None,
                             *,
                             planned: Planned[UndoDescriptor] | None = None,
                             left_behind_known: bool = False
                             ) -> TakenAction:
    return TakenAction(
        id=new_id(),
        incident_id=_DONT_CARE_INCIDENT_ID,
        hypothesis_id=new_id(),
        type="revert-feature-flag",
        subject=_DONT_CARE_FLAG,
        has_a_way_back=True,
        undo_descriptor=undo_descriptor,
        outcome=_DONT_CARE_VERDICT,
        taken_at=datetime.now(UTC),
        progress=progress,
        undone=undone,
        planned=planned,
        left_behind_known=left_behind_known
    )


def _a_plan_to_change(flag: str) -> Planned[UndoDescriptor]:
    """What a claim says it was about to do to a flag, as its row holds it."""
    return Planned(descriptor=_an_undo_descriptor_for(flag), since=datetime.now(UTC))


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.PUTTING_BACK, ActionProgress.PERFORMED],
                         ids=["completed-while-owed-back", "completed-from-made"])
def test_a_refuted_change_whose_put_back_never_ran_is_put_back(
    progress: ActionProgress, undo: MagicMock, published: list[IncidentEvent]
) -> None:
    # Refuted, and the incident withdrawn before the walk's own put-back ran -
    # its row still owing it, or left at made where the write saying it was
    # owed failed. Nothing has settled it either way, so the withdrawal puts
    # it back: the one thing that will.
    some_change = _an_undo_descriptor_for("monthly-spend-feature")
    undo.return_value = _restored("dont care")

    Scenario() \
        .given(
            an_incident_owing_a_put_back := [_a_taken_action_carrying(some_change,
                                                                      progress=progress)]
        ) \
        .when(
            lambda: unwind_incident(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(an_incident_owing_a_put_back),
                undo=undo,
                record_undone=_saying_into(published),
                **_unwound_with()
            )
        ) \
        .then(
            _the_changes_put_back(undo, some_change)
        )


# What every change nobody tried to put back is said with, whatever it was.
_NOT_TRIED = "this time Argus did not try to put it back"


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "left_behind_known", "said"), [
    pytest.param(ActionProgress.PERFORMED, True,
                 "was changed, and the change may still stand", id="made"),
    pytest.param(ActionProgress.CLAIMED, False,
                 "may have been changed, and the change may still stand", id="claimed"),
    # The provider took it and it was never seen in effect. A flag suspends
    # nothing, so what its row keeps is the change itself.
    pytest.param(ActionProgress.NOT_PERFORMED, True,
                 "was changed, and the change may still stand", id="never-seen-in-effect")
])
def test_a_change_nobody_tried_to_put_back_is_said_as_one_that_may_still_stand(
    progress: ActionProgress, said: str, published: list[IncidentEvent],
    caplog: pytest.LogCaptureFixture, *, left_behind_known: bool
) -> None:
    # Not that it was not put back: an earlier claim may have put it back, and
    # stopped before its row said so.
    some_change = _an_undo_descriptor_for(_DONT_CARE_FLAG)

    Scenario() \
        .given(
            a_change := _a_taken_action_carrying(
                some_change, progress=progress, left_behind_known=left_behind_known,
                planned=_a_plan_to_change(_DONT_CARE_FLAG))
        ) \
        .when(
            lambda: say_what_may_still_stand(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_change]),
                record_undone=_saying_into(published)
            )
        ) \
        .then(all_of(
            _one_change_was_reported(published),
            _the_report_names(published, Undone.NOT_ESTABLISHED),
            _the_report_says(published, f"{said}: {_NOT_TRIED}"),
            one_record_was_logged(caplog, _THE_UNWIND, logging.ERROR, "change may still stand",
                                  values={"subject": _DONT_CARE_FLAG})
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "left_behind_known", "said"), [
    pytest.param(ActionProgress.PERFORMED, True,
                 "was changed, and the change may still stand", id="made"),
    pytest.param(ActionProgress.CLAIMED, False,
                 "may have been changed, and the change may still stand", id="claimed")
])
@pytest.mark.parametrize(("was_reconciling_itself", "of_its_sync"), [
    pytest.param(True, ", and its automated sync may still be suspended", id="syncing-itself"),
    # Stopped by somebody else, before Argus came.
    pytest.param(False, "", id="stopped-already")
])
def test_a_change_to_a_deployment_that_may_still_stand_is_said_with_the_sync_stopped_for_it(
    progress: ActionProgress, said: str, of_its_sync: str, published: list[IncidentEvent],
    *, left_behind_known: bool, was_reconciling_itself: bool
) -> None:
    # Whoever puts the change back by hand sees it fixed, and nothing shipped
    # afterwards arrives. No write-up follows, so nothing else tells them why.
    some_change = ReplicaUndo(application=_DONT_CARE_FLAG, was_replicas=1,
                              was_reconciling_itself=was_reconciling_itself,
                              replicas_asked_for=2)

    Scenario() \
        .given(
            a_change := _a_taken_action_carrying(
                some_change, progress=progress, left_behind_known=left_behind_known,
                planned=Planned(descriptor=some_change, since=datetime.now(UTC)))
        ) \
        .when(
            lambda: say_what_may_still_stand(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_change]),
                record_undone=_saying_into(published)
            )
        ) \
        .then(all_of(
            _the_report_names(published, Undone.NOT_ESTABLISHED),
            _the_report_says(published, f"{said}{of_its_sync}: {_NOT_TRIED}")
        ))


@pytest.mark.unit
def test_an_action_never_performed_that_left_its_sync_suspended_is_said_as_that(
    published: list[IncidentEvent]
) -> None:
    # The platform was lost after the suspension. The deployment is as it was, and
    # receives nothing anybody ships to it, which is what somebody has to look at.
    what_it_left = ReplicaUndo(application=_DONT_CARE_FLAG, was_replicas=1,
                               was_reconciling_itself=True, replicas_asked_for=2)

    Scenario() \
        .given(
            an_action_never_performed := _a_taken_action_carrying(
                what_it_left, progress=ActionProgress.NOT_PERFORMED, left_behind_known=True)
        ) \
        .when(
            lambda: say_what_may_still_stand(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([an_action_never_performed]),
                record_undone=_saying_into(published)
            )
        ) \
        .then(all_of(
            _the_report_names(published, Undone.NOT_ESTABLISHED),
            _the_report_says(published, f"was not changed, but its automated sync may still be "
                                        f"suspended: {_NOT_TRIED}")
        ))


@pytest.mark.unit
def test_a_change_already_said_not_to_be_established_is_not_said_to_stand_again(
    published: list[IncidentEvent]
) -> None:
    # The unwind tries it again, and here nothing is tried: each claim after this
    # one would add the same line. One nothing was kept for is said by either, so
    # it is asked here too.
    some_change = _an_undo_descriptor_for(_DONT_CARE_FLAG)

    Scenario() \
        .given(
            changes_already_said := _an_incident_of(
                _a_taken_action_carrying(some_change, undone=Undone.NOT_ESTABLISHED),
                _a_taken_action_carrying(None, undone=Undone.NOT_ESTABLISHED),
                _an_unreadable_change_to(_DONT_CARE_FLAG, undone=Undone.NOT_ESTABLISHED)
            )
        ) \
        .when(
            lambda: say_what_may_still_stand(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading(changes_already_said),
                record_undone=_saying_into(published)
            )
        ) \
        .then(
            _nothing_was_reported(published)
        )


@pytest.mark.unit
def test_a_change_a_newer_argus_wrote_is_said_and_waited_for_by_nobody_once_nothing_is_put_back(
    published: list[IncidentEvent]
) -> None:
    # A later try would put nothing back either, so the run is not kept waiting
    # for the worker that could read it.
    Scenario() \
        .given(
            a_newer_change := _an_unreadable_change_to(_DONT_CARE_FLAG, newer=True)
        ) \
        .when(
            lambda: say_what_may_still_stand(
                _DONT_CARE_INCIDENT_ID,
                taken_actions_of=_reading([a_newer_change]),
                record_undone=_saying_into(published)
            )
        ) \
        .then(all_of(
            _one_change_was_reported(published),
            _the_report_names(published, Undone.NOT_ESTABLISHED)
        ))
