"""What the repository index's suites build to hand the code under test.

The window is shared because three suites stand in for the same port, and a
stand-in written three times is three answers to how the embedder's window is
counted."""

from __future__ import annotations

from unittest.mock import Mock, create_autospec

from argus_testkit import as_handed
from core.embedding import Fits
from repository_index.building import IndexSettings
from target_repository import PYTEST_COLLECTS, SuiteNaming, TargetRepository

# The repository an index is built of - the first thing its recipe says.
SOME_REPOSITORY = "owner/some-service"
# The directories the service lives in - the target repository's to say, and
# part of the recipe a build's mark is filed under.
SOME_DIRECTORY = "src/shop"
# The most lines a window holds where a file nothing here parses is cut, and
# the most lines a window repeats of the one before - there, and wherever a
# Python passage is too long for the embedder. A pair `IndexSettings` would accept,
# said out loud rather than defaulted, and part of the recipe a build's mark is
# filed under.
SOME_MAX_LINES = 60
SOME_OVERLAP = 10
# The collection the settings name, which each model's own is named from. Its
# spelling matters to no case: the store a build is handed is bound to its
# collection where it is built.
DONT_CARE_COLLECTION = "repository_index_building_test"
# The model the settings name. No case loads it - the embedder is always a
# double - but it is part of the recipe a build's mark is filed under.
SOME_EMBEDDING_MODEL = "some-embedding-model"


def everything_fits() -> Fits:
    """An embedder's window nothing here reaches, for the cases not about what
    the embedder reads."""
    fits: Mock = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [True for _ in texts]

    return fits


def fits_in(lines: int) -> Fits:
    """An embedder's window of `lines` lines of what is embedded - heading and
    signature included, as the real one counts them in tokens."""
    fits: Mock = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [len(text.splitlines()) <= lines for text in texts]

    return fits


def fits_in_weighing(lines: int, heavy: str, as_lines: int) -> Fits:
    """An embedder's window of `lines` lines, as `fits_in`, where a line
    saying `heavy` takes the room of `as_lines` - a long line, as the real
    one counts it in tokens."""
    fits: Mock = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [
        sum(as_lines if line == heavy else 1 for line in text.splitlines()) <= lines
        for text in texts
    ]

    return fits


def a_repository(name: str = SOME_REPOSITORY,
                 source_paths: tuple[str, ...] = (SOME_DIRECTORY,),
                 deployed_branch: str = "dont-care-branch") -> TargetRepository:
    """One service's entry, as a root declares it: the repository that holds it
    and the directories of it that are the service."""
    return TargetRepository(name=name,
                            deployed_branch=deployed_branch,
                            source_paths=source_paths,
                            suite_naming=SuiteNaming(PYTEST_COLLECTS))


def some_build_settings(embedding_model: str = SOME_EMBEDDING_MODEL) -> IndexSettings:
    return as_handed(IndexSettings)(
        repository_index_collection=DONT_CARE_COLLECTION,
        repository_index_embedding_model=embedding_model,
        repository_index_max_lines=SOME_MAX_LINES,
        repository_index_chunk_overlap=SOME_OVERLAP
    )
