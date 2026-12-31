"""The model that turns passages into vectors.

The one collaborator every other suite replaces with a double, which is exactly
why it needs a suite of its own: a seam nothing ever exercises is a seam
that works until the day it is used. What the port promises - one vector per
text, in order, at one width, the same text always the same vector - is asked
of it beside the double by the port's suite (`test_port.py`). What is here is
what only a model can answer.

It runs in this process. No key, no network, no bill - which is why it was
chosen, and the reasons are worth stating plainly because retrieval quality is
not among them. A hosted model trained on code would rank better than a small
general-purpose English one; what this buys instead is that indexing costs
nothing, that an incident never waits on a vendor, and that nothing external has
to be faked for a suite to run.

And whether a text fits the window the model reads. The model reads so many
tokens and drops the rest without a word, so a passage longer than that is
embedded by its start alone - and only the model's own tokeniser can say where
that is.

Marked `integration` because it loads a model, the party the adapter's job is
talking to. Nothing here is fast, and nothing here should be asked of a unit
test.

The first test is the only one that asks whether the model is any good, and it
asks the smallest useful version of the question: does code that does what a
description describes come out nearer than code that does something else. That
is the whole claim retrieval by meaning rests on, and if it fails here the
decision to embed locally is the thing to revisit.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from embedding_fastembed import ModelNotFetched, a_fit_check, an_embedder, load
from repository_index import IndexSettings

# The model a deployment that sets none indexes with, which is the one worth
# asking about.
THE_DEFAULT_MODEL = as_handed(IndexSettings)().repository_index_embedding_model

SOME_TEXT = "def summary() -> None:\n    return None\n"

# Past the window of every model a deployment configures - bge-small reads 512
# tokens - since each of these plain words is at least one token of its own.
SOME_TEXT_LONGER_THAN_THE_WINDOW = " ".join(["spend"] * 2000)

# What the description is about, and the two passages it must choose between.
A_DESCRIPTION_OF_DIVIDING_BY_ZERO = "divides by a count that can be zero"

SOME_CODE_THAT_DIVIDES = (
    "def average_spend(purchases):\n"
    "    return total(purchases) / len(purchases)\n"
)
SOME_CODE_ABOUT_SOMETHING_ELSE = (
    "def render_footer(request):\n"
    "    return template('footer.html')\n"
)


@pytest.mark.integration
def test_code_is_nearer_a_description_of_what_it_does_than_unrelated_code() -> None:
    # The claim retrieval by meaning rests on, at its smallest. Neither passage
    # contains the words of the description - one says `len(purchases)` and the
    # other says nothing about counting at all - so a substring search would
    # find neither, which is the case this whole channel exists for.
    Scenario() \
        .given(
            some_texts := [
                A_DESCRIPTION_OF_DIVIDING_BY_ZERO,
                SOME_CODE_THAT_DIVIDES,
                SOME_CODE_ABOUT_SOMETHING_ELSE
            ]
        ) \
        .when(lambda: an_embedder(THE_DEFAULT_MODEL).passages(some_texts)) \
        .then(_the_second_is_nearer_the_first_than_the_third_is())


@pytest.mark.integration
def test_a_model_nobody_has_is_refused_rather_than_quietly_replaced() -> None:
    # What makes `REPOSITORY_INDEX_EMBEDDING_MODEL` a setting rather than a comment:
    # the name is carried to the library and used. A named model that fell back
    # to the built-in one would leave a benchmark comparing two models that were
    # the same model, and every figure it produced would be about nothing.
    Scenario() \
        .given(a_model_nobody_has := "not-a-model/does-not-exist") \
        .when(
            attempting(lambda: an_embedder(a_model_nobody_has).passages([SOME_TEXT]))
        ) \
        .then(an_error_was_raised(ValueError))


@pytest.mark.integration
def test_a_short_text_fits_the_window_the_model_reads() -> None:
    Scenario() \
        .when(lambda: a_fit_check(THE_DEFAULT_MODEL)([SOME_TEXT])) \
        .then(the_answer_was([True]))


@pytest.mark.integration
def test_a_text_longer_than_the_window_the_model_reads_does_not_fit() -> None:
    # The case the check exists for: the model would embed its start and drop
    # the rest, and nothing else would ever say so.
    Scenario() \
        .when(lambda: a_fit_check(THE_DEFAULT_MODEL)([SOME_TEXT_LONGER_THAN_THE_WINDOW])) \
        .then(the_answer_was([False]))


@pytest.mark.integration
def test_each_text_is_answered_in_the_order_it_was_given() -> None:
    # A batch out and a batch back, paired by position - as the embedder's are.
    Scenario() \
        .given(some_texts := [SOME_TEXT_LONGER_THAN_THE_WINDOW, SOME_TEXT]) \
        .when(lambda: a_fit_check(THE_DEFAULT_MODEL)(some_texts)) \
        .then(the_answer_was([False, True]))


@pytest.mark.integration
def test_a_fit_for_a_model_nobody_has_is_refused_rather_than_quietly_answered() -> None:
    # A window read off some other model would cut every passage to a length
    # the configured one never reads by.
    Scenario() \
        .given(a_model_nobody_has := "not-a-model/does-not-exist") \
        .when(
            attempting(lambda: a_fit_check(a_model_nobody_has)([SOME_TEXT]))
        ) \
        .then(an_error_was_raised(ValueError))


@pytest.mark.integration
def test_a_model_loaded_ahead_is_the_one_a_text_is_then_embedded_with() -> None:
    # What a process that embeds in a loop does before its loop: the files are
    # had and the model runs, so nothing is left for the first text to fail of.
    def load_then_embed() -> list[list[float]]:
        load(THE_DEFAULT_MODEL)

        return an_embedder(THE_DEFAULT_MODEL).passages([SOME_TEXT])

    Scenario() \
        .when(load_then_embed) \
        .then(the_answer_was(an_embedder(THE_DEFAULT_MODEL).passages([SOME_TEXT])))


@pytest.mark.integration
def test_loading_a_model_nobody_has_is_refused_before_anything_is_downloaded() -> None:
    # A wrong name is a setting's, and no waiting mends it. Said as a download
    # that failed, the process would wait at its start for ever.
    Scenario() \
        .given(
            a_model_nobody_has := "not-a-model/does-not-exist",
            fetch := Mock(spec=_fetching)
        ) \
        .when(attempting(lambda: load(a_model_nobody_has, fetch=fetch))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(a_model_nobody_has),
            _nothing_was_fetched(fetch)
        ))


@pytest.mark.integration
@pytest.mark.parametrize("failure", [
    # The library gives up on a host that answers with an error in a class of
    # its own choosing, and lets the failure of one it cannot reach through as
    # the client under it raised it.
    pytest.param(ValueError("Could not load model from any source."), id="given up on"),
    pytest.param(ConnectionError("no route to host"), id="never reached"),
    pytest.param(OSError("no space left on device"), id="no room for it")
])
def test_a_model_that_could_not_be_downloaded_is_said_as_that(failure: Exception) -> None:
    Scenario() \
        .given(fetch := Mock(spec=_fetching, side_effect=failure)) \
        .when(attempting(lambda: load(THE_DEFAULT_MODEL, fetch=fetch))) \
        .then(all_of(
            an_error_was_raised(ModelNotFetched),
            the_error_mentioned(THE_DEFAULT_MODEL),
            the_error_mentioned(str(failure))
        ))


def _fetching(model_name: str) -> None:
    """The shape of what puts a model's files on the disk."""


