"""Building the index for a repository at a commit.

Where the pieces meet: read the source at the commit, ask the store what it
already holds, embed only what it does not, put those in, forget what the file
no longer has, and record which commit the passages now describe.

Backfill and incremental are the same call. Nothing branches on "is this the
first time" - an empty store simply holds nothing, so everything is missing and
everything is embedded. `paths` narrows which files are considered, which is
what a push gives you; without it every file in the repository is, and every
file the store still holds that the repository no longer has.

Against both real things. The store holds the passages and the database holds
the mark, and a test that faked either would be asserting that two things it
wrote agree with each other. The embedder and the window it reads stay doubles,
because they would otherwise load a model, and so does the code host, which
would otherwise reach the provider.

The commit is recorded last and only on success. A pass that failed must leave
the difference between the two commits exactly where it was, because that
difference is the retry - there is nothing else that remembers the work is owed.
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import create_autospec

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
)
from code_host import CodeHostReads, RepositoryUnreadable
from core.embedding import Embedder
from repository_index.building import index_repository
from repository_index.catching_up import catch_up
from repository_index.chunking import Chunk
from repository_index.records import get
from repository_index.store import ids_held_for, nearest
from vector_store_qdrant.indexing import QdrantIndex

from repository_index_test.framework.builders import (
    SOME_DIRECTORY,
    SOME_REPOSITORY,
    a_repository,
    everything_fits,
    some_build_settings,
)

SOME_PATH = f"{SOME_DIRECTORY}/summary.py"
ANOTHER_PATH = f"{SOME_DIRECTORY}/accounts.py"
ANOTHER_DIRECTORY = "harness"
SOME_PATH_OUT_OF_SCOPE = f"{ANOTHER_DIRECTORY}/scenarios.py"
A_MISSPELLED_DIRECTORY = "src/shpo"
# What a pass says of a directory named as the service's that no file is in,
# mirrored from `building`.
NO_FILE_IN_A_DIRECTORY = "no file to index in a directory named as the service's"
SOME_SHA = "9abaec7"
A_LATER_SHA = "cbe7bc3"
SOME_SOURCE = "def summary() -> None:\n    return None\n"
ANOTHER_SOURCE = "def accounts() -> None:\n    return None\n"
SOME_EDITED_SOURCE = "def summary() -> int:\n    return 1\n"
# `SOME_SOURCE` after two lines were added above it: `summary` is word for word
# what it was, two lines further down.
SOME_SOURCE_PUSHED_DOWN = "# a note somebody added at the top\n\n" + SOME_SOURCE
# What a reader asks with where every passage is to come back: `_an_embedder`'s
# width, and more passages than any case here stores.
A_VECTOR_NEAR_ENOUGH_TO_ALL = [1.0]
MORE_THAN_ANY_CASE_STORES = 100


@pytest.mark.component
def test_every_file_in_the_repository_ends_up_in_the_store(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    Scenario() \
        .when(
            lambda: _indexed(
                store, records, {SOME_PATH: SOME_SOURCE, ANOTHER_PATH: ANOTHER_SOURCE}
            )
        ) \
        .then(
            all_of(
                _the_store_holds_something_for(store, SOME_PATH),
                _the_store_holds_something_for(store, ANOTHER_PATH)
            )
        )


@pytest.mark.component
def test_a_finished_index_records_the_commit_it_was_built_from(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # Without this the index is current and cannot say so, and the catch-up pass
    # rebuilds it on every pass forever.
    Scenario() \
        .when(lambda: _indexed(store, records, {SOME_PATH: SOME_SOURCE})) \
        .then(_the_recorded_commit_is(records, SOME_SHA))


@pytest.mark.component
def test_a_file_outside_the_scope_never_reaches_the_store(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # The harness that stages incidents. An agent retrieving it is retrieving
    # how its own incidents are made.
    Scenario() \
        .when(
            lambda: _indexed(
                store,
                records,
                {SOME_PATH: SOME_SOURCE, SOME_PATH_OUT_OF_SCOPE: ANOTHER_SOURCE}
            )
        ) \
        .then(_the_store_holds_nothing_for(store, SOME_PATH_OUT_OF_SCOPE))


@pytest.mark.component
def test_a_second_pass_over_unchanged_source_embeds_nothing(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # The common case on every push: one file changed and the rest did not. The
    # rest must cost nothing, which is what the content-derived id is for.
    some_files = {SOME_PATH: SOME_SOURCE, ANOTHER_PATH: ANOTHER_SOURCE}

    Scenario() \
        .given(
            calling(lambda: _indexed(store, records, some_files)),
            embed := _an_embedder()
        ) \
        .when(lambda: _indexed(store, records, some_files, embed=embed)) \
        .then(_the_embedder_was_never_called(embed))


@pytest.mark.component
def test_reindexing_a_changed_file_removes_the_old_version(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # The delete side. Without it the store answers with the passage as it was
    # as well as the passage as it is, and a reader cannot tell which is which.
    _indexed(store, records, {SOME_PATH: SOME_SOURCE})

    Scenario() \
        .when(
            lambda: _indexed_then_read(
                store, records, {SOME_PATH: SOME_EDITED_SOURCE}, SOME_PATH
            )
        ) \
        .then(
            all_of(
                _a_passage_reads("def summary() -> int:\n    return 1"),
                _no_passage_reads("def summary() -> None:\n    return None")
            )
        )


@pytest.mark.component
def test_a_passage_an_edit_above_it_pushed_down_is_held_at_its_new_lines(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # A reader is handed `path:first-last` and reads those lines. Held at the
    # lines it was first stored at, the passage sends the Investigator and
    # Code-Fix to lines that now hold something else - on every push that
    # shifts a file in a running deployment.
    the_passage = "def summary() -> None:\n    return None"
    the_lines_it_was_first_at = (1, 2)
    the_lines_added_above_it = 2
    the_lines_it_is_at_now = (1 + the_lines_added_above_it, 2 + the_lines_added_above_it)
    _indexed(store, records, {SOME_PATH: SOME_SOURCE})

    Scenario() \
        .when(
            lambda: _indexed_then_held(
                store, records, {SOME_PATH: SOME_SOURCE_PUSHED_DOWN}, SOME_PATH
            )
        ) \
        .then(
            all_of(
                _the_passage_is_held_at(the_passage, the_lines_it_is_at_now),
                _the_passage_is_not_held_at(the_passage, the_lines_it_was_first_at)
            )
        )


@pytest.mark.component
def test_naming_the_paths_that_changed_leaves_the_others_alone(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # What a push gives you. A pass told which files moved must not re-examine
    # the rest - and must not drop them either, which is the failure mode worth
    # pinning: a narrowed pass that forgot everything it did not look at.
    _indexed(store, records, {SOME_PATH: SOME_SOURCE, ANOTHER_PATH: ANOTHER_SOURCE})

    Scenario() \
        .when(
            lambda: _indexed(
                store,
                records,
                {SOME_PATH: SOME_EDITED_SOURCE, ANOTHER_PATH: ANOTHER_SOURCE},
                paths=[SOME_PATH]
            )
        ) \
        .then(_the_store_holds_something_for(store, ANOTHER_PATH))


@pytest.mark.component
def test_a_file_a_push_removed_is_forgotten(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # A path named by the push and absent from the source is a deletion. Nothing
    # else would ever forget it: the file is gone, so no later source names it.
    _indexed(store, records, {SOME_PATH: SOME_SOURCE, ANOTHER_PATH: ANOTHER_SOURCE})

    Scenario() \
        .when(
            lambda: _indexed(
                store, records, {ANOTHER_PATH: ANOTHER_SOURCE}, paths=[SOME_PATH]
            )
        ) \
        .then(_the_store_holds_nothing_for(store, SOME_PATH))


@pytest.mark.component
def test_a_whole_pass_forgets_a_file_the_source_no_longer_has(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # A whole pass is told about no path, and a file gone from the source is
    # one it would otherwise never look at again. It is what a pass makes over
    # a comparison the code host could not finish, and over a mark that was
    # lost - after either, a file deleted in between went on being answered
    # from as though it were still there.
    _indexed(store, records, {SOME_PATH: SOME_SOURCE, ANOTHER_PATH: ANOTHER_SOURCE})

    Scenario() \
        .when(lambda: _indexed(store, records, {ANOTHER_PATH: ANOTHER_SOURCE})) \
        .then(
            all_of(
                _the_store_holds_nothing_for(store, SOME_PATH),
                _the_store_holds_something_for(store, ANOTHER_PATH)
            )
        )


@pytest.mark.component
@pytest.mark.parametrize(("declared", "holding_nothing"), [
    pytest.param((A_MISSPELLED_DIRECTORY,), (A_MISSPELLED_DIRECTORY,), id="the-only-one"),
    pytest.param((SOME_DIRECTORY, A_MISSPELLED_DIRECTORY, ANOTHER_DIRECTORY),
                 (A_MISSPELLED_DIRECTORY,), id="one-among-others")
])
def test_a_directory_no_file_is_in_is_said(
    store: QdrantIndex, records: psycopg.Connection, caplog: pytest.LogCaptureFixture,
    declared: tuple[str, ...], holding_nothing: tuple[str, ...]
) -> None:
    # Nothing refuses a misspelled directory, and the index built without it is
    # recorded as current: every search answers as though the code were not there.
    # Among others that are right it still answers, and looks the more whole for it.
    some_files = {SOME_PATH: SOME_SOURCE, SOME_PATH_OUT_OF_SCOPE: ANOTHER_SOURCE}

    Scenario() \
        .when(lambda: _indexed(store, records, some_files, declared=declared)) \
        .then(
            one_record_was_logged(caplog, "repository_index.building", logging.WARNING,
                                  NO_FILE_IN_A_DIRECTORY,
                                  values={"repository": SOME_REPOSITORY,
                                          "source_paths": declared,
                                          "holding_nothing": holding_nothing,
                                          "to_sha": SOME_SHA})
        )


@pytest.mark.component
def test_a_directory_a_push_emptied_is_said_by_the_pass_over_what_changed(
    store: QdrantIndex, records: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    # Renamed, and the declaration not told. This pass forgets every passage there
    # was, and a deployment that is running may not make a whole one again.
    the_path_it_moved_to = f"{ANOTHER_DIRECTORY}/summary.py"

    Scenario() \
        .given(
            calling(lambda: _indexed(store, records, {SOME_PATH: SOME_SOURCE}))
        ) \
        .when(
            lambda: _indexed(store, records, {the_path_it_moved_to: SOME_SOURCE},
                             sha=A_LATER_SHA, paths=[SOME_PATH, the_path_it_moved_to])
        ) \
        .then(
            one_record_was_logged(caplog, "repository_index.building", logging.WARNING,
                                  NO_FILE_IN_A_DIRECTORY,
                                  values={"holding_nothing": (SOME_DIRECTORY,),
                                          "to_sha": A_LATER_SHA})
        )


@pytest.mark.component
@pytest.mark.parametrize("declared", [
    pytest.param((SOME_DIRECTORY,), id="a-file-in-each"),
    # The whole repository is the service, so there is no directory to be wrong.
    pytest.param((), id="none-declared")
])
def test_nothing_is_said_where_no_directory_holds_nothing(
    store: QdrantIndex, records: psycopg.Connection, caplog: pytest.LogCaptureFixture,
    declared: tuple[str, ...]
) -> None:
    Scenario() \
        .when(lambda: _indexed(store, records, {SOME_PATH: SOME_SOURCE}, declared=declared)) \
        .then(_no_directory_was_said_to_hold_nothing(caplog))


@pytest.mark.component
def test_a_pass_that_failed_says_nothing_of_a_directory_that_holds_nothing(
    store: QdrantIndex, records: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    # It is made again every interval until it succeeds, and would say it each time.
    an_embedder_that_fails = create_autospec(Embedder, instance=True)
    an_embedder_that_fails.passages.side_effect = RuntimeError("out of memory")

    Scenario() \
        .when(
            attempting(
                lambda: _indexed(store, records, {SOME_PATH: SOME_SOURCE},
                                 embed=an_embedder_that_fails,
                                 declared=(SOME_DIRECTORY, A_MISSPELLED_DIRECTORY))
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RuntimeError),
                _no_directory_was_said_to_hold_nothing(caplog)
            )
        )


@pytest.mark.component
def test_a_repository_that_could_not_be_read_does_not_move_the_mark(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # The level-triggered guarantee. Nothing counts attempts, so a pass that
    # failed must leave the difference between the two commits exactly where it
    # was - that difference is the only thing that remembers the work is owed.
    _indexed(store, records, {SOME_PATH: SOME_SOURCE})

    Scenario() \
        .when(
            attempting(
                lambda: _indexed(
                    store, records, {}, sha=A_LATER_SHA, unreadable=True
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable),
                _the_recorded_commit_is(records, SOME_SHA)
            )
        )


@pytest.mark.component
def test_a_failed_pass_and_a_revert_leave_the_code_that_runs_in_the_index(
    store: QdrantIndex, records: psycopg.Connection
) -> None:
    # A bad commit and its revert, with the embedder going away between two files of the
    # first: the one written holds the bad code, and the commits before and after are alike.
    as_it_runs = {SOME_PATH: SOME_SOURCE, ANOTHER_PATH: ANOTHER_SOURCE}
    a_bad_commit = {SOME_PATH: SOME_EDITED_SOURCE, ANOTHER_PATH: SOME_EDITED_SOURCE}
    the_revert = "0d8e826"

    def caught_up() -> list[str]:
        catch_up(
            a_repository(),
            recorded=lambda: get(records, SOME_REPOSITORY,
                                 some_build_settings().recipe(a_repository())),
            head_of=lambda _branch: the_revert,
            changed_between=lambda _base, _head: [],
            index=lambda sha, paths: _indexed(store, records, as_it_runs, sha=sha, paths=paths)
        )

        return [found.chunk.text for found in nearest(
            store, A_VECTOR_NEAR_ENOUGH_TO_ALL, limit=MORE_THAN_ANY_CASE_STORES, floor=None,
            source_paths=()
        )]

    Scenario() \
        .given(
            calling(lambda: _indexed(store, records, as_it_runs)),
            calling(attempting(lambda: _indexed(store, records, a_bad_commit, sha=A_LATER_SHA,
                                                embed=_an_embedder_answering_once())))
        ) \
        .when(caught_up) \
        .then(
            all_of(
                _a_passage_reads(SOME_SOURCE.strip()),
                _a_passage_reads(ANOTHER_SOURCE.strip()),
                _no_passage_reads(SOME_EDITED_SOURCE.strip()),
                _the_recorded_commit_is(records, the_revert)
            )
        )


def _indexed(store: QdrantIndex,
             records: psycopg.Connection,
             files: dict[str, str],
             sha: str = SOME_SHA,
             paths: list[str] | None = None,
             embed: Any = None,
             *,
             declared: tuple[str, ...] = (SOME_DIRECTORY,),
             unreadable: bool = False) -> None:
    """One pass, with the source handed over rather than fetched.

    The code host is the seam: fetching an archive belongs to its adapter and is
    tested there, and a pass that had to build a tarball to be exercised would
    be testing somebody else's unpacking to reach its own subject.
    """
    index_repository(
        sha,
        settings=some_build_settings(),
        repository=a_repository(source_paths=declared),
        work=records,
        store=store,
        embed=embed or _an_embedder(),
        fits=everything_fits(),
        code=_a_code_host_whose_source_is(files, unreadable=unreadable),
        paths=paths
    )


def _indexed_then_read(store: QdrantIndex,
                       records: psycopg.Connection,
                       files: dict[str, str],
                       path: str) -> list[str]:
    """A pass, then what the store says about one file - one subject to assert."""
    return [chunk.text for chunk in _indexed_then_held(store, records, files, path)]


def _indexed_then_held(store: QdrantIndex,
                       records: psycopg.Connection,
                       files: dict[str, str],
                       path: str) -> list[Chunk]:
    """A pass, then the passages the store holds for one file, where it holds
    them."""
    _indexed(store, records, files)

    return [found.chunk for found in nearest(store, A_VECTOR_NEAR_ENOUGH_TO_ALL,
                                             limit=MORE_THAN_ANY_CASE_STORES, floor=None,
                                             source_paths=())
            if found.chunk.path == path]


def _a_code_host_whose_source_is(files: dict[str, str], *, unreadable: bool) -> Any:
    """The code host's reads port, answering `SOME_REPOSITORY`'s whole source with
    `files` and no other repository's - or refusing to."""
    code = create_autospec(CodeHostReads, instance=True)

    if unreadable:
        code.source_at.side_effect = RepositoryUnreadable("no route to host")
    else:
        held = {SOME_REPOSITORY: files}
        code.source_at.side_effect = lambda dont_care_ref, /, *, repository: held[repository]

    return code


