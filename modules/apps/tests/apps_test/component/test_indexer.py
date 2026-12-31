"""Two processes keeping one index, as while a new copy replaces the old one, and as when
a stack's one pass is asked for beside a process that goes on.

What a pass does is `repository_index`'s and tested there. This is about the pass as the
root makes it: whose turn it is, which is a lock in the database, asked of a real one,
over a real store. The code host and the embedder are stood in for: one would reach the
provider, the other load a model.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from typing import Any, Final, override
from unittest.mock import create_autospec

import pytest
from apps.indexer import the_indexers_pass
from argus_testkit import Assertion, Kept, Scenario, all_of, as_handed, these_were_collected
from code_host import CodeHostReads
from core.embedding import Embedder, Fits
from postgres import connect_from_env
from qdrant_client import QdrantClient
from repository_index import IndexSettings, catch_up_every, nearest
from target_repository import PYTEST_COLLECTS, SuiteNaming, TargetRepository
from vector_store_qdrant import QdrantSearch
from vector_store_qdrant.indexing import QdrantIndex

# The commit deployed, and the one before it, which a process that asked a moment
# earlier is still working from. One file, and what it says at each.
THE_DEPLOYED_SHA = "cbe7bc3"
THE_SHA_BEFORE_IT = "9abaec7"
SOME_FILE = "src/shop/summary.py"
WHAT_IT_SAYS = "def summary() -> int:\n    return 2"
WHAT_IT_SAID = "def summary() -> int:\n    return 1"
SAID_AT = {THE_DEPLOYED_SHA: WHAT_IT_SAYS, THE_SHA_BEFORE_IT: WHAT_IT_SAID}

SOME_REPOSITORY = TargetRepository(name="owner/some-service",
                                   deployed_branch="dont-care",
                                   source_paths=("src/shop",),
                                   suite_naming=SuiteNaming(PYTEST_COLLECTS))

# More than the store holds, so a passage that should not be there is seen.
MORE_THAN_IT_HOLDS = 10
DONT_CARE_VECTOR = [1.0]

# What a wait here may last before the case fails of it. None is reached in one that
# passes.
_LONGEST_WAIT_SECONDS: Final = 10.0

# What the lock says where it is waited for (`postgres.taking_turns`), and so how a case
# knows that a pass is waiting without looking at the clock.
_WHO_SAYS_IT_WAITS: Final = "postgres.taking_turns"
_THAT_IT_WAITS: Final = "waiting for another pass to end"


@pytest.mark.component
def test_a_pass_begun_during_another_leaves_nothing_of_an_older_commit_behind(
        client: QdrantClient, a_clean_database: None) -> None:
    # The one that asked first is still at the commit before. Made now, it writes a
    # passage the other has already looked for and not found, so nobody forgets it, and
    # the mark says the index is current: a search answers with code nobody runs.
    another_said = Kept[bool]()

    def another_begins() -> None:
        another_said.take(_a_pass(client, at=THE_SHA_BEFORE_IT)())

    Scenario() \
        .given(the_pass := _a_pass(client, at=THE_DEPLOYED_SHA, meanwhile=another_begins)) \
        .when(the_pass) \
        .then(all_of(
            these_were_collected(another_said, [False]),
            _the_index_holds(client, [WHAT_IT_SAYS])
        ))


@pytest.mark.component
def test_the_one_pass_waits_for_another_to_end_and_is_then_made(a_clean_database: None) -> None:
    # Whoever asked for it reads the index next, and the other pass may have begun from a
    # commit older than the one deployed since. Not made, a stack starts its services over
    # an index that is behind.
    happened = Kept[str]()

    Scenario() \
        .when(lambda: _the_one_pass_asked_for_during_another(
            the_one=lambda: happened.take("the one pass was made"),
            the_other_ends=lambda: happened.take("the other pass ended"))) \
        .then(these_were_collected(happened, ["the other pass ended", "the one pass was made"]))


def _the_one_pass_asked_for_during_another(*,
                                           the_one: Callable[[], None],
                                           the_other_ends: Callable[[], None]) -> None:
    """A process that goes on makes a pass; while it does, another process is started for
    its one pass; and only once that one is waiting does the first one's pass end."""
    asked_for: list[Future[bool]] = []

    with _told_when_one_waits() as one_waits, ThreadPoolExecutor() as beside:
        def the_other() -> bool:
            asked_for.append(beside.submit(
                lambda: the_indexers_pass(connect_from_env, lambda: _done(the_one), once=True)
            ))
            one_waits.wait(_LONGEST_WAIT_SECONDS)

            return _done(the_other_ends)

        the_indexers_pass(connect_from_env, the_other, once=False)
        asked_for[0].result(_LONGEST_WAIT_SECONDS)


