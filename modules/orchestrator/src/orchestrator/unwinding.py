"""Putting back everything an incident changed, once nobody wants it walked -
or, where putting it back may be what ends the worker, saying what may still
stand.

The other half of a withdrawal. Marking the incident stops the walk; this makes
stopping honest - a walk halted mid-flight has production in a state it chose
for a reason that no longer applies, and nobody but Argus knows what that state
replaced.

The undo itself belongs to `mitigation`, which is where knowing how to put
a flag back belongs. What lives here is the process: which changes, in what
order, and where the answers are written down - none of which an agent can
decide, because all three need the records and the single writer that holds
them.

The pass that only says (`say_what_may_still_stand`) is here beside it because
the two read an incident's changes alike, and differ in what they do about one
that has a way back.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from core.replay import Recorder, Replay
from core.stored import NewerShape
from incident_events import ChangeUndone
from incident_record import (
    PublisherFor,
    events_into_connection,
    incident_reads_over,
    publish_beside,
    the_walks_writes_on,
)
from mitigation import UndoAttempt
from mitigation_contract import (
    FlagUndo,
    Leaves,
    Planned,
    TakenAction,
    UndoDescriptor,
    Undone,
    UnreadableAction,
    said_of_its_sync,
    the_identity_recorded,
    the_kind,
)
from postgres import Connections

logger = logging.getLogger(__name__)

# Where the incident's own changes are read from. A seam because the process
# this module is about - every change, in order, each one recorded - is
# assertable without a database behind it, and is the whole of what can go
# wrong here. Each in its place, one that cannot be read included, because what
# cannot be put back has to be said.
type TakenActionsOf = Callable[[str], Sequence[TakenAction | UnreadableAction]]


class RecordUndone(Protocol):
    """What the unwind did with one change, kept on the change's row (by its
    id) and said, as one write - with whether the put-back left the
    reconciliation Argus suspended as Argus found it, kept on the row beside the
    line rather than in it: the line's words already say which half remains. A
    seam for the reason the reading is one."""

    def __call__(self, action_id: str, said: ChangeUndone, /, *,
                 reconciliation_put_back: bool | None) -> None: ...


# Which action the changes made inside it are for, by its row's id, so the write
# tier marks a put-back as the action it puts back. The process's `Holding`.
type ActingFor = Callable[[str], AbstractContextManager[None]]

# What leaves a change needing nothing more from an unwind, whichever undo
# wrote it - the walk's own after a refutation, or an earlier unwind: the change
# restored, left as it was found, changed since - with Argus's suspension of
# reconciliation still standing or not - or owing nothing back. Left standing is
# settled because a second pass would find the subject changed still and decide
# the same; what it leaves is a person's to decide, not another pass's. Not
# `NOT_ESTABLISHED`, which is a change that may still be out there.
_SETTLED = frozenset({
    Undone.RESTORED, Undone.LEFT_AS_FOUND, Undone.LEFT_STANDING, Undone.NO_UNDO_WAS_OWED
})


class UndoChange(Protocol):
    """One recorded change, put back where it is still Argus's to put back -
    each call it makes keeping a receipt in `replay`. Required, so an unwind
    that forgot the incident's receipts is a type error."""

    def __call__(self,
                 undo_descriptor: UndoDescriptor,
                 /,
                 *,
                 replay: Replay) -> UndoAttempt: ...


class UndoUnaccountedChange(Protocol):
    """A change nobody can account for, asked after on its plan before anything
    of it is put back - with what the row keeps as left behind, where it keeps
    anything.

    Beside `UndoChange` rather than part of it: one is handed what was left, the
    other what was planned, and a plan put back as though it had been made
    writes over whoever changed the subject instead. Two shapes, so one handed
    for the other is a type error."""

    def __call__(self,
                 planned: Planned[UndoDescriptor],
                 kept: UndoDescriptor | None,
                 /,
                 *,
                 replay: Replay) -> UndoAttempt: ...