def _nothing_was_fetched(fetch: Any) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if fetch.call_count:
            raise AssertionError(
                f"Expected nothing downloaded, and it was asked for {fetch.call_args_list}."
            )

        return True

    return assertion


def _the_second_is_nearer_the_first_than_the_third_is(
) -> Assertion[list[list[float]]]:
    """That the description is nearer the code that does it than the code that does not.

    Cosine, because that is what the collection is created with - asserting
    nearness by any other measure would be asserting something the store does
    not do.
    """
    def the_second_is_nearer(vectors: list[list[float]]) -> bool:
        description, does_it, does_not = vectors
        near = _cosine(description, does_it)
        far = _cosine(description, does_not)

        if near <= far:
            raise AssertionError(
                f"Expected code that divides by a count to be nearer "
                f"[{A_DESCRIPTION_OF_DIVIDING_BY_ZERO}] than unrelated code is. "
                f"It scored [{near:.4f}] against the other's [{far:.4f}]."
            )

        return True

    return the_second_is_nearer


def _cosine(one: list[float], another: list[float]) -> float:
    dot = sum(a * b for a, b in zip(one, another, strict=True))
    length = (sum(a * a for a in one) ** 0.5) * (sum(b * b for b in another) ** 0.5)

    return dot / length if length else 0.0
