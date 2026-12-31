"""The embedder's port, as every adapter of it answers.

What the port promises, asked of each adapter: the fastembed adapter, running
each model a deployment configures, and the in-memory double
(`embedder_double`). A model holds no seed - it answers every text from its
weights - so only the double is built from one. A promise one keeps and the
other does not fails here, so the double cannot drift from the port, and the
port names nothing only a model could answer.

The promises and nothing beyond them. Whether a passage lands nearer a
description of what it does, and that a model nobody has is refused, are the
adapter's own suite's (`test_embedding.py`).

The fastembed rows load a model, so they are `integration`; the double's own
cases are `unit`.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    the_answer_was,
)
from core.embedding import Embedder
from embedder_double import EmbedderState, HeldVector, InMemoryEmbedder
from embedding_fastembed import an_embedder
from incident_memory import IncidentMemorySettings
from repository_index import IndexSettings

# Each distinct model a deployment that sets none runs with: the repository
# index's and long-term memory's. One row where the two name the same model,
# since a row per setting would ask one model the same questions twice.
THE_DEFAULT_MODELS = sorted({
    as_handed(IndexSettings)().repository_index_embedding_model,
    as_handed(IncidentMemorySettings)().incident_memory_embedding_model
})

SOME_TEXT = "def summary() -> None:\n    return None\n"
SOME_SHORT_TEXT = "a"
SOME_LONG_TEXT = (
    "def retry_payment(order):\n"
    "    for attempt in range(MAX_ATTEMPTS):\n"
    "        if charge(order).succeeded:\n"
    "            return attempt\n"
)
A_TEXT_OF_NO_CHARACTERS = ""
A_TEXT_OF_SPACES_ALONE = "   "
A_TEXT_OF_BLANK_LINES_ALONE = "\n\n"

# The double's width: any at all, since the port promises one width rather
# than which.
SOME_WIDTH = 4
SOME_HELD_VECTOR = (0.5, -0.25, 0.125, 1.0)
SOME_OTHER_HELD_VECTOR = (-1.0, 0.75, 0.0, 0.25)
A_VECTOR_OF_NO_LENGTH = (0.0,) * SOME_WIDTH
A_WIDTH_HOLDING_NO_FIGURE = 0

DONT_CARE_STATE = EmbedderState(width=SOME_WIDTH)


def _in_memory(state: EmbedderState) -> Embedder:
    return InMemoryEmbedder(state)


def _fastembed_running(model: str) -> Callable[[EmbedderState], Embedder]:
    def fastembed(_state: EmbedderState) -> Embedder:
        # A model holds no seed: it answers every text from its weights.
        return an_embedder(model)

    return fastembed


type _StandsUp = Callable[[EmbedderState], Embedder]

EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    *(pytest.param(_fastembed_running(model), id=f"fastembed-{model}")
      for model in THE_DEFAULT_MODELS)
])


@pytest.mark.integration
@EVERY_ADAPTER
def test_each_text_gets_the_vector_it_has_alone_in_the_order_given(
    stand_up: _StandsUp
) -> None:
    # The order is the contract: what comes back is paired with what went in by
    # position alone. Texts of uneven length, because a batch is padded to its
    # longest and a padded text must still mean what it means alone.
    Scenario() \
        .given(embed := stand_up(DONT_CARE_STATE)) \
        .given(some_texts := [SOME_LONG_TEXT, SOME_SHORT_TEXT, SOME_TEXT]) \
        .given(each_alone := [embed.passages([text])[0] for text in some_texts]) \
        .when(lambda: embed.passages(some_texts)) \
        .then(_each_the_vector_its_text_has_alone(each_alone))


@pytest.mark.integration
@EVERY_ADAPTER
def test_every_vector_is_one_width_whatever_the_batch(stand_up: _StandsUp) -> None:
    # A collection is made with one width and refuses any other, so a width
    # that moved between batches is a store refusing every file after the first.
    Scenario() \
        .given(embed := stand_up(DONT_CARE_STATE)) \
        .given(some_first_batch := embed.passages([SOME_TEXT, SOME_SHORT_TEXT])) \
        .when(lambda: some_first_batch + embed.passages([SOME_LONG_TEXT])) \
        .then(_every_vector_is_one_width_of_some_figures())


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_same_text_twice_in_a_batch_is_the_same_vector(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(embed := stand_up(DONT_CARE_STATE)) \
        .when(lambda: embed.passages([SOME_TEXT, SOME_TEXT])) \
        .then(_the_two_vectors_are_one())


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_same_text_is_the_same_vector_from_any_embedder_built_alike(
    stand_up: _StandsUp
) -> None:
    # What a search by meaning rests on: the read server embeds a question with
    # its own embedder, against passages the index's embedded - and a re-index
    # rewrites only what changed.
    Scenario() \
        .given(embed := stand_up(DONT_CARE_STATE)) \
        .given(an_embedder_built_alike := stand_up(DONT_CARE_STATE)) \
        .given(first := embed.passages([SOME_TEXT])) \
        .when(lambda: an_embedder_built_alike.passages([SOME_TEXT])) \
        .then(_the_vectors_the_first_embedder_gave(first))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("a_question", [
    pytest.param(SOME_TEXT, id="of-some-words"),
    pytest.param(A_TEXT_OF_NO_CHARACTERS, id="of-no-characters")
])
def test_a_question_has_a_vector_as_wide_as_a_passage_and_of_some_length(
    stand_up: _StandsUp, a_question: str
) -> None:
    # The two are compared with each other, and a store refuses a width that is not its
    # collection's.
    Scenario() \
        .given(embed := stand_up(DONT_CARE_STATE)) \
        .given(the_width := len(embed.passages([SOME_TEXT])[0])) \
        .when(lambda: [embed.question(a_question)]) \
        .then(_every_vector_is_this_wide_and_of_some_length(the_width))


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_same_question_is_the_same_vector_from_any_embedder_built_alike(
    stand_up: _StandsUp
) -> None:
    Scenario() \
        .given(embed := stand_up(DONT_CARE_STATE)) \
        .given(an_embedder_built_alike := stand_up(DONT_CARE_STATE)) \
        .given(first := [embed.question(SOME_TEXT)]) \
        .when(lambda: [an_embedder_built_alike.question(SOME_TEXT)]) \
        .then(_the_vectors_the_first_embedder_gave(first))


@pytest.mark.integration
@EVERY_ADAPTER
def test_an_empty_batch_is_answered_with_no_vectors(stand_up: _StandsUp) -> None:
    # A file cut into no passages asks for nothing, and is answered nothing.
    Scenario() \
        .given(embed := stand_up(DONT_CARE_STATE)) \
        .when(lambda: embed.passages([])) \
        .then(_no_vectors())


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("a_text_with_nothing_to_read", [
    pytest.param(A_TEXT_OF_NO_CHARACTERS, id="no-characters"),
    pytest.param(A_TEXT_OF_SPACES_ALONE, id="spaces-alone"),
    pytest.param(A_TEXT_OF_BLANK_LINES_ALONE, id="blank-lines-alone")
])
def test_a_text_with_nothing_to_read_gets_a_vector_of_the_width_and_of_some_length(
    stand_up: _StandsUp,
    a_text_with_nothing_to_read: str
) -> None:
    # A file the index cuts by lines is cut into windows kept whole, so a window
    # of its blank lines alone is embedded beside every other window of the
    # file: refusing it would refuse the batch. And it has length, because a
    # vector of none is near nothing - a blank passage would never be found and
    # a blank question would find nothing, with no error either way.
    Scenario() \
        .given(embed := stand_up(DONT_CARE_STATE)) \
        .given(the_width := len(embed.passages([SOME_TEXT])[0])) \
        .when(lambda: embed.passages([SOME_TEXT, a_text_with_nothing_to_read])) \
        .then(_every_vector_is_this_wide_and_of_some_length(the_width))


@pytest.mark.unit
def test_the_double_answers_a_text_it_holds_with_the_vector_held_for_it() -> None:
    # What lets a caller's suite rank: it seeds the vectors whose nearness it
    # asserts on, and leaves every other text to the double.
    Scenario() \
        .given(embed := InMemoryEmbedder(EmbedderState(
            width=SOME_WIDTH,
            held=(HeldVector(text=SOME_TEXT, vector=SOME_HELD_VECTOR),)
        ))) \
        .when(lambda: embed.passages([SOME_SHORT_TEXT, SOME_TEXT])[1]) \
        .then(_the_vector_held_was_answered(list(SOME_HELD_VECTOR)))


@pytest.mark.unit
def test_the_double_keeps_every_batch_it_was_asked_in_order() -> None:
    # The callers' suites assert on what was embedded and how often - an empty
    # batch is a call like any other.
    Scenario() \
        .given(embed := InMemoryEmbedder(DONT_CARE_STATE)) \
        .given(calling(lambda: embed.passages([SOME_TEXT, SOME_SHORT_TEXT]))) \
        .given(calling(lambda: embed.passages([]))) \
        .given(calling(lambda: embed.passages([SOME_LONG_TEXT]))) \
        .when(lambda: embed.asked) \
        .then(_the_batches_asked_were((
            (SOME_TEXT, SOME_SHORT_TEXT),
            (),
            (SOME_LONG_TEXT,)
        )))


@pytest.mark.unit
def test_the_double_keeps_every_question_apart_from_the_passages() -> None:
    # Which side a text was embedded as is what a caller can get wrong.
    Scenario() \
        .given(embed := InMemoryEmbedder(DONT_CARE_STATE)) \
        .given(calling(lambda: embed.passages([SOME_TEXT]))) \
        .given(calling(lambda: embed.question(SOME_SHORT_TEXT))) \
        .when(lambda: (embed.asked, embed.questions)) \
        .then(the_answer_was((((SOME_TEXT,),), (SOME_SHORT_TEXT,))))


@pytest.mark.unit
@pytest.mark.parametrize("seed", [
    pytest.param(EmbedderState(width=A_WIDTH_HOLDING_NO_FIGURE), id="a-width-of-no-figure"),
    pytest.param(EmbedderState(width=SOME_WIDTH, held=(
        HeldVector(text=SOME_TEXT, vector=SOME_HELD_VECTOR),
        HeldVector(text=SOME_TEXT, vector=SOME_OTHER_HELD_VECTOR)
    )), id="a-text-held-twice"),
    pytest.param(EmbedderState(width=SOME_WIDTH, held=(
        HeldVector(text=SOME_TEXT, vector=SOME_HELD_VECTOR[:-1]),
    )), id="a-vector-held-narrower"),
    pytest.param(EmbedderState(width=SOME_WIDTH, held=(
        HeldVector(text=SOME_TEXT, vector=(*SOME_HELD_VECTOR, 0.0)),
    )), id="a-vector-held-wider"),
    pytest.param(EmbedderState(width=SOME_WIDTH, held=(
        HeldVector(text=SOME_TEXT, vector=A_VECTOR_OF_NO_LENGTH),
    )), id="a-vector-held-of-no-length")
])
def test_the_double_refuses_a_seed_no_model_could_answer_from(seed: EmbedderState) -> None:
    # A model answers each text with one vector, at one width, and never with
    # one of no width or no length.
    Scenario() \
        .when(attempting(lambda: InMemoryEmbedder(seed))) \
        .then(an_error_was_raised(ValueError))


def _each_the_vector_its_text_has_alone(
    expected: list[list[float]]
) -> Assertion[list[list[float]]]:
    def each_the_vector_its_text_has_alone(vectors: list[list[float]]) -> bool:
        if vectors != expected:
            raise AssertionError(
                f"Expected [{len(expected)}] vectors, each the one its text has alone "
                f"and in the order given, and [{len(vectors)}] came back that differ."
            )

        return True

    return each_the_vector_its_text_has_alone


def _the_vectors_the_first_embedder_gave(
    expected: list[list[float]]
) -> Assertion[list[list[float]]]:
    def the_vectors_the_first_embedder_gave(vectors: list[list[float]]) -> bool:
        if vectors != expected:
            raise AssertionError(
                "Expected an embedder built alike to answer the same text with the "
                "vector the first one gave, and the two differ."
            )

        return True

    return the_vectors_the_first_embedder_gave


def _no_vectors() -> Assertion[list[list[float]]]:
    def no_vectors(vectors: list[list[float]]) -> bool:
        if vectors:
            raise AssertionError(
                f"Expected an empty batch to be answered with no vectors, and "
                f"[{len(vectors)}] came back."
            )

        return True

    return no_vectors


def _the_vector_held_was_answered(expected: list[float]) -> Assertion[list[float]]:
    def the_vector_held_was_answered(vector: list[float]) -> bool:
        if vector != expected:
            raise AssertionError(
                f"Expected the text held to be answered with the vector held for it, "
                f"{expected}, and it was {vector}."
            )

        return True

    return the_vector_held_was_answered


def _every_vector_is_one_width_of_some_figures() -> Assertion[list[list[float]]]:
    def every_vector_is_one_width(vectors: list[list[float]]) -> bool:
        widths = sorted({len(vector) for vector in vectors})

        if len(widths) != 1 or widths[0] == 0:
            raise AssertionError(
                f"Expected every vector to be one width of some figures, "
                f"and they ran {widths}."
            )

        return True

    return every_vector_is_one_width


def _every_vector_is_this_wide_and_of_some_length(
    width: int
) -> Assertion[list[list[float]]]:
    def every_vector_is_this_wide_and_of_some_length(vectors: list[list[float]]) -> bool:
        widths = [len(vector) for vector in vectors]
        lengths = [math.hypot(*vector) for vector in vectors]

        if not vectors or widths != [width] * len(vectors) or not all(lengths):
            raise AssertionError(
                f"Expected every vector [{width}] wide and of some length, and they "
                f"ran {widths} wide, of lengths {lengths}."
            )

        return True

    return every_vector_is_this_wide_and_of_some_length


def _the_two_vectors_are_one() -> Assertion[list[list[float]]]:
    def the_two_vectors_are_one(vectors: list[list[float]]) -> bool:
        first, second = vectors

        if first != second:
            raise AssertionError(
                "Expected one text twice in a batch to be one vector, and the two differ."
            )

        return True

    return the_two_vectors_are_one


def _the_batches_asked_were(
    expected: tuple[tuple[str, ...], ...]
) -> Assertion[tuple[tuple[str, ...], ...]]:
    def the_batches_asked_were(asked: tuple[tuple[str, ...], ...]) -> bool:
        if asked != expected:
            raise AssertionError(
                f"Expected the batches asked to be {expected}, and they were {asked}."
            )

        return True

    return the_batches_asked_were
