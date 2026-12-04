"""How many times an eval asks the model each case, and how many must pass.

The model samples, so one answer is a draw and not a verdict: each case is
asked a number of times and scored as a rate. That number is the caller's to
set, not a file's - the workflow that runs the evals states it, and a run by
hand sets it in the environment - so every eval reads it here, and none keeps a
figure of its own.

A bar is a share rather than a count, so it means the same at any number of
samples. Kept exact (`Fraction`), because a float share times a count can land
a hair above a whole number - `0.56 * 100` is `56.00000000000001` - and its
ceiling then asks for one pass more than the bar says. A bar re-derived from a
pool can be a hundredth.

How many samples run at once is a separate figure, and fixed. Ten at once is
the only width any run has taken, and a wider batch started all at once would
put every sample against one rate limit, where a retry that cannot be waited
out ends a run as out of time and is scored as a lapse.
"""

from __future__ import annotations

import math
import os
from fractions import Fraction
from typing import Final

# Where the number of samples a case is asked for is read from.
THE_RUNS_PER_CASE_VARIABLE: Final = "EVAL_RUNS_PER_CASE"

# Unset, ten: the fewest at which a rate catches a regression. At five a 95%
# interval spans some forty points either side and distinguishes nothing short
# of total failure; at ten it is nearer twenty-five. Fewer is for checking the
# harness, not for scoring a model.
THE_DEFAULT_RUNS_PER_CASE: Final = 10

# How many of a case's samples are asked at once, whatever the batch.
AT_ONCE: Final = 10


def the_runs_per_case() -> int:
    """How many times each case is asked, as the environment says - or ten,
    where it says nothing or is empty (as a workflow passes an input left
    blank).

    Refuses anything else but a whole number of at least one, naming the
    variable, so a mistyped figure fails the run as it is collected rather than
    after it has been billed for.
    """
    said = os.environ.get(THE_RUNS_PER_CASE_VARIABLE, "").strip()

    if not said:
        return THE_DEFAULT_RUNS_PER_CASE

    try:
        runs = int(said)
    except ValueError:
        raise ValueError(
            f"{THE_RUNS_PER_CASE_VARIABLE} must be a whole number of samples, and it "
            f"is [{said}]."
        ) from None

    if runs < 1:
        raise ValueError(
            f"{THE_RUNS_PER_CASE_VARIABLE} must be at least 1, and it is [{runs}]."
        )

    return runs


def the_passes_needed(share: Fraction, taken: int) -> int:
    """How many of `taken` samples have to pass for a batch to meet `share`:
    the share of the batch, rounded up, since a bar is met and not approached."""
    return math.ceil(share * taken)