def _an_embedder() -> Any:
    """A model answering one vector per text, derived from the text itself."""
    embed = create_autospec(Embedder, instance=True)
    embed.passages.side_effect = lambda texts: [[float(len(text))] for text in texts]

    return embed


def _an_embedder_answering_once() -> Any:
    """A model that answers for one file, and is gone for the next."""
    answered = _an_embedder().passages.side_effect
    embed = create_autospec(Embedder, instance=True)
    still_there = [True]

    def embedded(texts: list[str]) -> list[list[float]]:
        if not still_there:
            raise ConnectionError("the embedder is gone")

        still_there.pop()
        vectors: list[list[float]] = answered(texts)

        return vectors

    embed.passages.side_effect = embedded

    return embed


def _the_passage_is_held_at(text: str, span: tuple[int, int]) -> Assertion[list[Chunk]]:
    def the_passage_is_held_at(held: list[Chunk]) -> bool:
        if not any(chunk.text == text and (chunk.first_line, chunk.last_line) == span
                   for chunk in held):
            raise AssertionError(
                f"Expected [{text!r}] held at lines {list(span)}, and what is held is "
                f"{[(chunk.first_line, chunk.last_line, chunk.text) for chunk in held]}."
            )

        return True

    return the_passage_is_held_at


def _the_passage_is_not_held_at(text: str, span: tuple[int, int]) -> Assertion[list[Chunk]]:
    def the_passage_is_not_held_at(held: list[Chunk]) -> bool:
        if any(chunk.text == text and (chunk.first_line, chunk.last_line) == span
               for chunk in held):
            raise AssertionError(
                f"Expected [{text!r}] no longer held at lines {list(span)} - it moved - "
                f"and it is still held there."
            )

        return True

    return the_passage_is_not_held_at


