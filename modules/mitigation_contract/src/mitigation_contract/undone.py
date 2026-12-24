"""What became of one attempt to put a change back.

Here rather than beside the code that undoes a flag, for the reason `Verdict`
is here: the agent that restores names it, the event that accounts for the
restore carries it, and the page reads it back. A vocabulary kept inside one of
those parties is one the others read by comparing spellings.
"""

from __future__ import annotations

from enum import StrEnum


class Undone(StrEnum):
    """What became of one attempt to put a change back.

    Five answers, not two, because "nothing was written" has several meanings
    and a caller's next move differs between them. `LEFT_AS_FOUND` is a
    decision: the subject was changed since Argus set it, so it is no longer
    Argus's to restore - and nothing of Argus's is left standing beside it. For
    a change nobody can account for, it says only that the subject was changed
    since Argus planned it, with nothing of Argus's there. By whom is not always
    known: where an earlier pass lifted a suspension and stopped before writing
    so, it was Argus. `NOT_ESTABLISHED` is an absence: the provider or the
    platform could not say what the subject holds, and writing on a reading that
    never came back is the blind restore the check exists to prevent.

    `LEFT_STANDING` is the same decision with something of Argus's still in
    place. The subject was changed since, so it was left as it was found - and
    the reconciliation Argus suspended to make its change still stands, because
    resuming it would have the platform re-apply git over what is there. Whether
    to turn it back on is a person's call, so it escalates; and it is settled,
    since a second pass would find the same and decide the same.

    `NO_UNDO_WAS_OWED` is the fifth, and says that nothing of Argus's is owed
    back, so nothing was put back. Whether Argus changed anything is not its to
    say, because it is the answer for two actions that differ in exactly that.
    A discard of stale cached figures changed something real: what it removed
    was derived from records it never touched, and writing those figures back
    would be recreating the incident rather than undoing it. A change nobody
    could account for, asked after and not found, with nothing of Argus's left
    beside it, leaves nothing to undo - and may still have been made: a flag
    Argus switched and put back is answered as one never switched. Which of the
    two a row is, its kind says - a discard's leaves no way back, and only a
    kind that leaves one is ever asked after - and a line saying either says it
    in words. Silence would say neither, since an action the gate refused is
    passed over in the same silence.

    Reported rather than raised. An unwind runs over every change an incident
    made, and one flag nobody can read must not stop the others being put back.
    """

    RESTORED = "restored"
    LEFT_AS_FOUND = "left-as-found"
    LEFT_STANDING = "left-standing"
    NOT_ESTABLISHED = "not-established"
    NO_UNDO_WAS_OWED = "no-undo-was-owed"
