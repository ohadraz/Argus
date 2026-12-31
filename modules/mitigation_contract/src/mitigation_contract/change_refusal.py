"""Why the write tier did not make a change, and what an asking whose answer
never came back comes to: the Mitigator's outcome words, as the write side's
contract says them.

A write tool that refuses says which refusal it was and what the refused call
left behind, and what its caller does next turns on both: try something else
(an exhausted action), pass over a platform (one that did not answer), hand the
incident to a person (somebody's change since), stop (a lost run). Said here,
in the domain's words, rather than in the transport that carries them: the
write tier raises a `ChangeRefused`, its server's catch puts the refusal on the
wire, and the tier's client raises the same `ChangeRefused` on the other side -
so the Mitigator and the walk decide on what was refused, never on how the
refusal travelled. Moving the write tier in-process, or behind another
protocol, changes the codec and nothing that decides.

A tool builds the refusal it raises with one of the functions here, one per
kind, each saying when a tool may refuse with it.

Named apart from `Refusal`, which is the gate's: one word, one meaning.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict, model_validator

from mitigation_contract.undo_descriptor import UndoDescriptor


class ChangeRefusalKind(StrEnum):
    """Which refusal a write tool gave, and so what its caller does next."""

    # The claim the call was made for is one the run has moved past: the walk
    # is somebody else's now, and the caller stops.
    RUN_LOST = "run-lost"
    # The action is spent - a deployment already as large as Argus may make
    # it - and nothing was touched: the caller tries something else.
    EXHAUSTED = "exhausted"
    # The platform the action acts through did not answer: every action
    # through it is unavailable, and the caller passes over them.
    PLATFORM_UNREACHABLE = "platform-unreachable"
    # Somebody else changed what the action would change since it was planned:
    # the caller hands the incident to a person.
    CHANGED_SINCE = "changed-since"
    # An ordinary refusal that says the whole of what it left behind.
    LEFT_BEHIND_KNOWN = "left-behind-known"
    # A refusal that cannot vouch for the estate - a change request whose answer
    # was lost, or a tool that failed for a reason nobody foresaw - carrying
    # what it knows it left and no more.
    UNACCOUNTED = "unaccounted"


# The refusals raised before anything was touched, which can leave nothing.
_CHANGED_NOTHING: Final = frozenset({ChangeRefusalKind.RUN_LOST, ChangeRefusalKind.EXHAUSTED})


class ChangeRefusal(BaseModel):
    """A write tool's refusal: which it was, in whose words, what the refused
    call left behind, and - for the two kinds that carry them - the platform
    that did not answer and whether the action's own change had landed.

    `words` is what a person reads, in the timeline, the postmortem and a
    Slack line; the rest is what the caller acts on.

    `left_behind` and `performed` are said by every refusal, `None` and `False`
    included. `performed` is `False` on every kind but a change somebody
    overtook: only there does a caller act on it, and what landed under any
    other refusal is `left_behind`'s to say."""

    model_config = ConfigDict(frozen=True)

    kind: ChangeRefusalKind
    said: str
    left_behind: UndoDescriptor | None
    platform: str | None = None
    performed: bool

    @model_validator(mode="after")
    def _says_only_what_its_kind_can(self) -> ChangeRefusal:
        """A platform on, and only on, a platform that did not answer; performed only on
        a change somebody overtook; and nothing left behind by a refusal raised
        before anything was touched."""
        unreachable = self.kind is ChangeRefusalKind.PLATFORM_UNREACHABLE
        if unreachable and self.platform is None:
            raise ValueError("a refusal saying a platform did not answer names the platform, "
                             "and this one names none")
        if not unreachable and self.platform is not None:
            raise ValueError(f"a {self.kind} refusal names a platform only where the platform "
                             f"did not answer, and this one names {self.platform!r}")
        if self.performed and self.kind is not ChangeRefusalKind.CHANGED_SINCE:
            raise ValueError(f"only a change somebody overtook says it was performed, not a "
                             f"{self.kind} refusal")
        if self.left_behind is not None and self.kind in _CHANGED_NOTHING:
            raise ValueError(f"a {self.kind} refusal is raised before anything is touched, and "
                             f"leaves nothing behind")
        return self

    @property
    def left_behind_known(self) -> bool:
        """Whether what it left behind is all of it: so for every refusal but one
        that cannot vouch for the estate."""
        return self.kind is not ChangeRefusalKind.UNACCOUNTED

    @property
    def words(self) -> str:
        """The refusal as a person reads it: its words, after the platform that
        did not answer where one did not."""
        said = f"{self.platform} {self.said}" if self.platform is not None else self.said

        return said.strip()


class ChangeRefused(Exception):
    """A change the write tier did not make, and why: the refusal, whole.

    Raised by a write tool to refuse, carried to its server's catch, which
    answers the call with it - and raised again by the tier's client from that
    answer, so whoever asked for the change reads the same refusal the tool
    gave. Its words are its message, so a log line and a span say what a person
    reads.

    The properties are the refusal's, for the caller that decides on them: a
    refusal can follow a change - a rollback refused after the sync was
    suspended - and what it left is recorded nowhere else.
    """

    def __init__(self, refusal: ChangeRefusal) -> None:
        super().__init__(refusal.words)
        self.refusal = refusal

    @property
    def kind(self) -> ChangeRefusalKind:
        """Which refusal it was, and so what the caller does next."""
        return self.refusal.kind

    @property
    def undo_descriptor(self) -> UndoDescriptor | None:
        """What the refused call left behind, as far as the tool said - `None`
        where it said nothing."""
        return self.refusal.left_behind

    @property
    def left_behind_known(self) -> bool:
        """Whether what it left behind is all of it."""
        return self.refusal.left_behind_known

    @property
    def performed(self) -> bool:
        """Whether this claim's own change had landed before somebody overtook it
        - a suspension alone is not the change."""
        return self.refusal.performed


