from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from core import Moment
from pydantic import BaseModel


class FlagChange(BaseModel):
    """One recorded change to a feature flag's state (spec §7.3): a switch, on or off.

    What the flag provider says happened, mapped off its own wire shape - the
    same vendor-neutrality `ChangeEvent` has, for the same reason: Unleash,
    LaunchDarkly and a home-grown toggle service each describe a toggle
    differently, and nothing above the retrieval boundary should know which
    one answered.

    Distinct from `ChangeEvent` rather than a `ChangeKind` of it, because the
    two are read for different purposes. A `ChangeEvent` is evidence put to a
    model, so it carries prose; this is read by code that has to *act* on it,
    so it carries the two facts an action needs and cannot be got from prose:
    which flag, and which way it moved.

    `enabled` is the state the flag was changed **to**, not the state it was
    in before. Undoing the change is therefore setting it to `not enabled`,
    and that is the one direction-agnostic statement of what mitigation does.

    `occurred_at` is an instant written as text, as `ChangeEvent.occurred_at` is.
    """

    flag: str
    enabled: bool
    occurred_at: Moment
    # Who the provider attributes the change to. Absent when it does not say.
    # Evidence, carried to a model as a change's author; whether that author is
    # Argus is the field below.
    actor: str | None = None
    # Whether the change was Argus's own, worked out by the provider's adapter
    # from the author above and the name Argus writes under - which is what stops
    # Argus offering its own action as a candidate cause. `None` where nobody can
    # say: no name is configured, so Argus and its operators share a credential,
    # or the change was recorded before the adapter said so - and nothing is not
    # a "no". Defaulted, because a walk's saved state holds one and no step brings
    # a saved state up. A fact code acts on and never evidence, so `as_a_change`
    # leaves it behind.
    made_by_argus: bool | None = None


class AudienceChange(BaseModel):
    """One recorded change to who gets a feature flag that was on, no switch having moved.

    Beside `FlagChange` and not one of it, because it moved the flag neither way: it has no
    `enabled`, so nothing can ask which way it went, or work out what undoing it would be.

    `before` and `after` are whom the flag's changed rule let through, in the words the
    provider's adapter has for it - "5% of users", "everybody" - since how a provider
    says who gets a flag is its own. The other fields are as `FlagChange`'s are.
    """

    flag: str
    before: str
    after: str
    occurred_at: Moment
    actor: str | None = None
    made_by_argus: bool | None = None


# Either, as a flag's history holds them. What each says tells them apart: a switch has a
# state, and a change of who gets the flag has two audiences.
type RecordedFlagChange = FlagChange | AudienceChange


def the_switches_among(changes: Iterable[RecordedFlagChange]) -> list[FlagChange]:
    """Those of `changes` that switched a flag, in the order they came: what is asked by
    whoever has to know which way a flag went."""
    return [change for change in changes if isinstance(change, FlagChange)]


def flag_state_name(*, enabled: bool) -> str:
    """A flag's state, as Argus spells it wherever it names one.

    One spelling, because the same state reaches a reader by several roads - the
    action the Mitigator took and the one it put back, the write tier's refusal,
    the page's table of toggles - and two spellings of one state read as two
    different things having happened. Capitals, so a state stands out from the
    prose around it rather than reading as the word "on".

    Not the provider's own words: a path segment the provider's API names is the
    adapter's, and a sentence describing a toggle as switched on is prose.
    """
    return "ON" if enabled else "OFF"


class FlagHistory(BaseModel):
    """What the flag provider said changed, over the window it was asked.

    The window travels with the changes because "none changed" is only true of
    the minutes it was read over: said without them, it is "none changed
    lately", and a write-up ruling the flags out rules out a stretch nobody can
    see. `until` is where the changes were cut off - the stated onset, or the
    moment of the read - and `since` that less the lookback, so the window is
    exactly the one the changes were kept from. A contract rather than one
    module's value, because Mitigation reads it and the walk publishes it.
    """

    changes: list[RecordedFlagChange]
    since: datetime
    until: datetime