def _changed_something_and_owed_nothing_back(taken_action: TakenAction) -> bool:
    """Whether this row is the one silence worth breaking: a change made, or
    that nobody can account for, which owes nothing back.

    Not one known never to have been made: it changed nothing, so it is passed
    over as any other action that never happened is.

    Asked of the kind the row recorded, because that is the one thing the
    column cannot say. `has_a_way_back` is no for both kinds that leave
    nothing to put back, and they want opposite answers here: the restart
    changed nothing that outlives it and has nothing to say, and the discard
    changed something real whose old value nobody should want written in
    again. Only the second owes nothing back. A kind this version cannot read
    at all is passed over, as it is everywhere else a stored tag is resolved:
    an incident whose actions predate the vocabulary is history, and history is
    not something to invent a line about.
    """
    recorded = the_identity_recorded(taken_action.type, taken_action.subject or "")

    if recorded is None:
        return False

    if not taken_action.its_change_was_made() and not taken_action.nobody_can_account_for_it():
        return False

    return the_kind(recorded.action_type).leaves is Leaves.NOTHING_OWED_BACK


def _keeps_a_put_back(taken_action: TakenAction | UnreadableAction) -> bool:
    """Whether the row holds what would put its change back, read or not."""
    if isinstance(taken_action, UnreadableAction):
        return taken_action.keeps_a_put_back

    return taken_action.undo_descriptor is not None


def _answered_in_a_newer_word(taken_action: TakenAction | UnreadableAction) -> bool:
    """Whether some undo has answered for this change in a word this release
    does not know - said on the account when it was written."""
    return isinstance(taken_action, UnreadableAction) and taken_action.undone_is_unknown


def _got_as_far_as_a_newer_word(taken_action: TakenAction | UnreadableAction) -> bool:
    """Whether the row says how far its action got in a word this release does
    not know."""
    return isinstance(taken_action, UnreadableAction) and taken_action.progress is None


def _a_change_nothing_was_kept_to_undo(
    taken_action: TakenAction | UnreadableAction
) -> UndoAttempt | None:
    """What a change of a kind that leaves something behind came to, where it
    was made and nothing was kept to put it back - `None` for every other row.

    One a claim leaves in doubt is not said here. Its plan is what the estate is
    asked after it with, and a claim that holds none changed nothing: no write
    goes out before its plan is on the claim.

    One whose progress is a word this release does not know is said, as a change
    that may have been made. The word may be a newer release's for a change
    made, and what holds of a claim is not known to hold of it.

    Asked of a row that cannot be read too, by the columns that stand without
    its descriptors: with nothing kept, no release can put the change back, so
    what stopped the read is not what stands in the way."""
    if (not taken_action.has_a_way_back
            or _keeps_a_put_back(taken_action)
            or _answered_in_a_newer_word(taken_action)):
        return None

    made = taken_action.its_change_was_made()

    if not made and not _got_as_far_as_a_newer_word(taken_action):
        return None

    return UndoAttempt(
        subject=taken_action.subject or "",
        outcome=Undone.NOT_ESTABLISHED,
        detail=f"{'was' if made else 'may have been'} changed, and nothing was kept to put "
               f"it back"
    )


def _a_change_nobody_can_read(taken_action: UnreadableAction) -> UndoAttempt | None:
    """What a change whose row cannot be read came to, where it keeps what
    would put it back - `None` where nothing is kept, or where an undo has
    already answered for it in words this release does not know.

    Whatever its progress: an attempt that never performed its action may still
    have kept what it changed on the way."""
    if (not taken_action.has_a_way_back
            or not taken_action.keeps_a_put_back
            or _answered_in_a_newer_word(taken_action)):
        return None

    made = taken_action.its_change_was_made()

    return UndoAttempt(
        subject=taken_action.subject or "",
        outcome=Undone.NOT_ESTABLISHED,
        detail=f"{'was' if made else 'may have been'} changed, and its record could "
               f"not be read to put it back"
    )


def _a_newer_argus_may_put_it_back(taken_action: UnreadableAction) -> bool:
    """Whether a worker of a newer release could do for this change what this
    one cannot: it wrote the row, and the row keeps what would put it back."""
    return (taken_action.unreadable.newer
            and taken_action.has_a_way_back
            and taken_action.keeps_a_put_back)


# What would put a change back: what the row keeps as left behind, or - for a
# change nobody can account for - the plan the estate is asked after it with.
type _WayBack = Planned[UndoDescriptor] | UndoDescriptor

# What became of one change that has a way back, for a pass over an incident's
# changes to say. The one thing two passes differ in.
type _WhatBecameOf = Callable[[TakenAction, _WayBack], UndoAttempt]


