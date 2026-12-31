"""One pass over every repository a deployment declares, against a real store and a
real database (spec §11.5).

Two processes meet at a collection's name and nowhere else: one works it out to fill
the collection, the other to search it. A pair that disagreed would raise nothing -
the search would find no passage, and the mark would say the index was never built -
so the name is held here from both sides at once: the pass fills through
`IndexSettings.opened_for_each`, and what it left is read as the read tier reads it,
through a search opened the same way and the mark under the same recipe.

The code host and the embedder stay doubles: one would reach the provider, the other
load a model.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import create_autospec

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, attempting, calling
from code_host import CodeHostReads, RepositoryUnreadable
from core.embedding import Embedder
from postgres import ProcessRole, connect_from_env
from psycopg import sql
from qdrant_client import QdrantClient
from repository_index import catch_up_every, nearest
from repository_index.records import get, record_pushed
from target_repository import TargetRepository
from vector_store_qdrant import QdrantSearch
from vector_store_qdrant.indexing import QdrantIndex

from repository_index_test.framework.builders import (
    a_repository,
    everything_fits,
    some_build_settings,
)

SOME_SHA = "9abaec7"
A_LATER_SHA = "cbe7bc3"
SOME_BRANCH = "main"
A_BRANCH_NOBODY_CAN_READ = "a-branch-nobody-can-read"

# Two services in one repository, each in directories of its own.
SHOP = a_repository(source_paths=("src/shop",), deployed_branch=SOME_BRANCH)
PAYMENTS = a_repository(source_paths=("src/payments",), deployed_branch=SOME_BRANCH)
SHOPS_FILE = "src/shop/summary.py"
PAYMENTS_FILE = "src/payments/accounts.py"
THE_SOURCE = {
    SHOPS_FILE: "def summary() -> None:\n    return None\n",
    PAYMENTS_FILE: "def accounts() -> None:\n    return None\n"
}

A_REPOSITORY_THAT_CANNOT_BE_READ = a_repository(name="owner/a-service-out-of-reach",
                                                deployed_branch=A_BRANCH_NOBODY_CAN_READ)

# More than either service holds, so a passage that should not be there is seen.
MORE_THAN_EITHER_HOLDS = 10


@pytest.mark.component
def test_two_services_in_one_repository_are_each_found_in_an_index_of_their_own(
    client: QdrantClient, records: psycopg.Connection
) -> None:
    # Both under the one commit their repository is at, and neither holding a file
    # of the other's.
    Scenario() \
        .when(lambda: _a_pass_over((SHOP, PAYMENTS), client)) \
        .then(
            all_of(
                _a_search_of(SHOP, client, finds={SHOPS_FILE}),
                _a_search_of(PAYMENTS, client, finds={PAYMENTS_FILE}),
                _the_mark_of(SHOP, records, is_at=SOME_SHA),
                _the_mark_of(PAYMENTS, records, is_at=SOME_SHA)
            )
        )


@pytest.mark.component
def test_a_service_declared_later_is_built_whole_beside_one_already_built(
    client: QdrantClient, records: psycopg.Connection
) -> None:
    # The repository's row already stands at the deployed commit. A mark kept by
    # the repository alone would read as current, and the second service would
    # never be indexed.
    Scenario() \
        .given(calling(lambda: _a_pass_over((SHOP,), client))) \
        .when(lambda: _a_pass_over((SHOP, PAYMENTS), client)) \
        .then(
            all_of(
                _a_search_of(PAYMENTS, client, finds={PAYMENTS_FILE}),
                _the_mark_of(PAYMENTS, records, is_at=SOME_SHA)
            )
        )


@pytest.mark.component
def test_one_that_cannot_be_read_does_not_stop_the_ones_after_it(
    client: QdrantClient, records: psycopg.Connection
) -> None:
    Scenario() \
        .when(
            attempting(
                lambda: _a_pass_over((A_REPOSITORY_THAT_CANNOT_BE_READ, SHOP), client)
            )
        ) \
        .then(
            all_of(
                _one_failure_alone_was_raised(RepositoryUnreadable),
                _a_search_of(SHOP, client, finds={SHOPS_FILE}),
                _the_mark_of(SHOP, records, is_at=SOME_SHA),
                _the_mark_of(A_REPOSITORY_THAT_CANNOT_BE_READ, records, is_at=None)
            )
        )


@pytest.mark.component
def test_one_that_had_nothing_to_do_is_not_among_those_that_failed(
    client: QdrantClient, records: psycopg.Connection
) -> None:
    # Whoever asked for the pass counts the failures to know whether any repository
    # came through, and one already at the deployed commit did.
    Scenario() \
        .given(calling(lambda: _a_pass_over((SHOP,), client))) \
        .when(
            attempting(
                lambda: _a_pass_over((A_REPOSITORY_THAT_CANNOT_BE_READ, SHOP), client)
            )
        ) \
        .then(
            all_of(
                _one_failure_alone_was_raised(RepositoryUnreadable),
                _the_mark_of(SHOP, records, is_at=SOME_SHA)
            )
        )


@pytest.mark.component
def test_a_push_nobody_reported_is_caught_up_with_after_one_that_was(
    client: QdrantClient, records: psycopg.Connection
) -> None:
    # A delivery can be lost, and it costs one pass's delay: once the reported
    # commit is reached, the branch itself is asked about again.
    record_pushed(records, SHOP.name, SOME_SHA)

    Scenario() \
        .given(calling(lambda: _a_pass_over((SHOP,), client,
                                            code=_a_code_host(head=SOME_SHA)))) \
        .when(lambda: _a_pass_over((SHOP,), client, code=_a_code_host(head=A_LATER_SHA))) \
        .then(_the_mark_of(SHOP, records, is_at=A_LATER_SHA))


@pytest.mark.component
def test_a_push_to_a_repository_holding_two_services_is_caught_up_with_for_both(
    client: QdrantClient, records: psycopg.Connection
) -> None:
    # The push is on the repository's one row, and the first service's pass
    # reaches it. The second is brought to it all the same.
    record_pushed(records, SHOP.name, SOME_SHA)

    Scenario() \
        .when(lambda: _a_pass_over((SHOP, PAYMENTS), client,
                                   code=_a_code_host(head=SOME_SHA))) \
        .then(
            all_of(
                _the_mark_of(SHOP, records, is_at=SOME_SHA),
                _the_mark_of(PAYMENTS, records, is_at=SOME_SHA),
                _the_push_waiting_for(SHOP, records, is_of=None)
            )
        )


@pytest.mark.component
def test_a_push_reported_during_a_pass_is_still_there_after_it(
    client: QdrantClient, records: psycopg.Connection
) -> None:
    record_pushed(records, SHOP.name, SOME_SHA)

    def another_push_is_reported() -> None:
        with connect_from_env() as webhooks:
            record_pushed(webhooks, SHOP.name, A_LATER_SHA)

    Scenario() \
        .when(
            lambda: _a_pass_over((SHOP,), client,
                                 code=_a_code_host(meanwhile=another_push_is_reported))
        ) \
        .then(
            all_of(
                _the_mark_of(SHOP, records, is_at=SOME_SHA),
                _the_push_waiting_for(SHOP, records, is_of=A_LATER_SHA)
            )
        )


@pytest.mark.component
def test_a_push_is_kept_where_the_pass_that_was_to_reach_it_failed(
    client: QdrantClient, records: psycopg.Connection
) -> None:
    record_pushed(records, SHOP.name, SOME_SHA)

    def the_code_host_goes_away() -> None:
        raise RepositoryUnreadable("dont-care")

    Scenario() \
        .when(
            attempting(
                lambda: _a_pass_over((SHOP,), client,
                                     code=_a_code_host(meanwhile=the_code_host_goes_away))
            )
        ) \
        .then(
            all_of(
                _one_failure_alone_was_raised(RepositoryUnreadable),
                _the_push_waiting_for(SHOP, records, is_of=SOME_SHA)
            )
        )


def _a_pass_over(repositories: tuple[TargetRepository, ...],
                 client: QdrantClient,
                 code: Any = None) -> None:
    """One pass, its stores opened as the catch-up loop's root opens them, and
    allowed on the database what the loop's own role is."""
    settings = some_build_settings()

    catch_up_every(
        repositories,
        settings=settings,
        stores=settings.opened_for_each(repositories,
                                        lambda collection: QdrantIndex(client, collection)),
        connections=_as_the_indexer,
        code=code if code is not None else _a_code_host(),
        embed=_an_embedder(),
        fits=everything_fits(),
        out_of_reach=()
    )