class OutcomeUnknown(Exception):
    """A change was sent, and no answer came back: it may have been made.

    Neither a refusal - nothing answered - nor a tier nobody could reach -
    something was reached, and may be carrying the change out still. A restart
    and a discard leave no mark a second asking could find, so nobody asks
    again; what the caller is told instead is that nothing can say whether the
    change was carried out, and the walk records the claim as such.
    """


class WriteTierUnreachable(Exception):
    """The write tier was not there to be asked, so nothing was asked of it.

    Not a platform that did not answer, which leaves the actions on every other one:
    Argus's own server is what every change goes through. And not `OutcomeUnknown`,
    since nothing that changes anything was sent. A new version of the server is some
    seconds of this, so what a caller had yet to begin is worth asking again later.
    """


def an_exhausted_action(said: str) -> ChangeRefusal:
    """A refusal that is an answer: the action is spent.

    Refused, and not answered with a no-op: a caller told "done" would record a
    mitigation that never happened, and then judge the service against it. And refused
    as this kind, because the walk then moves on to another candidate: the tool worked,
    the estate was read correctly and nothing was changed, and a caller that could not
    tell that from a platform it failed to reach would wake a human over an answer.

    For a tool to refuse with *before changing anything*. Only then: a failure that
    arrives after something was written has left the estate changed, and a caller told
    the action was merely unavailable would be told nothing about the state it is now
    in.
    """
    return ChangeRefusal(kind=ChangeRefusalKind.EXHAUSTED, said=said, left_behind=None,
                         performed=False)


def an_unreachable_platform(platform: str, said: str,
                            undo_descriptor: UndoDescriptor | None) -> ChangeRefusal:
    """A refusal saying the platform the action acts through was not there.

    Unlike `an_exhausted_action`, this is *not* restricted to a failure that
    changed nothing: an action that suspended reconciliation and then lost the
    platform passes what it left behind as `undo_descriptor`, `None` where it
    left nothing, and the caller is told both facts. Restricting it would mean
    the walk narrowed itself or not depending on which call the outage happened
    to land on.

    Two clauses replace that restriction, and the second is the load-bearing one.
    A refusal of this kind **says what it left behind**. And an action that may
    have taken effect, and whose effect cannot be established, **is not refused
    as this at all** - not for want of a descriptor, but because every
    verification after it is unreliable: a service that may be restarting makes
    the next action's recovery unattributable, and a hypothesis confirmed
    against it would be confirmed wrongly.

    `platform` is said in the words rather than decided on: which platform an
    action acts through is a property of its kind (`mitigation_contract.action`), so a
    caller holding the action it just attempted can already say it, and this is
    what a person reads.
    """
    return ChangeRefusal(kind=ChangeRefusalKind.PLATFORM_UNREACHABLE, said=said,
                         platform=platform, left_behind=undo_descriptor, performed=False)


def a_refusal_saying_what_it_left(said: str,
                                  left_behind: UndoDescriptor | None) -> ChangeRefusal:
    """A refusal that says the whole of what it left behind.

    For a write tool's own refusal where it can say so: one raised before any
    change was asked for, which left nothing, and one at a change request the
    platform answered it did not handle, which left what the earlier calls
    answered for. Not for a change request whose answer was lost - that one may
    have changed more, and `with_what_it_left` carries what it knows without
    saying it is all.

    `left_behind` is said by every caller, `None` included: this refusal vouches
    for the estate, and one that left something and said nothing of it would be
    recorded as having left nothing.
    """
    return ChangeRefusal(kind=ChangeRefusalKind.LEFT_BEHIND_KNOWN, said=said,
                         left_behind=left_behind, performed=False)


def with_what_it_left(said: str, left_behind: UndoDescriptor | None) -> ChangeRefusal:
    """A refusal carrying what a failure left behind where it left anything, and
    saying nothing about whether that is all of it.

    A change request whose answer was lost after an earlier change landed has
    that change to report, and no more it can vouch for.
    """
    return ChangeRefusal(kind=ChangeRefusalKind.UNACCOUNTED, said=said, left_behind=left_behind,
                         performed=False)


def a_change_made_since(said: str,
                        left_behind: UndoDescriptor | None,
                        *,
                        performed: bool) -> ChangeRefusal:
    """A refusal of a change somebody else made since the plan.

    For a write tool to refuse with *before writing anything*, when the estate
    is neither as the plan found it nor as the plan asked for under this claim's
    own mark. What it left behind is known, and is `left_behind`: nothing this
    call wrote, and whatever this claim's marks show an earlier asking of it
    landed. `performed` says the change itself was among what landed.
    """
    return ChangeRefusal(kind=ChangeRefusalKind.CHANGED_SINCE, said=said,
                         left_behind=left_behind, performed=performed)


def a_lost_run(said: str) -> ChangeRefusal:
    """A refusal of a change asked for by a lost run.

    For a write tier to refuse with *before changing anything*, when the claim
    the call was made for is one the run has moved past. Only then: a call that
    named no run, or one whose run could not be asked after, is an ordinary
    refusal that says it left nothing - neither says the run was lost, and a
    walk told it was would stop where it should have reached a human.
    """
    return ChangeRefusal(kind=ChangeRefusalKind.RUN_LOST, said=said, left_behind=None,
                         performed=False)