def _the_way_back(taken_action: TakenAction) -> _WayBack | None:
    """What would put the row's change back - its plan, where nobody can say
    what became of it - or `None` where there is nothing to put back."""
    if taken_action.planned is not None and taken_action.nobody_can_account_for_it():
        return taken_action.planned

    return taken_action.undo_descriptor if taken_action.has_a_way_back else None


def taken_actions_from(connections: Connections) -> TakenActionsOf:
    """The incident's own changes, read through the connections given."""

    return incident_reads_over(connections).each_action


def undone_recorded_through(connections: Connections,
                            publisher_for: PublisherFor = events_into_connection
                            ) -> RecordUndone:
    """What the unwind did with each change, kept on its row and said, through
    the connections given - one transaction per change.

    One, because the row decides what a later pass does. Kept and committed
    before the line, a stop between the two would leave a row saying put back
    and no line saying so - and the next pass, reading the row, would pass the
    change over and never say it either. The line goes in a savepoint of its own
    (`publish_beside`), so a line that cannot be written costs the row nothing.
    """

    def record_undone(action_id: str,
                      said: ChangeUndone,
                      *,
                      reconciliation_put_back: bool | None) -> None:
        with connections() as work:
            the_walks_writes_on(work).record_undone(
                action_id, said.outcome, reconciliation_put_back=reconciliation_put_back
            )
            publish_beside(work, said, publisher_for(work))

    return record_undone


def unwind_incident(incident_id: str,
                    taken_actions_of: TakenActionsOf,
                    undo: UndoChange,
                    undo_unaccounted: UndoUnaccountedChange,
                    record_undone: RecordUndone,
                    acting_for: ActingFor,
                    recorder: Recorder) -> None:
    """Puts back every change the incident made, and says what became of each.

    Each put back while acting for the row that made it, so the write tier marks
    the put-back as that action's, as it marked the change.

    Except a change the walk already settled after judging it - put back, or
    left as it was found, changed since, with Argus's suspension of
    reconciliation still standing or not - which its verdict's own line has
    already said. Put back a second time it was said a second time, the thread
    reading as the flag still changed until this ran. Every other row is put back whatever
    the walk made of it, and a change the walk's own undo
    could not establish is tried again here: the only thing the provider's
    record can show since Argus wrote is Argus's own, which is nobody else's
    decision to protect. That is what makes this safe to run twice.

    A change nobody can account for - a claim no worker answered, a write whose
    answer was lost - is asked after before anything is put back
    (`undo_unaccounted`). Its row holds the plan, which is what Argus set out to
    do and not what it did: put back unasked, the plan of a change that never
    landed would undo a person's. A claim of such a kind that holds no plan
    changed nothing, since no write goes out before its plan is on the claim,
    and is passed over.

    Three kinds of action have no descriptor to act on, and they are not the
    same thing. One leaves nothing to put back at all - a restart changes no
    persistent state, so there is no change out there and nothing an undo could
    address. One is of a kind that does leave something, and recorded no
    descriptor because it was never performed: the gate refused it, or it never
    reached the provider. Neither is reported as an undo that failed, because
    asking the provider about a flag nobody set would be inventing a change to
    undo.

    Unless the row says the change was made. A resumed walk that found a dead
    worker's change landed can know that and not what it replaced, and silence
    would tell a person the incident is tidy when somebody has to go and look.
    Said as not established, the answer an undo gives where it cannot say what
    the subject holds.

    The third changed something and owes nothing back. A discard of stale
    cached figures removed a copy of records it never touched, so there is no
    descriptor by design rather than by accident - writing those figures back
    would recreate the incident. That one is *said*, where the other two are
    passed over in silence, and the difference is what a person reading a
    withdrawn incident can act on: silence here would be the same silence an
    action that never happened produces, and the two send a reader to opposite
    places.

    One flag that cannot be read does not stop the rest. This is the last thing
    that happens to an incident, and a failure that took the remaining changes
    with it would leave more behind rather than less.

    Nor does one change whose row cannot be read. It is said as not
    established, once however many passes meet it, since nothing else would
    tell anybody that it may still stand - as a change nothing was kept to put
    back is, whose row can be read. Where a newer Argus wrote the row,
    `NewerShape` is raised once every other change is dealt with: a worker of
    that release can put this one back, so the run is tried again, and what
    this pass settled the next passes over. Said by the first pass that meets
    it rather than the last, so that it is on the account however the run ends.

    Where such a row keeps nothing to put the change back, it is said as any
    change nothing was kept for is, and nobody is waited for: no release could
    put it back. And where an undo answered for it in a word only a newer
    release knows, nothing is said or written over that word - the undo said
    its own line - and the row is left to that release, which can tell whether
    the change still stands.

    Every call a put-back makes keeps a receipt with `recorder`, under this
    incident (spec §4 principle 6): the undo is bound once for the process, so
    the incident's receipts are handed to it here, with each change. A
    recorder over the process's pool writes under its fence, as the unwind's
    other writes do.

    Whatever is said about a change is kept on its row as well, as the walk's
    own undo keeps it, and in the same write. The row is what the walk page
    shows a change by, and said only on the timeline, a change a withdrawal put
    back read on the list of candidates as the step that stopped. It is also
    what a second pass asks: a change kept as settled here is passed over there.
    """
    replay = Replay(incident_id, recorder)

    def put_back(taken_action: TakenAction, way_back: _WayBack) -> UndoAttempt:
        with acting_for(taken_action.id):
            if isinstance(way_back, Planned):
                attempt = undo_unaccounted(way_back, taken_action.undo_descriptor,
                                           replay=replay)
            else:
                attempt = undo(way_back, replay=replay)

        _said_in_the_log(attempt)

        return attempt

    written_by_a_newer_argus = _say_what_became_of_each(
        incident_id, taken_actions_of(incident_id), put_back, record_undone
    )

    if written_by_a_newer_argus:
        raise NewerShape("changes a newer Argus recorded are still to be put back - "
                         + "; ".join(written_by_a_newer_argus))