def _as_the_indexer() -> psycopg.Connection:
    """The suite's own connection, under the role the catch-up loop logs in as, so a
    pass that needs a grant the role was never given fails here."""
    conn = connect_from_env()
    conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(ProcessRole.INDEXER.value)))
    conn.commit()

    return conn


def _a_code_host(head: str = SOME_SHA,
                 meanwhile: Callable[[], None] = lambda: None) -> Any:
    """The code host's reads port, over one repository whose branches are at `head`,
    and out of reach of whoever asks about `A_BRANCH_NOBODY_CAN_READ`.

    `meanwhile` is what happens while a pass works: it is called as the source is
    read, after the pass has settled which commit it is for.
    """
    def the_head_of(branch: str, /, **dont_care: object) -> str:
        if branch == A_BRANCH_NOBODY_CAN_READ:
            raise RepositoryUnreadable("dont-care")

        return head

    def the_source_at(*dont_care: object, **dont_care_either: object) -> dict[str, str]:
        meanwhile()

        return THE_SOURCE

    code = create_autospec(CodeHostReads, instance=True)
    code.head_of.side_effect = the_head_of
    code.source_at.side_effect = the_source_at
    # It cannot say, so each pass considers the whole repository.
    code.paths_changed_between.return_value = None

    return code


def _an_embedder() -> Any:
    """A model answering one vector per text, derived from the text itself."""
    embed = create_autospec(Embedder, instance=True)
    embed.passages.side_effect = lambda texts: [[float(len(text))] for text in texts]

    return embed


