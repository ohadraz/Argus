"""Finding one header of a delivery by its name."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from signed_delivery import the_header

SOME_HEADER = "X-Some-Signature"
SOME_VALUE = "some-value; as it arrived "


@pytest.mark.unit
@pytest.mark.parametrize("arrived_as", [SOME_HEADER, SOME_HEADER.lower(), SOME_HEADER.upper()])
def test_a_header_is_found_however_its_name_was_cased(arrived_as: str) -> None:
    # Header names are case-insensitive, and a framework's mapping may hand them over in
    # lower case. What the header holds is handed on untouched: which part of it counts
    # is its sender's to say.
    Scenario() \
        .given(headers := {"X-Some-Other-Header": "some-other-value", arrived_as: SOME_VALUE}) \
        .when(lambda: the_header(headers, SOME_HEADER)) \
        .then(the_answer_was(SOME_VALUE))


@pytest.mark.unit
def test_a_header_the_delivery_does_not_carry_is_none() -> None:
    Scenario() \
        .given(headers := {f"{SOME_HEADER}-Version": "some-other-value"}) \
        .when(lambda: the_header(headers, SOME_HEADER)) \
        .then(the_answer_was(None))
