"""What asking Code-Fix for a fix comes to.

A `ProposedFix` is Code-Fix's word on the code: a pull request, or why there is
none. Each other member is an ending with a next move of its own, and none of
them is a verdict on the code.
"""

from __future__ import annotations

from dataclasses import dataclass

from fix_contract.fix import ProposedFix


@dataclass(frozen=True)
class NoRepository:
    """Argus was given no repository for the service the incident is on.

    No code was read and no model was asked: what there is to do is declare the
    repository. `because` says so, naming the service."""

    because: str


@dataclass(frozen=True)
class NotAnswered:
    """The model never submitted a fix within the budget it had, or what it
    submitted could not be used.

    `because` says which: the bounds are widened in different places, and an
    answer too large to write is helped by none of them."""

    because: str


@dataclass(frozen=True)
class Declined:
    """The model was asked to write a fix and said no.

    The same question over the same code is declined again, so more turns would
    not help, and nothing is broken for anybody to repair. A refusal comes with
    no words, so there are none here."""


@dataclass(frozen=True)
class NotTaken:
    """A fix the model wrote, whose claim, branch or pull request was refused.

    `failure` is what refused it, as it was raised: whether a later try may get
    past it is the caller's to judge. `reading` is what the model said of the
    code, with no pull request on it, and `branch` the one the fix was written
    to, `None` where that write did not land."""

    failure: Exception
    reading: ProposedFix
    branch: str | None


@dataclass(frozen=True)
class Stopped:
    """The incident stopped being wanted while a fix was being worked out.
    Nothing was written after that was known."""


type FixAnswer = ProposedFix | NoRepository | NotAnswered | Declined | NotTaken | Stopped
