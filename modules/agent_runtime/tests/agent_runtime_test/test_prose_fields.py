"""A prose field of an answer, read so that a bad one costs itself alone.

The model is asked for a sentence and sometimes sends something else. A number
is still an answer and is written out; anything structural is read as no answer,
because a dict written out reaches a human as `{'a': 1}`, which reads as an
answer and is not one.
"""

from __future__ import annotations

import pytest
from agent_runtime import prose_however_it_arrived
from argus_testkit import Scenario, the_answer_was


@pytest.mark.unit
@pytest.mark.parametrize(("arrived", "read"), [
    pytest.param("some sentence", "some sentence", id="a-sentence-as-it-is"),
    pytest.param("", "", id="nothing-written-is-still-words"),
    pytest.param(42, "42", id="a-whole-number"),
    pytest.param(0, "0", id="zero-is-an-answer"),
    pytest.param(0.25, "0.25", id="a-fraction"),
    pytest.param(None, None, id="unanswered"),
    pytest.param({"a": 1}, None, id="an-object"),
    pytest.param(["some sentence"], None, id="a-list")
])
def test_a_prose_field_is_read_however_it_arrived(arrived: object, read: str | None) -> None:
    Scenario() \
        .when(
            lambda: prose_however_it_arrived(arrived)
        ) \
        .then(
            the_answer_was(read)
        )
