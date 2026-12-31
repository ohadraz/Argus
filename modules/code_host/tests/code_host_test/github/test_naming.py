"""A repository named by owner and name, out of the address it is cloned from - and
whether a host served by one adapter is where it is.

GitHub's name for a repository is the last two parts of its address, off any
address it clones from. An address is a repository's only where those two are all
that follows the host: anything longer under the same host is something else, as a
chart kept on its pages is.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from code_host.github.naming import owner_and_name, repository_at

# The hosts one adapter answers for: GitHub's own two, and a company's.
A_COMPANY_S_HOST = "github.some-company.example"
SERVED = frozenset({"github.com", "ssh.github.com", A_COMPANY_S_HOST})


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


@pytest.mark.unit
@pytest.mark.parametrize("cloned_from", [
    pytest.param("https://github.com/kuki/k8s-configs", id="https"),
    pytest.param("https://github.com/kuki/k8s-configs.git/", id="a url ending in .git and a slash"),
    pytest.param("https://GitHub.com/kuki/k8s-configs", id="a host in capitals"),
    pytest.param("https://some-user@github.com/kuki/k8s-configs", id="https with a user"),
    pytest.param("github.com/kuki/k8s-configs", id="no scheme"),
    pytest.param("git@github.com:kuki/k8s-configs.git", id="ssh"),
    pytest.param("ssh://git@github.com/kuki/k8s-configs.git", id="ssh as a url"),
    pytest.param("ssh://git@ssh.github.com:443/kuki/k8s-configs.git", id="ssh on port 443"),
    pytest.param(f"https://{A_COMPANY_S_HOST}/kuki/k8s-configs.git", id="a company's over https"),
    pytest.param(f"https://{A_COMPANY_S_HOST}:8443/kuki/k8s-configs.git",
                 id="a company's on a port"),
    pytest.param(f"git@{A_COMPANY_S_HOST}:kuki/k8s-configs.git", id="a company's over ssh")
])
def test_a_repository_on_a_host_served_is_named_whichever_way_it_is_cloned(
    cloned_from: str
) -> None:
    Scenario() \
        .when(
            lambda: repository_at(cloned_from, SERVED)
        ) \
        .then(
            the_answer_was("kuki/k8s-configs")
        )


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    pytest.param("https://gitlab.example.com/kuki/k8s-configs.git", id="another host"),
    pytest.param("git@gitlab.example.com:kuki/k8s-configs.git", id="another host over ssh"),
    pytest.param("https://gitlab.example.com/github.com/kuki/k8s-configs",
                 id="another host's, under a served one's name"),
    pytest.param("https://github.com.example.com/kuki/k8s-configs",
                 id="a host that starts as a served one does"),
    pytest.param("https://charts.example.com", id="a chart's"),
    pytest.param("oci://registry.example.com/kuki/charts", id="a chart's in a registry"),
    pytest.param(f"https://{A_COMPANY_S_HOST}/pages/kuki/charts",
                 id="a chart's on a served host's pages"),
    pytest.param(f"https://{A_COMPANY_S_HOST}/pages/kuki",
                 id="an organisation's own pages on a served host"),
    pytest.param("https://github.com/kuki/k8s-configs/releases/download/v1",
                 id="a chart's among a repository's releases"),
    pytest.param("https://github.com/k8s-configs", id="no owner"),
    pytest.param("https://github.com", id="a host alone"),
    pytest.param("https://[github.com/kuki/k8s-configs", id="no address at all"),
    pytest.param("", id="empty")
])
def test_an_address_that_is_no_repository_of_a_host_served_has_no_name(address: str) -> None:
    # Every one is something a deployment platform may give for where a deployment came
    # from, or be handed by mistake. None may stop the history it stands in.
    Scenario() \
        .when(
            lambda: repository_at(address, SERVED)
        ) \
        .then(
            the_answer_was(None)
        )
