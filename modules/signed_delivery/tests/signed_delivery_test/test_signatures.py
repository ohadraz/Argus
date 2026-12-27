"""Whether the signature a delivery states is the one it should.

Every one but the expected signature answers no, whatever it holds: whoever found the
address chooses what is in the header, and an error raised for nonsense is an answer of
500 to a stranger, where a refusal is owed.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from signed_delivery import is_the_signature

THE_EXPECTED = "sha256=5f1d8c7e"


@pytest.mark.unit
def test_the_expected_signature_is_the_signature() -> None:
    Scenario() \
        .when(lambda: is_the_signature(THE_EXPECTED, expected=THE_EXPECTED)) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("stated", [
    pytest.param(None, id="none-at-all"),
    pytest.param("", id="empty"),
    pytest.param("sha256=5f1d8c7f", id="wrong-in-its-last-character"),
    pytest.param(THE_EXPECTED[:-1], id="cut-short"),
    pytest.param(f"{THE_EXPECTED}0", id="running-on"),
    pytest.param(THE_EXPECTED.upper(), id="cased-otherwise"),
    pytest.param("sha256=\u05d0\u00e9", id="not-ascii"),
    pytest.param("sha256=\udcff", id="a-byte-that-is-no-text")
])
def test_anything_else_is_not_and_is_no_error(stated: str | None) -> None:
    Scenario() \
        .when(lambda: is_the_signature(stated, expected=THE_EXPECTED)) \
        .then(the_answer_was(expected=False))
