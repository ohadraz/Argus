"""How likely a count of failed requests is by chance alone (spec §16).

Internal to `anomaly`: what a recovery has to hold for and whether a rise is
noise are both judged by it.
"""

from __future__ import annotations

from math import exp, lgamma, log
from typing import Final

# What a share times a count may fall short of the whole number it is.
A_ROUNDING: Final = 1e-9


def chance_of_at_most(failures: int, requests: int, failing: float) -> float:
    """The chance that `failures` or fewer of `requests` fail, where each does
    with chance `failing`.

    Summed away from the likeliest, in logarithms, so that a minute of a million
    requests costs no more than one of ten: downwards where that many are fewer
    than usual, and as what is left of more than that failing where they are not."""
    if failures < 0:
        return 0.0

    if failures >= requests:
        return 1.0

    if failing >= 1:
        return 0.0

    if failures >= requests * failing:
        return 1 - chance_of_at_most(requests - failures - 1, requests, 1 - failing)

    likeliest = exp(
        lgamma(requests + 1) - lgamma(failures + 1) - lgamma(requests - failures + 1)
        + failures * log(failing) + (requests - failures) * log(1 - failing)
    )
    total = term = likeliest

    for count in range(failures, 0, -1):
        term *= count / (requests - count + 1) * (1 - failing) / failing
        total += term
        if term <= total * A_ROUNDING:
            break

    return total
