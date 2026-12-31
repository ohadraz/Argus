"""The flag provider's recorded changes, each said as the move it was.

A change is shown as a transition rather than described as one, because that is
what the page can strike through: the state that is no longer true, or whoever got
the flag, beside the state that is, or whoever gets it. No colour on either - which
direction is the bad one depends entirely on the flag, and a page that reddened "on"
would be asserting something about `legacy-checkout-fallback` that is exactly backwards.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from core import to_iso
from evidence_contract import FlagChange, RecordedFlagChange, flag_state_name
from pydantic import BaseModel

from narration.clock import a_moment

# The two words this page has a house style for. Everything else a subject
# might have moved between - a version, a limit, a region - belongs to the
# evidence that named it and is shown as the evidence wrote it.
_A_FLAGS_POSITIONS: Final = frozenset({"on", "off"})


class FlagToggleRow(BaseModel):
    """One recorded flag change, as the page shows it.

    No colour on the move: which direction is the bad one depends entirely on the flag,
    and a page that reddened "on" would be asserting something about `legacy-checkout-
    fallback` that is exactly backwards.
    """

    flag: str
    when: str
    # The state the flag left and the state it arrived in, or who got it and who
    # does. Two fields rather than one sentence, so the page can strike the state that is no longer
    # true - which is the difference between showing a change and describing
    # one.
    was: str
    now: str
    actor: str | None
    # Whether this is the newest recorded switch of this flag. It is the row an
    # action points at: an action undoes a switch, and a link to an older one, or to
    # a change of who gets the flag made since, would show a reader the wrong reason
    # for what Argus did.
    latest_for_flag: bool = False


def a_flag_history(changes: Sequence[tuple[RecordedFlagChange, str]]) -> list[FlagToggleRow]:
    """The recorded changes, oldest first as they are given, each said as the move it
    was - and when it was made against the moment of the line that read it, as a change
    read is, so one made on another day keeps its date."""
    newest_switch = {change.flag: index for index, (change, _) in enumerate(changes)
                     if isinstance(change, FlagChange)}
    rows: list[FlagToggleRow] = []

    for index, (change, read_at) in enumerate(changes):
        was, now = _as_it_moved(change)
        rows.append(FlagToggleRow(flag=change.flag,
                                  when=a_moment(to_iso(change.occurred_at), beside=read_at),
                                  was=was,
                                  now=now,
                                  actor=change.actor,
                                  latest_for_flag=newest_switch.get(change.flag) == index))

    return rows


def _as_it_moved(change: RecordedFlagChange) -> tuple[str, str]:
    """What a change left and what it arrived in."""
    if isinstance(change, FlagChange):
        # The state before a switch is the other one. Not an assumption about
        # production but the meaning of the record: the provider writes one of these
        # when a flag's state changes, so a flag that arrived ON is a flag that was OFF.
        return flag_state_name(enabled=not change.enabled), flag_state_name(enabled=change.enabled)

    return change.before, change.after


def said_as_a_state(state: str | None) -> str:
    """One end of a transition the Investigator named, in the page's own voice.

    A flag's position gets the spelling the flag table uses, so a change reads
    as the same kind of thing wherever it appears. Anything else is left
    exactly as it arrived: a deployment moves between versions, and `V2.3.1` is
    not a version.

    A mapping over a field rather than a repair to a sentence. The states used
    to be recovered by re-casing every `on` and `off` inside the model's prose,
    which shouts at a sentence that merely uses the word and cannot tell the
    two apart - the model states them now, so there is nothing left to guess.
    """
    if state is None:
        return ""

    return state.upper() if state.lower() in _A_FLAGS_POSITIONS else state
