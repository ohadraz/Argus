"""The calls a fix is given past its budget's bounds.

A patch sent on the last call a budget allows is a fix already written, and
sending it back, or asking it its question, is part of the submission and not
another read. So where a bound is reached, each reason to go on is given one
call, and none is given twice: a model that keeps making the same mistake runs
out.
"""

from __future__ import annotations

from enum import StrEnum

from agent_runtime import Budget


class GivenFor(StrEnum):
    """Why a call past the bounds is given."""

    ANSWERED_MORE_THAN_ONCE = "answered more than once"
    CODE_LEFT_OUT = "code left out"
    SPOKEN_OF_AS_A_GROUP = "spoken of as a group"
    JUDGED_WRONG = "judged wrong"
    ITS_QUESTION = "its question"


class CallsPastTheBounds:
    """Whether a fix goes on, by its budget and by the calls it was given past
    it: each reason's once a walk, and none once the question has had its own - a
    rewrite made then would be written and never asked about."""

    def __init__(self, spend: Budget) -> None:
        self._spend = spend
        self._given: set[GivenFor] = set()
        # Whether the next call is one of these, and whether the call under way is.
        self._next_is_one = False
        self._on_one_now = False

    @property
    def on_one_now(self) -> bool:
        """Whether the call `goes_on` last let through is one of these."""
        return self._on_one_now

    def give(self, reason: GivenFor) -> None:
        """Gives the next call past the bounds, for `reason` - or nothing, where
        no bound is reached yet and the call is the budget's own. A reason given
        nothing for that may still be given its call later."""
        if (not self._spend.bounds_reached()
                or reason in self._given
                or GivenFor.ITS_QUESTION in self._given):
            return

        self._given.add(reason)
        self._next_is_one = True

    def goes_on(self) -> bool:
        """Whether there is another call: within the bounds, or one given past
        them - which this spends, used or not."""
        within_bounds = not self._spend.bounds_reached()
        self._on_one_now = not within_bounds and self._next_is_one
        self._next_is_one = False

        return within_bounds or self._on_one_now

    def time_left(self) -> float | None:
        """The seconds the call under way may take - `None`, which is no bound, for
        one of these: it is granted past every bound, and a deadline already
        behind it would end a submitted fix unasked, or cut a rewrite of whole
        files that would have arrived."""
        return None if self._on_one_now else self._spend.seconds_left()