def _the_store_holds_something_for(store: QdrantIndex,
                                   path: str) -> Assertion[object]:
    def the_store_holds_something_for(_: object) -> bool:
        if not ids_held_for(store, path):
            raise AssertionError(
                f"Expected the store to hold passages for [{path}], "
                f"and it held none."
            )

        return True

    return the_store_holds_something_for


def _the_store_holds_nothing_for(store: QdrantIndex,
                                 path: str) -> Assertion[object]:
    def the_store_holds_nothing_for(_: object) -> bool:
        held = ids_held_for(store, path)

        if held:
            raise AssertionError(
                f"Expected the store to hold nothing for [{path}], "
                f"and it held [{len(held)}] passages."
            )

        return True

    return the_store_holds_nothing_for


def _the_recorded_commit_is(records: psycopg.Connection,
                            expected: str) -> Assertion[object]:
    """The commit on record for the recipe the pass was built with - the only
    mark a later pass with the same settings reads."""
    def the_recorded_commit_is(_: object) -> bool:
        found = get(records, SOME_REPOSITORY, some_build_settings().recipe(a_repository()))
        indexed = found.indexed_sha if found else None

        if indexed != expected:
            raise AssertionError(
                f"Expected the passages to be recorded as describing "
                f"[{expected}], and the mark reads [{indexed}]."
            )

        return True

    return the_recorded_commit_is


