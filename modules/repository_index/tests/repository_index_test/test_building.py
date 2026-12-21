"""Which collection a build of the index keeps its passages in.

A vector means something only beside vectors the same model made, so the
collection is the embedding model's own.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario

from repository_index_test.framework.builders import some_build_settings

ANOTHER_EMBEDDING_MODEL = "another-embedding-model"


@pytest.mark.unit
def test_another_embedding_model_keeps_its_passages_in_another_collection() -> None:
    # A vector means something only beside vectors the same model made, so a
    # pass built by another model never writes into this one's collection.
    Scenario() \
        .when(lambda: some_build_settings(embedding_model=ANOTHER_EMBEDDING_MODEL).collection) \
        .then(_not(some_build_settings().collection))


def _not(other: str) -> Assertion[str]:
    def assertion(collection: str) -> bool:
        if collection == other:
            raise AssertionError(f"Expected a collection other than [{other}], got the same.")

        return True

    return assertion
