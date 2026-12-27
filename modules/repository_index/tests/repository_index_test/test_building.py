"""Which collection a build of the index keeps its passages in, and what a
deployment may set the loop's pace and a file's cutting to.

A vector means something only beside vectors the same model made, so the
collection is the embedding model's own. And a passage is an answer only about the
service it was cut from, so it is that service's own too.

Each bound on the settings is asked from both sides: a value beyond it is
refused, and the value at its edge - the bound itself where the bound admits
it, the nearest value inside it where it does not - is kept as it was given.
Read from what a case hands over alone, never from the environment the suite
runs in or a developer's `.env`, either of which could hold a value for a field
the case does not name.
"""

from __future__ import annotations

import math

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
from pydantic import ValidationError
from repository_index.building import IndexSettings
from target_repository import TargetRepository

from repository_index_test.framework.builders import a_repository, some_build_settings

ANOTHER_EMBEDDING_MODEL = "another-embedding-model"
ANOTHER_REPOSITORY = "owner/another-service"
ANOTHER_DIRECTORY = "src/payments"

# Each bound as `IndexSettings` declares it, mirrored rather than read off the
# field: where the line is drawn is the claim.
THE_INTERVAL_FLOOR = 0.0  # repository_index_interval_seconds: gt
THE_MAX_LINES_FLOOR = 0  # repository_index_max_lines: gt
THE_OVERLAP_FLOOR = 0  # repository_index_chunk_overlap: ge
THE_LOWEST_SIMILARITY = 0.0  # repository_index_similarity_floor: ge
THE_HIGHEST_SIMILARITY = 1.0  # repository_index_similarity_floor: le


@pytest.mark.unit
def test_another_embedding_model_keeps_its_passages_in_another_collection() -> None:
    # A vector means something only beside vectors the same model made, so a
    # pass built by another model never writes into this one's collection.
    Scenario() \
        .when(
            lambda: some_build_settings(embedding_model=ANOTHER_EMBEDDING_MODEL
                                        ).collection(a_repository())
        ) \
        .then(_not(some_build_settings().collection(a_repository())))


@pytest.mark.unit
@pytest.mark.parametrize("another", [
    pytest.param(a_repository(name=ANOTHER_REPOSITORY), id="another-repository"),
    # Two services in one repository, each in directories of its own.
    pytest.param(a_repository(source_paths=(ANOTHER_DIRECTORY,)), id="another-service-in-it")
])
def test_another_service_keeps_its_passages_in_another_collection(
    another: TargetRepository
) -> None:
    # Kept in one, a question about either would be answered from the source of
    # both, and a pass over one would forget every file of the other.
    Scenario() \
        .when(lambda: some_build_settings().collection(another)) \
        .then(_not(some_build_settings().collection(a_repository())))


@pytest.mark.unit
def test_each_repository_is_paired_with_what_was_opened_on_its_own_collection() -> None:
    # The pairing the process that fills the collections and the one that searches
    # them both take: got the wrong way round, a search finds another service's
    # source, or nothing.
    settings = some_build_settings()
    some_repository = a_repository()
    some_other_repository = a_repository(name=ANOTHER_REPOSITORY)

    Scenario() \
        .when(
            lambda: settings.opened_for_each((some_repository, some_other_repository),
                                             lambda collection: f"opened on {collection}")
        ) \
        .then(
            the_answer_was({
                some_repository: f"opened on {settings.collection(some_repository)}",
                some_other_repository: f"opened on {settings.collection(some_other_repository)}"
            })
        )


@pytest.mark.unit
@pytest.mark.parametrize(("field", "beyond_its_bound"), [
    # A loop that never pauses asks the repository for its head as fast as
    # the code host will answer.
    pytest.param("repository_index_interval_seconds", THE_INTERVAL_FLOOR,
                 id="a-loop-that-never-pauses"),
    # A passage of no lines holds nothing, and a file cut into them is never
    # cut at all.
    pytest.param("repository_index_max_lines", THE_MAX_LINES_FLOOR,
                 id="passages-of-no-lines"),
    # An overlap below nothing repeats fewer lines than none.
    pytest.param("repository_index_chunk_overlap", THE_OVERLAP_FLOOR - 1,
                 id="an-overlap-below-nothing"),
    # Below the lowest score there is, the floor refuses nothing it says it does.
    pytest.param("repository_index_similarity_floor",
                 math.nextafter(THE_LOWEST_SIMILARITY, -math.inf),
                 id="a-floor-below-every-score"),
    # Above the highest, no passage is ever near enough.
    pytest.param("repository_index_similarity_floor",
                 math.nextafter(THE_HIGHEST_SIMILARITY, math.inf),
                 id="a-floor-above-every-score")
])
def test_a_setting_beyond_its_bound_is_refused(field: str, beyond_its_bound: float) -> None:
    Scenario() \
        .given(
            beyond_its_bound
        ) \
        .when(
            attempting(
                lambda: as_handed(IndexSettings).model_validate({field: beyond_its_bound})
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned(field)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("field", "at_its_edge"), [
    pytest.param("repository_index_interval_seconds",
                 math.nextafter(THE_INTERVAL_FLOOR, math.inf),
                 id="the-shortest-pause"),
    pytest.param("repository_index_max_lines", THE_MAX_LINES_FLOOR + 1,
                 id="passages-of-one-line"),
    # No overlap: every window starts where the last one ended.
    pytest.param("repository_index_chunk_overlap", THE_OVERLAP_FLOOR,
                 id="no-overlap"),
    pytest.param("repository_index_similarity_floor", THE_LOWEST_SIMILARITY,
                 id="a-floor-that-admits-every-passage"),
    pytest.param("repository_index_similarity_floor", THE_HIGHEST_SIMILARITY,
                 id="a-floor-only-the-same-words-reach")
])
def test_a_setting_at_the_edge_of_its_bound_is_kept(field: str, at_its_edge: float) -> None:
    # The boundary each refusal above is drawn at, from the side a deployment
    # may choose: the bound where it is admitted, the nearest value inside it
    # where it is not.
    Scenario() \
        .given(
            at_its_edge
        ) \
        .when(
            lambda: as_handed(IndexSettings).model_validate({field: at_its_edge})
        ) \
        .then(
            _it_kept(field, at_its_edge)
        )


def _not(other: str) -> Assertion[str]:
    def assertion(collection: str) -> bool:
        if collection == other:
            raise AssertionError(f"Expected a collection other than [{other}], got the same.")

        return True

    return assertion


def _it_kept(field: str, expected: float) -> Assertion[IndexSettings]:
    """That a setting came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: IndexSettings) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept
