"""What the write tier's refusals are to the transport that carries them.

The write tier refuses in its domain's words (`mitigation_contract.ChangeRefused`), and the
transport knows none of them: it reads what a refusal speaks for, and carries the rest to
the tier's client unread. This is the one place that says which refusal speaks for what.
"""

from __future__ import annotations

from typing import assert_never

from mcp_transport import ArgumentUndeclared, CallRefused, RefusedFor
from mitigation_contract import (
    ChangeRefusal,
    ChangeRefusalKind,
    ChangeRefused,
    a_refusal_saying_what_it_left,
)


def refusal_on_the_wire(raised: Exception) -> CallRefused | None:
    """What the write tier answers a failed call with, or `None` where `raised` is no
    refusal.

    A `ChangeRefused` whole, as its client reads it back. An argument the tool does not
    have was refused before anything was asked, so it is said to have left nothing: a
    refusal that said less would be written up as nobody knowing whether anything was
    changed.
    """
    if isinstance(raised, ChangeRefused):
        return _carrying(raised.refusal)

    if isinstance(raised, ArgumentUndeclared):
        return _carrying(a_refusal_saying_what_it_left(str(raised), left_behind=None))

    return None


def _carrying(refusal: ChangeRefusal) -> CallRefused:
    """`refusal` as the transport carries it: in its own words, and whole."""
    return CallRefused(refusal.words, speaks_for=_what_it_speaks_for(refusal.kind),
                       carried=refusal.model_dump(mode="json"))


def _what_it_speaks_for(kind: ChangeRefusalKind) -> RefusedFor:
    """What a refusal of `kind` speaks for.

    Somebody's change since the plan was found by reading the estate after whatever an
    earlier asking did, so it answers for that asking too. Every other refusal but a lost
    run's speaks for the asking it answered, and an earlier one may have made the change.
    """
    match kind:
        case ChangeRefusalKind.RUN_LOST:
            return RefusedFor.THE_RUN
        case ChangeRefusalKind.CHANGED_SINCE:
            return RefusedFor.THE_ESTATE
        case (ChangeRefusalKind.EXHAUSTED | ChangeRefusalKind.PLATFORM_UNREACHABLE
              | ChangeRefusalKind.LEFT_BEHIND_KNOWN | ChangeRefusalKind.UNACCOUNTED):
            return RefusedFor.THAT_CALL
        case _:
            assert_never(kind)
