"""The claims made about what a resumed walk's reads found of a flag change.

The flag's suite asks the two questions a walk resumed after its worker died asks
after a change, and the claims about them are said here rather than among its
cases. The same claims about a change through the deployment platform are its
adapter's suite's own.

Whether a claimed change was made: made, with what puts it back and when; not
landed, saying what of the claim's is out there all the same, or nothing; or
refused as the write itself would refuse it on the same estate - the read is the
write's own rule without the write, so the one way to say it agrees with the
write is to ask the write.

Whether a performed change is still as Argus left it: still Argus's, somebody's
change since - saying what was found - or nobody can say, saying why.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from argus_testkit import Assertion
from mitigation_contract import ChangeFound, ChangeRefused, Made, NotMade, UndoDescriptor


def it_was_made(descriptor: UndoDescriptor, made_at: datetime | None) -> Assertion[Any]:
    """Made, answered with `descriptor` and dated `made_at` - `None` where
    nothing says when."""
    def assertion(answered: Made[Any] | NotMade[Any]) -> bool:
        if not isinstance(answered, Made):
            raise AssertionError(
                f"Expected the change found made at [{made_at}] as {descriptor!r}, got "
                f"[{answered!r}]."
            )

        wrong = {
            field: (expected, getattr(answered, field))
            for field, expected in (("descriptor", descriptor), ("made_at", made_at))
            if getattr(answered, field) != expected
        }

        if wrong:
            raise AssertionError(
                f"Expected the change found made at [{made_at}] as {descriptor!r}, and "
                f"{wrong} differed (expected, got)."
            )

        return True

    return assertion


def nothing_landed(left_behind: UndoDescriptor | None = None) -> Assertion[Any]:
    """The claim's change is not out there, and the write is still to make -
    carrying `left_behind`, what of the claim's is out there all the same: the
    plan, where this claim's suspension stands, so a walk that stops before it
    writes still has what puts the suspension back. `None` where nothing of
    the claim's is out there at all."""
    def assertion(answered: Made[Any] | NotMade[Any]) -> bool:
        if not isinstance(answered, NotMade):
            raise AssertionError(
                f"Expected nothing found landed, leaving {left_behind!r} behind, got "
                f"[{answered!r}]."
            )

        if answered.left_behind != left_behind:
            raise AssertionError(
                f"Expected nothing found landed, leaving {left_behind!r} behind, and it "
                f"left {answered.left_behind!r}."
            )

        return True

    return assertion


def it_refused_as_the_write_does(write: Callable[[], object]) -> Assertion[Exception | None]:
    """The read refused, and `write` - asked on the same estate - refuses with the
    same type and in the same words: changed since, performed and what it left
    behind included."""
    def assertion(refused: Exception | None) -> bool:
        if refused is None:
            raise AssertionError("Expected the read refused as the write is, got an answer.")

        try:
            write()
        except Exception as by_the_write:
            if (type(by_the_write), _said(by_the_write)) != (type(refused), _said(refused)):
                raise AssertionError(
                    f"Expected the read refused as the write is, [{type(by_the_write).__name__}: "
                    f"{_said(by_the_write)!r}], got [{type(refused).__name__}: "
                    f"{_said(refused)!r}]."
                ) from None

            return True

        raise AssertionError(
            f"Expected the write refused as the read was, [{type(refused).__name__}: "
            f"{refused}], and the write answered."
        )

    return assertion


def it_is_still_argus_s() -> Assertion[ChangeFound]:
    """Still as Argus left it, with nothing of anybody else's found."""
    def assertion(found: ChangeFound) -> bool:
        if found.still_argus_s is not True or found.found is not None:
            raise AssertionError(
                f"Expected the change found still Argus's with nothing else found, got "
                f"[{found.still_argus_s}] finding [{found.found}]."
            )

        return True

    return assertion


def it_was_changed_since(mentioning: str, *more: str) -> Assertion[ChangeFound]:
    """Somebody's change since, saying what was found - naming `mentioning` and
    each of `more`."""
    def assertion(found: ChangeFound) -> bool:
        if found.still_argus_s is not False or found.found is None:
            raise AssertionError(
                f"Expected the change found changed since, saying what was found, got "
                f"[{found.still_argus_s}] finding [{found.found}]."
            )

        missing = [each for each in (mentioning, *more) if each not in found.found]

        if missing:
            raise AssertionError(
                f"Expected what was found to name {[mentioning, *more]}, got [{found.found}]."
            )

        return True

    return assertion


def nobody_can_say(mentioning: str, *more: str) -> Assertion[ChangeFound]:
    """Neither still Argus's nor somebody's: the check could not be made, and
    says why - naming `mentioning` and each of `more`."""
    def assertion(found: ChangeFound) -> bool:
        if found.still_argus_s is not None or not found.found:
            raise AssertionError(
                f"Expected nobody able to say whose the change is, saying why, got "
                f"[{found.still_argus_s}] finding [{found.found}]."
            )

        missing = [each for each in (mentioning, *more) if each not in found.found]

        if missing:
            raise AssertionError(
                f"Expected why nobody can say to name {[mentioning, *more]}, got [{found.found}]."
            )

        return True

    return assertion


def _said(refused: Exception) -> object:
    """What a refusal says: the whole of a write tool's refusal - its kind, its
    words, what it left behind and whether its change had landed - and the words
    of anything else."""
    return refused.refusal if isinstance(refused, ChangeRefused) else str(refused)
