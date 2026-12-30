"""The line said of a response that was other incidents' as well."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from postmortem_contract import the_shared_page_said


@pytest.mark.unit
@pytest.mark.parametrize(("others", "said"), [
    (0, None),
    (1, "Shared page: the on-call incident this one was paged under was also about 1 other "
        "incident, so the engineer minutes are its whole response rather than this "
        "incident's share"),
    (2, "Shared page: the on-call incident this one was paged under was also about 2 other "
        "incidents, so the engineer minutes are its whole response rather than this "
        "incident's share")
], ids=["none", "one", "several"])
def test_a_page_is_said_shared_with_as_many_others_as_it_was(others: int,
                                                             said: str | None) -> None:
    # The recorded judges read this line, so its words are theirs too.
    Scenario() \
        .when(lambda: the_shared_page_said(others)) \
        .then(the_answer_was(said))