def _one_failure_alone_was_raised(
    expected_type: type[Exception]
) -> Assertion[BaseException | None]:
    def assertion(raised: BaseException | None) -> bool:
        if not isinstance(raised, ExceptionGroup):
            raise AssertionError(
                f"Expected a group holding one [{expected_type.__name__}], got [{raised!r}]."
            )

        kinds = [type(failure) for failure in raised.exceptions]

        if kinds != [expected_type]:
            raise AssertionError(
                f"Expected one failure alone, a [{expected_type.__name__}], got "
                f"{list(raised.exceptions)}"
            )

        return True

    return assertion


def _a_search_of(repository: TargetRepository,
                 client: QdrantClient,
                 finds: set[str]) -> Assertion[object]:
    """What the read tier's search finds, opened as its root opens it.

    Scoped to nothing, though the read tier scopes it to the service: what is asked
    is what the collection holds, and a scope would hide a file that should not be
    in it.
    """
    def assertion(_: object) -> bool:
        searches = some_build_settings().opened_for_each(
            (repository,), lambda collection: QdrantSearch(client, collection)
        )
        found = {passage.chunk.path
                 for passage in nearest(searches[repository], [1.0], MORE_THAN_EITHER_HOLDS,
                                        floor=None, source_paths=())}

        if found != finds:
            raise AssertionError(
                f"Expected a search of [{repository.source_paths}] to find passages of "
                f"{sorted(finds)}, and it found those of {sorted(found)}."
            )

        return True

    return assertion


def _the_mark_of(repository: TargetRepository,
                 records: psycopg.Connection,
                 is_at: str | None) -> Assertion[object]:
    def assertion(_: object) -> bool:
        recorded = get(records, repository.name, some_build_settings().recipe(repository))
        indexed = recorded.indexed_sha if recorded is not None else None

        if indexed != is_at:
            raise AssertionError(
                f"Expected [{repository.name}], of [{repository.source_paths}], recorded as "
                f"indexed at [{is_at}], and the mark reads [{indexed}]."
            )

        return True

    return assertion


def _the_push_waiting_for(repository: TargetRepository,
                          records: psycopg.Connection,
                          is_of: str | None) -> Assertion[object]:
    def assertion(_: object) -> bool:
        recorded = get(records, repository.name, some_build_settings().recipe(repository))
        waiting = recorded.pending_sha if recorded is not None else None

        if waiting != is_of:
            raise AssertionError(
                f"Expected a push of [{is_of}] to be waiting for [{repository.name}], and "
                f"the one waiting is of [{waiting}]."
            )

        return True

    return assertion
