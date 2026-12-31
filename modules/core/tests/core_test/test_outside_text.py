"""Words from outside Argus, as text that can be sent on and kept."""

from __future__ import annotations

import json

import pytest
from argus_testkit import Scenario, the_answer_was
from core.outside_text import SaidOutside
from pydantic import TypeAdapter


@pytest.mark.unit
@pytest.mark.parametrize(
    ("said", "kept"),
    [
        pytest.param("\x00\x00INFO started", "��INFO started", id="nulls"),
        pytest.param("INFO paid \ud83d", "INFO paid �", id="a-first-half"),
        pytest.param("\ude00 and on", "� and on", id="a-second-half")
    ]
)
def test_what_could_not_be_sent_or_stored_is_replaced(said: str, kept: str) -> None:
    Scenario() \
        .given(said) \
        .when(lambda: TypeAdapter(SaidOutside).validate_python(said)) \
        .then(the_answer_was(kept))


@pytest.mark.unit
def test_every_other_character_is_left_as_it_was_written() -> None:
    # A whole emoji among them, which as JSON is written as the two halves.
    some_words = "WARN חשבון לא נמצא \U0001f600\n\tat line 7\x1b[0m"

    Scenario() \
        .given(as_json := json.dumps(some_words)) \
        .when(lambda: TypeAdapter(SaidOutside).validate_json(as_json)) \
        .then(the_answer_was(some_words))
