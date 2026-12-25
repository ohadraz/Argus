"""How a sender's adapter says a delivery could not be read."""

from __future__ import annotations

from typing import Self

from pydantic import ValidationError


class AlertUnreadable(Exception):
    """A delivery the sender's shape does not fit.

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
