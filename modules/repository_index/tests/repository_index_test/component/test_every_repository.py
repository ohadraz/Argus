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

from typing import Any
from unittest.mock import create_autospec

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, attempting, calling
from code_host import CodeHostReads, RepositoryUnreadable
from core.embedding import Embedder
from postgres import connect_from_env
from qdrant_client import QdrantClient
from repository_index import catch_up_every, nearest
from repository_index.records import get
from target_repository import TargetRepository
from vector_store_qdrant import QdrantSearch
from vector_store_qdrant.indexing import QdrantIndex

from repository_index_test.framework.builders import (
    a_repository,
    everything_fits,
    some_build_settings,
)

SOME_SHA = "9abaec7"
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


def _a_pass_over(repositories: tuple[TargetRepository, ...], client: QdrantClient) -> None:
    """One pass, its stores opened as the catch-up loop's root opens them."""
    settings = some_build_settings()

    catch_up_every(
        repositories,
        settings=settings,
        stores=settings.opened_for_each(repositories,
                                        lambda collection: QdrantIndex(client, collection)),
        connections=connect_from_env,
        code=_a_code_host(),
        embed=_an_embedder(),
        fits=everything_fits(),
        out_of_reach=()
    )


def _a_code_host() -> Any:
    """The code host's reads port, over one repository's source at `SOME_SHA`, and
    out of reach of whoever asks about `A_BRANCH_NOBODY_CAN_READ`."""
    def the_head_of(branch: str, /, **dont_care: object) -> str:
        if branch == A_BRANCH_NOBODY_CAN_READ:
            raise RepositoryUnreadable("dont-care")

        return SOME_SHA

    code = create_autospec(CodeHostReads, instance=True)
    code.head_of.side_effect = the_head_of
    code.source_at.return_value = THE_SOURCE

    return code


def _an_embedder() -> Any:
    """A model answering one vector per text, derived from the text itself."""
    embed = create_autospec(Embedder, instance=True)
    embed.side_effect = lambda texts: [[float(len(text))] for text in texts]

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
