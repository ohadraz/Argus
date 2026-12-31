"""The one reading a second model gives an explanation in a walk, and what it leaves to say of
the fix.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum

from agent_runtime import Budget, FlaggedClaim, OutOfTime, has_anything_to_quote
from core.still_wanted import StillWanted

from codefix_agent.judging import ExplanationJudge
from codefix_agent.past_the_bounds import CallsPastTheBounds
from codefix_agent.prompting import SubmittedFix

logger = logging.getLogger(__name__)


class Unread(StrEnum):
    """Why the judge did not read the fix in hand, each as the pull request says it
    of the explanation to whoever approves the fix."""

    DID_NOT_ANSWER = "the model that checks it did not answer"
    OUT_OF_TIME = "there was no time left to check it"
    PAST_THE_BUDGET = ("it was submitted in a call past the fix's budget, where a claim found "
                       "wrong could not have been sent back")
    SUBMITTED_AGAIN = "the fix was submitted again after the check, and not read since"


@dataclass(frozen=True, slots=True)
class _NotAsked:
    """The judge has not been asked yet."""


@dataclass(frozen=True, slots=True)
class _ReadNothing:
    """It was asked and read nothing: `why`. No later submission is judged, so
    what was true of the first is true of the last."""

    why: Unread


@dataclass(frozen=True, slots=True)
class _FoundSound:
    """It read `submitted` and flagged nothing: any other that is published is
    one nobody checked."""

    submitted: SubmittedFix


@dataclass(frozen=True, slots=True)
class _SentBackForItsFlags:
    """It flagged what it read, and nobody reads what comes back."""


# What the judge came to. Asked once a walk, so this is left once.
type _Judged = _NotAsked | _ReadNothing | _FoundSound | _SentBackForItsFlags


class JudgedOnce:
    """The one reading a walk gives its explanations: whether the judge was asked, what it
    came to, and what that leaves to say of a fix.

    `judge` is asked at most once, in a call inside the fix's bounds, for as long as `spend`
    has left; `calls` says whether the call under way is one given past them."""

    def __init__(self,
                 judge: ExplanationJudge,
                 *,
                 still_wanted: StillWanted,
                 spend: Budget,
                 calls: CallsPastTheBounds) -> None:
        self._judge = judge
        self._still_wanted = still_wanted
        self._spend = spend
        self._calls = calls
        self._came_to: _Judged = _NotAsked()

    def claims_flagged(self, submitted: SubmittedFix, record: str) -> list[FlaggedClaim]:
        """The claims the judge flags in `submitted`'s explanation, read against
        `record` - or none, where it is not asked.

        Asked once a walk, of the first submission every check lets through
        whose explanation has words in it - one made again after the group
        check sent it back included: a revision nobody read said a rollback
        had happened where none had. Once asked it is not asked again, whatever
        came back.

        An explanation with nothing to quote is skipped without spending that
        one ask, since no flag on it could be kept - so the next submission may
        follow its question. One made in a call past the bounds, whichever reason
        gave it, is never judged: a claim flagged there would have no call left to
        be answered in. So what it judges is always inside them, and the time
        Code-Fix has left is always a figure.

        Not asked once the incident is no longer wanted: its call would be
        paid for on a fix nobody wants, and the walk stops before the next
        turn. Out of time, the submission goes unjudged and is asked its
        question, said in a warning; a judge that did not answer leaves it
        unjudged the same way. Why is kept for the pull request
        (`why_unread`). Anything else reaches the caller."""
        explanation = submitted.explanation or ""

        if (not isinstance(self._came_to, _NotAsked) or self._calls.on_one_now
                or not has_anything_to_quote(explanation)):
            return []

        if not self._still_wanted():
            return []

        try:
            flagged = self._judge(explanation, record=record,
                                  within=self._spend.seconds_left())
        except OutOfTime:
            logger.warning("explanation went unjudged, out of time")
            self._came_to = _ReadNothing(Unread.OUT_OF_TIME)

            return []

        if flagged is None:
            self._came_to = _ReadNothing(Unread.DID_NOT_ANSWER)

            return []

        self._came_to = _SentBackForItsFlags() if flagged else _FoundSound(submitted)

        return flagged

    def why_unread(self, submitted: SubmittedFix) -> Unread | None:
        """Why this fix is not one the judge read and found sound, or `None` where it
        is.

        `None` too where the explanation has no words, which is nothing left
        unchecked. What the judge is handed is an explanation and a patch, so a fix
        that differs in either from the one it found sound is one it did not read. A
        fix sent back for its flags is read by nobody when it comes back, by design,
        and is said to be so even where it came back unchanged.
        A judge never asked by the time a submission with words is asked its
        question was kept from it by the budget alone - a submission inside it
        is judged first - or by the incident no longer wanted, which ends the
        walk before anything is opened."""
        if not has_anything_to_quote(submitted.explanation or ""):
            return None

        match self._came_to:
            case _NotAsked():
                return Unread.PAST_THE_BUDGET
            case _ReadNothing(why):
                return why
            case _FoundSound(sound) if _reads_as(submitted, sound):
                return None
            case _FoundSound() | _SentBackForItsFlags():
                return Unread.SUBMITTED_AGAIN


def _reads_as(submitted: SubmittedFix, judged: SubmittedFix) -> bool:
    """Whether a fix is, in all its judge is handed of one, the fix `judged`: the
    same explanation over the same files."""
    return (submitted.explanation, submitted.patch()) == (judged.explanation, judged.patch())
