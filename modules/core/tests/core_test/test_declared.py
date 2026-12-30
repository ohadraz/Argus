from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final

import pytest
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting
from core import WrittenStr, services_left_out
from pydantic import TypeAdapter, ValidationError

SOME_SERVICE: Final = "checkout"
ANOTHER_SERVICE: Final = "payments"
A_THIRD_SERVICE: Final = "search"


@pytest.mark.unit
@pytest.mark.parametrize("written", ["a", "checkout", "the checkout service"])
def test_a_name_somebody_wrote_is_kept_as_it_was_written(written: str) -> None:
    Scenario() \
        .when(
            _read_as_a_name(written)
        ) \
        .then(
            _it_is(written)
        )


@pytest.mark.unit
@pytest.mark.parametrize("written", ["", " ", " checkout", "checkout ", "checkout\n"])
def test_a_blank_name_and_one_with_a_space_at_an_end_are_refused(written: str) -> None:
    Scenario() \
        .when(
            attempting(_read_as_a_name(written))
        ) \
        .then(
            an_error_was_raised(ValidationError)
        )


@pytest.mark.unit
def test_every_service_a_list_leaves_out_is_named_in_the_order_asked() -> None:
    Scenario() \
        .when(
            lambda: services_left_out([A_THIRD_SERVICE, SOME_SERVICE, ANOTHER_SERVICE],
                                      [SOME_SERVICE])
        ) \
        .then(
            _it_is(f"[{A_THIRD_SERVICE}], [{ANOTHER_SERVICE}]")
        )


@pytest.mark.unit
def test_a_list_that_names_every_service_leaves_none_out() -> None:
    Scenario() \
        .when(
            lambda: services_left_out([SOME_SERVICE], [ANOTHER_SERVICE, SOME_SERVICE])
        ) \
        .then(
            _it_is(None)
        )


@pytest.mark.unit
def test_where_nothing_is_declared_no_service_is_left_out() -> None:
    # The one setting says where every service's is.
    Scenario() \
        .when(
            lambda: services_left_out([SOME_SERVICE], [])
        ) \
        .then(
            _it_is(None)
        )


def _read_as_a_name(written: str) -> Callable[[], str]:
    return lambda: TypeAdapter(WrittenStr).validate_python(written)


def _it_is(expected: str | None) -> Assertion[Any]:
    def assertion(found: Any) -> bool:
        if found != expected:
            raise AssertionError(f"Expected {expected!r}, and got {found!r}.")

        return True

    return assertion