def say_what_may_still_stand(incident_id: str,
                             taken_actions_of: TakenActionsOf,
                             record_undone: RecordUndone) -> None:
    """Says which of the incident's changes may still stand, and puts none back.

    For an incident whose putting back may be what ends the worker each time.
    Nothing comes later to put its changes back, so they have to be said. The
    platform is not asked and nothing is written to it: this is handed nothing
    that could.

    Which changes are spoken of is the unwind's own answer (`unwind_incident`),
    since the two read each row alike. They differ in two things. Where the
    unwind would act on a change, this says that it may still stand. And a change
    already kept as not established is not said again: the unwind tries one
    again, and here that would only repeat its line.

    Nor is a change only a newer Argus can read waited for. It is said, as the
    unwind says it, and the run is settled all the same.
    """
    unanswered = [taken_action for taken_action in taken_actions_of(incident_id)
                  if taken_action.undone is not Undone.NOT_ESTABLISHED]

    _say_what_became_of_each(incident_id, unanswered, _left_as_it_stands, record_undone)


def _left_as_it_stands(taken_action: TakenAction, way_back: _WayBack) -> UndoAttempt:
    """What a change came to where nobody tried to put it back this time.

    Not that it was never put back, which nobody knows: an earlier claim may have
    put it back, and stopped before the row said so.

    A change to a deployment known not to have been made keeps a way back only
    for the suspension that came before it, so that is all it is said to have
    left. A flag's suspends nothing: kept, it was made and never seen in effect.

    A change whose making suspends the sync may have left that too, and it is
    said beside the change: whoever puts the change back by hand sees it fixed,
    and nothing shipped afterwards arrives.
    """
    change = way_back.descriptor if isinstance(way_back, Planned) else way_back
    its_sync = said_of_its_sync(change)

    if taken_action.nobody_can_account_for_it():
        said = f"may have been changed, and the change may still stand{its_sync}"
    elif taken_action.its_change_was_made() is False and not isinstance(change, FlagUndo):
        said = "was not changed, but its automated sync may still be suspended"
    else:
        said = f"was changed, and the change may still stand{its_sync}"

    attempt = UndoAttempt(
        subject=taken_action.subject or "",
        outcome=Undone.NOT_ESTABLISHED,
        detail=f"{said}: this time Argus did not try to put it back"
    )
    logger.error("change may still stand",
                 extra={"subject": attempt.subject, "detail": attempt.detail})

    return attempt


