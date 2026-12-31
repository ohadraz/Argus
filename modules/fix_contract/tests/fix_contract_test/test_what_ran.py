"""The revision that was running when the alert fired, and whose commit it is."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from fix_contract import RevisionThatRan


@pytest.mark.unit
@pytest.mark.parametrize(("deployed_from", "is_one"), [
    ("some-owner/io-shop", True),
    ("Some-Owner/IO-Shop", True),
    ("some-owner/shop-deploy", False),
    (None, False)
], ids=["from-there", "in-another-case", "from-another", "from-nowhere-known"])
def test_a_revision_is_a_commit_of_the_repository_it_was_deployed_from_and_of_no_other(
        deployed_from: str | None, *, is_one: bool) -> None:
    # Read in a repository that has no such commit, every file "as it ran" would fail
    # one by one, and a fix would go out with nobody told what it was written against.
    Scenario() \
        .given(
            some_revision := RevisionThatRan(revision="4c810f2", repository=deployed_from)
        ) \
        .when(
            lambda: some_revision.is_a_commit_of("some-owner/io-shop")
        ) \
        .then(
            the_answer_was(expected=is_one)
        )
