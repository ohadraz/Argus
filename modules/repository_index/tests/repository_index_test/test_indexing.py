"""Turning a repository's files into the points that go into the store.

The step between cutting and storing. Files in, points out: each point one
chunk, the vector that chunk embedded to, and an id derived from what it says.

Two things are decided here and neither is visible from outside once wrong.

A file is embedded in one call rather than a chunk at a time. Not for the round
trips - the embedder runs in this process and there are none - but because
batch inference is several times faster than the same work done one text at a
time. Per file rather than per repository, so what is held in memory at once is
one file's chunks and not a whole codebase's.

An id is a hash of the path, the lines a chunk spans and what it embeds - its
heading and its text. That is what lets a re-index ask the store what it already
holds and embed only what actually changed. The lines are in it because a
reader is handed them: a function pushed down by something added above it is
the same text at other lines, and held at the old ones it sends the reader to
lines that now say something else. Embedding it again is the price, paid
locally. A random id could not tell anything apart at all.

The embedder and the window it reads are injected. They are the collaborators
here that would otherwise load a model, and a unit test that loads a model is a
unit test nobody runs.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core.embedding import Fits
from repository_index.chunking import the_text_embedded
from repository_index.indexing import (
    Candidate,
    Embedder,
    Point,
    candidates_for,
    points_of,
)

SOME_DIRECTORY = "src/shop"
SOME_TEXT_PATH = f"{SOME_DIRECTORY}/notes.txt"
SOME_PYTHON_PATH = f"{SOME_DIRECTORY}/summary.py"
SOME_PATH_OUT_OF_SCOPE = "elsewhere/scenarios.py"

# Two top-level functions, so the file is two chunks - and of different lengths,
# so a vector derived from the text tells them apart. A pair that embedded
# identically would let a misordered batch pass unnoticed.
SOME_SOURCE_OF_TWO_CHUNKS = "\n".join([
    "def first() -> None:",
    "    return None",
    "",
    "",
    "def second_one_that_is_longer() -> None:",
    "    return None"
])

# The same file after something was added above it. `first` is word for word
# what it was and sits two lines further down.
THE_SAME_SOURCE_PUSHED_DOWN = "\n".join([
    "# a note somebody added at the top",
    "",
    "def first() -> None:",
    "    return None",
    "",
    "",
    "def second_one_that_is_longer() -> None:",
    "    return None"
])

# The same file with the second function's body edited in place: `first` is
# word for word what it was, at the lines it was at.
THE_SAME_SOURCE_WITH_THE_SECOND_EDITED = "\n".join([
    "def first() -> None:",
    "    return None",
    "",
    "",
    "def second_one_that_is_longer() -> None:",
    "    return 0"
])

# One method, word for word, in two classes of one file - what every class
# defining the same `__str__` holds, once a class is cut into its methods.
THE_SAME_METHOD_IN_TWO_CLASSES = "\n".join([
    "class One:",
    "    def __str__(self) -> str:",
    "        return 'same'",
    "",
    "",
    "class Two:",
    "    def __str__(self) -> str:",
    "        return 'same'"
])

SOME_TEXT = "a line of prose that is not code at all"

# A file with no structure this module understands, long enough to be cut more
# than one way - which is what makes the bounds observable at all.
SOME_PROSE_OF_TWELVE_LINES = "\n".join(f"line {number}" for number in range(1, 13))


# Required by every call here and asserted by none of them: these cases cut
# Python at its own definitions, which the window bounds do not govern. The
# cases that do assert on them name their own numbers, on the spot.
DONT_CARE_MAX_LINES = 60
DONT_CARE_OVERLAP = 10

# What a heading takes of the embedder's window, in the lines `_fits_in` counts.
THE_HEADING_LINES = 1


@pytest.mark.unit
def test_every_chunk_of_a_file_in_scope_becomes_a_candidate() -> None:
    Scenario() \
        .given(
            some_files := {SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS},
            the_service_lives_in := SOME_DIRECTORY
        ) \
        .when(
            lambda: candidates_for(
                some_files,
                the_service_lives_in,
                max_lines=DONT_CARE_MAX_LINES,
                overlap=DONT_CARE_OVERLAP,
                fits=_everything_fits()
            )
        ) \
        .then(
            all_of(
                _exactly_this_many_candidates(2),
                _every_candidate_names(SOME_PYTHON_PATH)
            )
        )


@pytest.mark.unit
def test_a_file_outside_the_scope_contributes_nothing() -> None:
    # The harness that stages incidents, kept out of the index for the reason it
    # is kept out of the substring channel: an agent that retrieves it is
    # retrieving how its own incidents are made.
    Scenario() \
        .given(
            some_files := {
                SOME_TEXT_PATH: SOME_TEXT,
                SOME_PATH_OUT_OF_SCOPE: SOME_SOURCE_OF_TWO_CHUNKS
            },
            the_service_lives_in := SOME_DIRECTORY
        ) \
        .when(
            lambda: candidates_for(
                some_files,
                the_service_lives_in,
                max_lines=DONT_CARE_MAX_LINES,
                overlap=DONT_CARE_OVERLAP,
                fits=_everything_fits()
            )
        ) \
        .then(
            all_of(
                _exactly_this_many_candidates(1),
                _no_candidate_names(SOME_PATH_OUT_OF_SCOPE)
            )
        )


@pytest.mark.unit
def test_a_file_is_embedded_in_one_call_however_many_chunks_it_has() -> None:
    # Batch inference is several times faster than the same texts one at a
    # time, and the shape of the call is what decides whether it happens - it
    # is not something to retrofit once the repository is large.
    embed = _an_embedder()

    Scenario() \
        .given(
            one_files_passages := _the_candidates_of(
                {SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS}
            )
        ) \
        .when(lambda: points_of(one_files_passages, embed)) \
        .then(
            all_of(
                _the_embedder_was_called(embed, times=1),
                _exactly_this_many_points(2)
            )
        )


@pytest.mark.unit
def test_each_file_is_embedded_on_its_own() -> None:
    # The other half of the batching decision, and the reason it is not one
    # call for everything: what is held in memory at once is one file's chunks
    # and its vectors, whatever size the repository grows to.
    embed = _an_embedder()

    Scenario() \
        .given(
            two_files_passages := _the_candidates_of({
                SOME_TEXT_PATH: SOME_TEXT,
                SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS
            })
        ) \
        .when(lambda: points_of(two_files_passages, embed)) \
        .then(
            all_of(
                _the_embedder_was_called(embed, times=2),
                _exactly_this_many_points(3)
            )
        )


@pytest.mark.unit
def test_what_is_embedded_is_each_passage_under_its_heading() -> None:
    # The heading is what a search by a module's or a method's name finds, and
    # a passage embedded bare is found only by the words inside it.
    embed = _an_embedder()
    one_files_passages = _the_candidates_of({SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS})

    Scenario() \
        .when(lambda: points_of(one_files_passages, embed)) \
        .then(
            _the_embedder_was_asked(
                embed, [the_text_embedded(one.chunk) for one in one_files_passages]
            )
        )


@pytest.mark.unit
def test_each_point_carries_the_vector_returned_for_its_own_text() -> None:
    # A batch of texts goes out and a batch of vectors comes back, and nothing
    # says the two line up except the code that pairs them. A chunk wearing its
    # neighbour's vector is retrieved for the wrong query and looks perfectly
    # well from outside.
    Scenario() \
        .given(
            two_files_passages := _the_candidates_of({
                SOME_TEXT_PATH: SOME_TEXT,
                SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS
            })
        ) \
        .when(lambda: points_of(two_files_passages, _an_embedder())) \
        .then(_every_point_embedded_its_own_text())


@pytest.mark.unit
def test_a_chunk_that_moved_is_named_afresh() -> None:
    # A reader is handed the lines a passage spans and reads them. A function
    # pushed down the file by something added above it, kept under its old
    # name, would never be written again - and would go on sending the reader
    # to the lines it used to be at.
    before = _the_candidates_of({SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS})

    Scenario() \
        .given(
            the_file_after_an_insert := {
                SOME_PYTHON_PATH: THE_SAME_SOURCE_PUSHED_DOWN
            }
        ) \
        .when(
            lambda: candidates_for(
                the_file_after_an_insert,
                SOME_DIRECTORY,
                max_lines=DONT_CARE_MAX_LINES,
                overlap=DONT_CARE_OVERLAP,
                fits=_everything_fits()
            )
        ) \
        .then(_it_holds_none_of_the_ids_of(before))


@pytest.mark.unit
def test_two_chunks_of_one_file_do_not_share_an_id() -> None:
    # The other half of the same rule. Ids that collided within a file would
    # have the second chunk overwrite the first, and a file would be indexed one
    # passage deep however long it is.
    Scenario() \
        .given(
            some_files := {SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS}
        ) \
        .when(
            lambda: candidates_for(
                some_files,
                SOME_DIRECTORY,
                max_lines=DONT_CARE_MAX_LINES,
                overlap=DONT_CARE_OVERLAP,
                fits=_everything_fits()
            )
        ) \
        .then(_every_id_is_distinct())


@pytest.mark.unit
def test_one_method_in_two_classes_of_a_file_is_two_candidates() -> None:
    # Word for word the same text at the same path, and two places a fix might
    # belong. Each sits at lines of its own, and the lines are in the id, so
    # the second is not written over the first.
    the_class_lines_and_the_two_methods = 4

    Scenario() \
        .given(
            some_files := {SOME_PYTHON_PATH: THE_SAME_METHOD_IN_TWO_CLASSES}
        ) \
        .when(
            lambda: candidates_for(
                some_files,
                SOME_DIRECTORY,
                max_lines=DONT_CARE_MAX_LINES,
                overlap=DONT_CARE_OVERLAP,
                fits=_everything_fits()
            )
        ) \
        .then(
            all_of(
                _exactly_this_many_candidates(the_class_lines_and_the_two_methods),
                _every_id_is_distinct()
            )
        )


@pytest.mark.unit
def test_a_method_whose_class_was_renamed_is_named_afresh() -> None:
    # Its text and its lines are what they were, and what it embeds is not:
    # the heading names the class. Kept under its old name, the store would go
    # on holding a vector embedded under a class the file no longer has.
    the_first_class_line = "class One:"
    some_other_class_line = "class Renamed:"
    the_methods_first_line = 2
    the_methods_last_line = 3
    the_method_before = _the_candidate_spanning(
        _the_candidates_of({SOME_PYTHON_PATH: THE_SAME_METHOD_IN_TWO_CLASSES}),
        the_methods_first_line, the_methods_last_line
    )

    Scenario() \
        .given(
            the_file_with_the_class_renamed := {
                SOME_PYTHON_PATH: THE_SAME_METHOD_IN_TWO_CLASSES.replace(the_first_class_line,
                                                                         some_other_class_line)
            }
        ) \
        .when(
            lambda: candidates_for(
                the_file_with_the_class_renamed,
                SOME_DIRECTORY,
                max_lines=DONT_CARE_MAX_LINES,
                overlap=DONT_CARE_OVERLAP,
                fits=_everything_fits()
            )
        ) \
        .then(
            _the_candidate_spanning_is_named_other_than(the_methods_first_line,
                                                        the_methods_last_line,
                                                        the_method_before)
        )


@pytest.mark.unit
def test_the_same_text_in_two_files_is_two_candidates() -> None:
    # The path is part of the id. Two services that both declare an identical
    # helper are two places a fix might belong, and an id that could not tell
    # them apart would index one and silently lose the other.
    some_shared_helper = "def helper() -> None:\n    return None"

    Scenario() \
        .given(
            some_files := {
                f"{SOME_DIRECTORY}/one.py": some_shared_helper,
                f"{SOME_DIRECTORY}/two.py": some_shared_helper
            }
        ) \
        .when(
            lambda: candidates_for(
                some_files,
                SOME_DIRECTORY,
                max_lines=DONT_CARE_MAX_LINES,
                overlap=DONT_CARE_OVERLAP,
                fits=_everything_fits()
            )
        ) \
        .then(
            all_of(
                _exactly_this_many_candidates(2),
                _every_id_is_distinct()
            )
        )


@pytest.mark.unit
def test_nothing_to_embed_does_not_reach_the_model_at_all() -> None:
    # The other side of scope being applied before embedding: a repository with
    # nothing in it for us leaves no passages, and no passages must cost no
    # call. The filtering itself is `candidates_for`'s and is asserted there -
    # what is asserted here is that an empty list is not handed to a model.
    embed = _an_embedder()

    Scenario() \
        .given(
            nothing_was_cut := _the_candidates_of(
                {SOME_PATH_OUT_OF_SCOPE: SOME_SOURCE_OF_TWO_CHUNKS}
            )
        ) \
        .when(lambda: points_of(nothing_was_cut, embed)) \
        .then(
            all_of(
                _exactly_this_many_points(0),
                _the_embedder_was_called(embed, times=0)
            )
        )


@pytest.mark.unit
def test_a_chunk_the_store_already_holds_is_not_embedded_again() -> None:
    # The whole reason an id is a hash of what a passage is. The store is asked
    # what it holds before anything is embedded, so a function an edit beside
    # it left where it was costs nothing to re-index.
    held = _the_ids_of(
        _the_candidates_of({SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS})
    )
    embed = _an_embedder()

    Scenario() \
        .given(
            the_passages_after_an_edit := _the_candidates_of(
                {SOME_PYTHON_PATH: THE_SAME_SOURCE_WITH_THE_SECOND_EDITED}
            )
        ) \
        .when(
            lambda: points_of(the_passages_after_an_edit, embed, held)
        ) \
        .then(
            all_of(
                _exactly_this_many_points(1),
                _no_point_carries_an_id_in(held)
            )
        )


@pytest.mark.unit
def test_a_file_wholly_unchanged_is_not_embedded_at_all() -> None:
    # The common case on a push that touched one file: every other file is
    # word for word what it was, and must cost nothing.
    the_files_passages = _the_candidates_of(
        {SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS}
    )
    held = _the_ids_of(the_files_passages)
    embed = _an_embedder()

    Scenario() \
        .when(
            lambda: points_of(the_files_passages, embed, held)
        ) \
        .then(
            all_of(
                _exactly_this_many_points(0),
                _the_embedder_was_called(embed, times=0)
            )
        )


@pytest.mark.unit
def test_an_empty_store_means_everything_is_embedded() -> None:
    # Backfill is not a second code path. It is this one, reconciling from a
    # store that holds nothing.
    embed = _an_embedder()

    Scenario() \
        .given(
            the_files_passages := _the_candidates_of(
                {SOME_PYTHON_PATH: SOME_SOURCE_OF_TWO_CHUNKS}
            ),
            the_store_holds_nothing := frozenset[str]()
        ) \
        .when(
            lambda: points_of(the_files_passages, embed, the_store_holds_nothing)
        ) \
        .then(_exactly_this_many_points(2))


@pytest.mark.unit
def test_the_bounds_a_pass_is_given_are_what_the_fallback_cuts_by() -> None:
    # The configured pair arriving where it is used. Nothing else here would
    # notice if it did not: a pass that quietly cut by some default of its own
    # would index the repository perfectly well, and `REPOSITORY_INDEX_MAX_LINES`
    # would be a line in `.env` that changes nothing.
    #
    # A file with no structure this understands, because that is the only case
    # the bounds govern - Python is cut at its own definitions and ignores them.
    # Twelve lines: one passage at any ordinary width, four at this one.
    Scenario() \
        .given(
            some_files := {SOME_TEXT_PATH: SOME_PROSE_OF_TWELVE_LINES},
            a_narrow_window := 4,
            an_overlap_of := 1
        ) \
        .when(
            lambda: candidates_for(
                some_files,
                SOME_DIRECTORY,
                max_lines=a_narrow_window,
                overlap=an_overlap_of,
                fits=_everything_fits()
            )
        ) \
        .then(_exactly_this_many_candidates(4))


@pytest.mark.unit
def test_a_window_wide_enough_for_the_file_cuts_it_once() -> None:
    # The other half of the same claim. Four passages above could be four for
    # any number of reasons; the same file, the same call and a wider window
    # coming back as one is what says the number was read.
    Scenario() \
        .given(
            some_files := {SOME_TEXT_PATH: SOME_PROSE_OF_TWELVE_LINES},
            a_window_wider_than_the_file := 60,
            an_overlap_of := 10
        ) \
        .when(
            lambda: candidates_for(
                some_files,
                SOME_DIRECTORY,
                max_lines=a_window_wider_than_the_file,
                overlap=an_overlap_of,
                fits=_everything_fits()
            )
        ) \
        .then(_exactly_this_many_candidates(1))


@pytest.mark.unit
def test_the_embedders_window_a_pass_is_given_is_what_passages_are_cut_to_fit() -> None:
    # The window arriving where it is used, as the bounds do above: a pass that
    # cut to no window would index perfectly well and embed the start of every
    # long passage alone. The same twelve lines that cut once at a wide window
    # cut four ways when only three of them fit beside the heading.
    some_window_in_lines = 4
    the_lines_that_fit = some_window_in_lines - THE_HEADING_LINES
    the_twelve_lines = 12

    Scenario() \
        .given(
            some_files := {SOME_TEXT_PATH: SOME_PROSE_OF_TWELVE_LINES},
            a_window_wider_than_the_file := 60,
            no_overlap := 0,
            the_embedders_window := _fits_in(some_window_in_lines)
        ) \
        .when(
            lambda: candidates_for(
                some_files,
                SOME_DIRECTORY,
                max_lines=a_window_wider_than_the_file,
                overlap=no_overlap,
                fits=the_embedders_window
            )
        ) \
        .then(_exactly_this_many_candidates(the_twelve_lines // the_lines_that_fit))


def _exactly_this_many_candidates(expected: int) -> Assertion[list[Candidate]]:
    def exactly_this_many_candidates(candidates: list[Candidate]) -> bool:
        if len(candidates) != expected:
            raise AssertionError(
                f"Expected the file to be cut into [{expected}] passages, and "
                f"[{len(candidates)}] came back, spanning "
                f"{[(one.chunk.first_line, one.chunk.last_line) for one in candidates]}."
            )

        return True

    return exactly_this_many_candidates


def _the_ids_of(candidates: list[Candidate]) -> frozenset[str]:
    return frozenset(candidate.id for candidate in candidates)


def _the_candidate_spanning(candidates: list[Candidate],
                            first_line: int,
                            last_line: int) -> Candidate:
    found = [one for one in candidates
             if (one.chunk.first_line, one.chunk.last_line) == (first_line, last_line)]

    if len(found) != 1:
        raise AssertionError(
            f"Expected one passage spanning lines [{first_line}-{last_line}], and "
            f"[{len(found)}] did, among "
            f"{[(one.chunk.first_line, one.chunk.last_line) for one in candidates]}."
        )

    return found[0]


def _the_candidate_spanning_is_named_other_than(first_line: int,
                                                last_line: int,
                                                before: Candidate) -> Assertion[list[Candidate]]:
    def the_candidate_spanning_is_named_other_than(candidates: list[Candidate]) -> bool:
        after = _the_candidate_spanning(candidates, first_line, last_line)

        if after.chunk.text != before.chunk.text:
            raise AssertionError(
                f"Expected the passage at lines [{first_line}-{last_line}] to read as it "
                f"did, [{before.chunk.text}], and it reads [{after.chunk.text}]."
            )

        if after.id == before.id:
            raise AssertionError(
                f"Expected the passage at lines [{first_line}-{last_line}] to be named "
                f"afresh once its class was renamed, and it kept [{before.id}]."
            )

        return True

    return the_candidate_spanning_is_named_other_than


def _no_point_carries_an_id_in(held: frozenset[str]) -> Assertion[list[Point]]:
    def no_point_carries_an_id_in(points: list[Point]) -> bool:
        already = [point.chunk.text for point in points if point.id in held]

        if already:
            raise AssertionError(
                f"Expected no point for a chunk the store already holds, "
                f"and {len(already)} came back: {already}."
            )

        return True

    return no_point_carries_an_id_in


def _an_embedder() -> Any:
    """A model that answers one vector per text, derived from the text itself.

    Derived rather than fixed, so a point wearing another chunk's vector is
    detectable: the vector says which text produced it. The batch's order is
    deliberately not part of it - a vector that encoded its position would agree
    with any pairing at all, including a wrong one.
    """
    embed = create_autospec(Embedder, instance=True)
    embed.side_effect = lambda texts: [_the_vector_for(text) for text in texts]

    return embed


def _everything_fits() -> Any:
    """An embedder's window nothing here reaches: the cases using it are about
    what is named and embedded, not about what the embedder reads."""
    fits = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [True for _ in texts]

    return fits


def _fits_in(lines: int) -> Any:
    """An embedder's window of `lines` lines of what is embedded, heading
    included."""
    fits = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [len(text.splitlines()) <= lines for text in texts]

    return fits


def _the_vector_for(text: str) -> list[float]:
    return [float(len(text))]


def _the_candidates_of(files: Mapping[str, str]) -> list[Candidate]:
    """What these files cut into - the arrangement, not the thing under test.

    A builder rather than a wrapper: the cases below it are about `points_of`,
    and the passages it embeds have to come from somewhere. The bounds are the
    don't-care pair, and the window one nothing reaches, because none of those
    cases is about the cutting.

    Nothing here composes the two into a files-to-points journey. That journey
    is `building.py`'s, it has a component test of its own, and a second one
    living in this file would be a copy free to drift from the pass that
    actually runs.
    """
    return candidates_for(
        files,
        SOME_DIRECTORY,
        max_lines=DONT_CARE_MAX_LINES,
        overlap=DONT_CARE_OVERLAP,
        fits=_everything_fits()
    )


def _exactly_this_many_points(expected: int) -> Assertion[list[Point]]:
    def exactly_this_many_points(points: list[Point]) -> bool:
        if len(points) != expected:
            raise AssertionError(
                f"Expected [{expected}] points, and [{len(points)}] came back, "
                f"naming {[point.chunk.path for point in points]}."
            )

        return True

    return exactly_this_many_points


def _every_candidate_names(path: str) -> Assertion[list[Candidate]]:
    def every_candidate_names(candidates: list[Candidate]) -> bool:
        wrong = [
            one.chunk.path for one in candidates if one.chunk.path != path
        ]

        if wrong:
            raise AssertionError(
                f"Expected every passage to name [{path}], "
                f"and {len(wrong)} of them named {wrong}."
            )

        return True

    return every_candidate_names


def _no_candidate_names(path: str) -> Assertion[list[Candidate]]:
    def no_candidate_names(candidates: list[Candidate]) -> bool:
        if any(one.chunk.path == path for one in candidates):
            raise AssertionError(
                f"Expected no passage to name [{path}], and one did - "
                f"a file outside the scope was cut."
            )

        return True

    return no_candidate_names


def _every_point_embedded_its_own_text() -> Assertion[list[Point]]:
    def every_point_embedded_its_own_text(points: list[Point]) -> bool:
        mismatched = [
            point.chunk.path
            for point in points
            if point.vector != _the_vector_for(the_text_embedded(point.chunk))
        ]

        if mismatched:
            raise AssertionError(
                f"Expected every point to carry the vector its own text "
                f"embedded to, and {len(mismatched)} did not: {mismatched}."
            )

        return True

    return every_point_embedded_its_own_text


def _it_holds_none_of_the_ids_of(
        earlier: list[Candidate]) -> Assertion[list[Candidate]]:
    def it_holds_none_of_the_ids_of(candidates: list[Candidate]) -> bool:
        before = {one.id for one in earlier}
        kept = sorted(
            one.chunk.text for one in candidates if one.id in before
        )

        if kept:
            raise AssertionError(
                f"Expected every chunk that moved to be named afresh, and "
                f"{len(kept)} kept the name it had at its old lines: {kept}."
            )

        return True

    return it_holds_none_of_the_ids_of


def _every_id_is_distinct() -> Assertion[list[Candidate]]:
    def every_id_is_distinct(candidates: list[Candidate]) -> bool:
        ids = [one.id for one in candidates]

        if len(set(ids)) != len(ids):
            raise AssertionError(
                f"Expected every point to have an id of its own, "
                f"and these repeated: {ids}."
            )

        return True

    return every_id_is_distinct


def _the_embedder_was_called(embed: Any, times: int) -> Assertion[list[Point]]:
    def the_embedder_was_called(_: list[Point]) -> bool:
        if embed.call_count != times:
            raise AssertionError(
                f"Expected the embedder to be called [{times}] times, "
                f"and it was called [{embed.call_count}]."
            )

        return True

    return the_embedder_was_called


def _the_embedder_was_asked(embed: Any, texts: list[str]) -> Assertion[list[Point]]:
    def the_embedder_was_asked(_: list[Point]) -> bool:
        asked = [call.args[0] for call in embed.call_args_list]

        if asked != [texts]:
            raise AssertionError(
                f"Expected the embedder to be asked once, for {texts}, and it was "
                f"asked {asked}."
            )

        return True

    return the_embedder_was_asked