def _say_what_became_of_each(incident_id: str,
                             taken_actions: Sequence[TakenAction | UnreadableAction],
                             what_became_of: _WhatBecameOf,
                             record_undone: RecordUndone) -> list[str]:
    """Keeps on its row, and says, what became of each change there is something
    to say of, and answers the ones a worker of a newer release may still put
    back, each with why it could not be read here.

    The one reading of which changes are spoken of, for both passes over an
    incident's changes. What to do about one that has a way back is
    `what_became_of`'s, asked of no other row."""
    written_by_a_newer_argus: list[str] = []

    for taken_action in taken_actions:
        if taken_action.undone in _SETTLED:
            continue

        attempt = _what_is_said_of(taken_action, what_became_of)

        if attempt is not None:
            record_undone(taken_action.id, ChangeUndone(
                incident_id=incident_id,
                subject=attempt.subject,
                outcome=attempt.outcome,
                detail=attempt.detail
            ), reconciliation_put_back=attempt.reconciliation_put_back)

        if (isinstance(taken_action, UnreadableAction)
                and _a_newer_argus_may_put_it_back(taken_action)):
            written_by_a_newer_argus.append(
                f"[{taken_action.subject or ''}]: {taken_action.unreadable.why}"
            )

    return written_by_a_newer_argus


def _what_is_said_of(taken_action: TakenAction | UnreadableAction,
                     what_became_of: _WhatBecameOf) -> UndoAttempt | None:
    """What this pass has to say of one unsettled change - `None` where there is
    nothing, or nothing an earlier pass has not said."""
    beyond_this_release = _nobody_here_can_put_it_back(taken_action)

    if beyond_this_release is not None:
        # Once, however many passes meet it: its row keeps what the first said of it,
        # and nothing has been done about it since.
        return (None if taken_action.undone is Undone.NOT_ESTABLISHED
                else beyond_this_release)

    if isinstance(taken_action, UnreadableAction):
        return None

    way_back = _the_way_back(taken_action)

    if way_back is not None:
        return what_became_of(taken_action, way_back)

    return (_nothing_was_owed_for(taken_action)
            if _changed_something_and_owed_nothing_back(taken_action) else None)


def _nobody_here_can_put_it_back(taken_action: TakenAction | UnreadableAction
                                 ) -> UndoAttempt | None:
    """What a change nothing was kept to undo, or whose row cannot be read, came
    to - in the log on every pass - or `None` for any other."""
    unaccounted = _a_change_nothing_was_kept_to_undo(taken_action)

    if unaccounted is not None:
        _said_in_the_log(unaccounted)
        return unaccounted

    if not isinstance(taken_action, UnreadableAction):
        return None

    unread = _a_change_nobody_can_read(taken_action)

    if unread is not None:
        logger.error("change could not be put back: its record cannot be read",
                     extra={"subject": unread.subject, "why": taken_action.unreadable.why})

    return unread


def _nothing_was_owed_for(taken_action: TakenAction) -> UndoAttempt:
    """What a change that owes nothing back came to: made, or perhaps made, with
    nothing of Argus's to write back."""
    removed = ("what it removed" if taken_action.its_change_was_made()
               else "what it may have removed")

    return UndoAttempt(
        subject=taken_action.subject or "",
        outcome=Undone.NO_UNDO_WAS_OWED,
        detail=(f"needed nothing put back: {removed} was derived from records it never "
                "touched, so there was nothing of Argus's to write back")
    )


def _said_in_the_log(attempt: UndoAttempt) -> None:
    """A change settled is a production change put on the record; one that
    could not be is production possibly still the way the incident left it,
    with nothing else coming to put it back - somebody has to go and look.

    A change left standing is an error too: it is settled, but the subject was
    changed since Argus set it, or planned to, while the reconciliation Argus
    suspended stays suspended, and only a person can decide about that.

    A change asked after and found not to be there had nothing put back, and is
    not logged as though it had. Nor is one somebody changed since, which is
    settled and left as they set it."""
    if attempt.outcome is Undone.NOT_ESTABLISHED:
        logger.error("change could not be put back",
                     extra={"subject": attempt.subject, "detail": attempt.detail})
    elif attempt.outcome is Undone.LEFT_STANDING:
        logger.error("change left standing",
                     extra={"subject": attempt.subject, "detail": attempt.detail})
    elif attempt.outcome is Undone.NO_UNDO_WAS_OWED:
        logger.info("change not found, so nothing was put back",
                    extra={"subject": attempt.subject, "detail": attempt.detail})
    elif attempt.outcome is Undone.LEFT_AS_FOUND:
        logger.info("change left as found",
                    extra={"subject": attempt.subject, "detail": attempt.detail})
    else:
        logger.info("change put back",
                    extra={"subject": attempt.subject, "outcome": attempt.outcome})
