"""How likely a count of failed requests is by chance alone."""

import pytest
from anomaly.chance import chance_of_at_most
from argus_testkit import Assertion, Scenario


@pytest.mark.unit
@pytest.mark.parametrize(("failures", "requests", "failing", "expected"), [
    pytest.param(0, 10, 0.1, 0.9 ** 10, id="none of ten"),
    pytest.param(1, 2, 0.5, 0.75, id="one of two, as many as usual"),
    pytest.param(2, 3, 0.1, 1 - 0.1 ** 3, id="two of three, more than usual"),
    pytest.param(-1, 10, 0.1, 0.0, id="fewer than none"),
    pytest.param(-1, 10, 0.0, 0.0, id="fewer than none, where none fail"),
    pytest.param(0, 10, 0.0, 1.0, id="none, where none fail"),
    pytest.param(10, 10, 1.0, 1.0, id="all, where all fail"),
    pytest.param(9, 10, 1.0, 0.0, id="all but one, where all fail")
])
def test_the_chance_of_so_many_failures_or_fewer(
    failures: int, requests: int, failing: float, expected: float
) -> None:
    Scenario() \
        .given(
            requests
        ) \
        .when(
            lambda: chance_of_at_most(failures, requests, failing)
        ) \
        .then(
            _the_chance_is(expected)
        )


def _the_chance_is(expected: float) -> Assertion[float]:
    def matches(actual: float) -> bool:
        if actual != pytest.approx(expected):
            raise AssertionError(f"Expected a chance of {expected}, got {actual}.")

        return True

    return matches
