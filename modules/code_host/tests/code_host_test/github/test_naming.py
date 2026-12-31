"""A repository named by owner and name, out of the address it is cloned from.

GitHub's name for a repository is the last two parts of its address, off either
address it clones from.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from code_host.github.naming import owner_and_name


@pytest.mark.unit
@pytest.mark.parametrize("cloned_from", [
    "https://github.com/kuki/k8s-configs",
    "https://github.com/kuki/k8s-configs.git/",
    "git@github.com:kuki/k8s-configs.git"
], ids=["https", "a url ending in .git and a slash", "ssh"])
def test_a_repository_is_named_by_its_owner_and_its_name(
    cloned_from: str
) -> None:
    Scenario() \
        .when(
            lambda: owner_and_name(cloned_from)
        ) \
        .then(
            the_answer_was("kuki/k8s-configs")
        )