def _done(step: Callable[[], None]) -> bool:
    """`step` made as a pass, which never says to look again at once."""
    step()

    return False


@contextmanager
def _told_when_one_waits() -> Iterator[Event]:
    """Set once a pass says that it waits its turn."""
    one_waits = Event()

    class _Listening(logging.Handler):
        @override
        def emit(self, record: logging.LogRecord) -> None:
            if record.getMessage() == _THAT_IT_WAITS:
                one_waits.set()

    said_by = logging.getLogger(_WHO_SAYS_IT_WAITS)
    listening, level_before = _Listening(), said_by.level
    said_by.addHandler(listening)
    said_by.setLevel(logging.INFO)

    try:
        yield one_waits
    finally:
        said_by.removeHandler(listening)
        said_by.setLevel(level_before)


def _a_pass(client: QdrantClient,
            *,
            at: str,
            meanwhile: Callable[[], None] = lambda: None) -> Callable[[], bool]:
    """A pass as the process that goes on makes it, bringing `SOME_REPOSITORY` to the
    commit `at` - `meanwhile` happening once it knows what the store holds of a file and
    has written nothing yet."""
    settings = _some_build_settings()

    def catch_up() -> bool:
        catch_up_every(
            (SOME_REPOSITORY,),
            settings=settings,
            stores=settings.opened_for_each((SOME_REPOSITORY,),
                                            lambda collection: QdrantIndex(client, collection)),
            connections=connect_from_env,
            code=_a_code_host(at),
            embed=_an_embedder(meanwhile),
            fits=_everything_fits(),
            out_of_reach=()
        )

        return False

    return lambda: the_indexers_pass(connect_from_env, catch_up, once=False)


def _some_build_settings() -> IndexSettings:
    return as_handed(IndexSettings)(repository_index_collection="apps_indexer_test",
                                    repository_index_embedding_model="dont-care",
                                    repository_index_max_lines=60,
                                    repository_index_chunk_overlap=10)


def _a_code_host(head: str) -> Any:
    """The code host's reads port over one repository, whose deployed branch is at `head`."""
    code = create_autospec(CodeHostReads, instance=True)
    code.head_of.return_value = head
    code.source_at.side_effect = lambda sha, **_: {SOME_FILE: SAID_AT[sha]}
    # It cannot say, so each pass considers the whole repository.
    code.paths_changed_between.return_value = None

    return code


def _an_embedder(meanwhile: Callable[[], None]) -> Any:
    """A model answering one vector per text, whatever it says, `meanwhile` happening
    before it does."""
    def embedded(texts: list[str]) -> list[list[float]]:
        meanwhile()

        return [DONT_CARE_VECTOR for _ in texts]

    embed = create_autospec(Embedder, instance=True)
    embed.passages.side_effect = embedded

    return embed


def _everything_fits() -> Any:
    fits = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [True for _ in texts]

    return fits


def _the_index_holds(client: QdrantClient, expected: list[str]) -> Assertion[object]:
    """What a search of the repository's collection finds, asked for more than it holds."""
    def assertion(_: object) -> bool:
        searches = _some_build_settings().opened_for_each(
            (SOME_REPOSITORY,), lambda collection: QdrantSearch(client, collection)
        )
        held = sorted(passage.chunk.text
                      for passage in nearest(searches[SOME_REPOSITORY], DONT_CARE_VECTOR,
                                             MORE_THAN_IT_HOLDS, floor=None, source_paths=()))

        if held != expected:
            raise AssertionError(
                f"Expected the index to hold the passages {expected}, and it holds {held}."
            )

        return True

    return assertion