def _no_directory_was_said_to_hold_nothing(caplog: pytest.LogCaptureFixture
                                           ) -> Assertion[object]:
    def no_directory_was_said_to_hold_nothing(_: object) -> bool:
        said = [record.__dict__.get("holding_nothing") for record in caplog.records
                if record.getMessage() == NO_FILE_IN_A_DIRECTORY]

        if said:
            raise AssertionError(
                f"Expected no directory said to hold nothing, and those said were {said}."
            )

        return True

    return no_directory_was_said_to_hold_nothing


def _the_embedder_was_never_called(embed: Any) -> Assertion[object]:
    def the_embedder_was_never_called(_: object) -> bool:
        if embed.passages.call_count:
            raise AssertionError(
                f"Expected nothing to be embedded for source that had not "
                f"changed, and the embedder was called "
                f"[{embed.passages.call_count}] times."
            )

        return True

    return the_embedder_was_never_called


def _a_passage_reads(text: str) -> Assertion[list[str]]:
    def a_passage_reads(held: list[str]) -> bool:
        if not any(passage.strip() == text.strip() for passage in held):
            raise AssertionError(
                f"Expected a passage reading [{text!r}], and what is held is "
                f"{[passage.strip() for passage in held]}."
            )

        return True

    return a_passage_reads


def _no_passage_reads(text: str) -> Assertion[list[str]]:
    def no_passage_reads(held: list[str]) -> bool:
        if any(passage.strip() == text.strip() for passage in held):
            raise AssertionError(
                f"Expected no passage reading [{text!r}] - it was edited away - "
                f"and it is still held."
            )

        return True

    return no_passage_reads
