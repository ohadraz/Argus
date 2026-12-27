"""How a sender's adapter refuses a delivery it cannot vouch for, or cannot read."""

from __future__ import annotations

from typing import Self

from pydantic import ValidationError


class AlertUnverified(Exception):
    """A delivery that did not come from the sender, or did not arrive intact.

    Raised before anything in it is read, because what a delivery can say opens
    an incident, and an incident may end in a change to production: a forged one
    would have Argus act on something nobody measured.
    """


class AlertUnreadable(Exception):
    """A delivery the sender's shape does not fit.

    Apart from `AlertUnverified`, because the two say different things to
    whoever looks: that is the sender's identity, this is its input.

    The sender's input rather than a fault in Argus, so refused rather than
    failed: a sender sends a failure again, and a delivery that could not be
    read once reads no better the next time. Says what was wrong with it, as
    the error that found it said, and never what the delivery held.
    """

    @classmethod
    def where_refused(cls, refused: ValidationError) -> Self:
        """A delivery read into an `Alert` that `Alert` refused: each field it
        refused and the rule that field broke, or the rule alone where it is
        about the alert as a whole."""
        return cls("; ".join(
            ": ".join([*(str(part) for part in problem["loc"]), problem["msg"]])
            for problem in refused.errors(include_url=False, include_input=False)
        ))
