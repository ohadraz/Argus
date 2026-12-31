"""Which tool of the read tier answers each of Code-Fix's reads, where the type
checker cannot say.

That every read is bound to the read tier and both writes to the write tier, and
that none is left out, is the type checker's: each port has a type of its own,
and only its own tool has that shape. Two pairs of the read tier's tools are the
exception. The two searches have one shape, and so have the index's notice and
the branch's head, so either of a pair satisfies either port - and those four
are what is asserted here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import call, create_autospec

import pytest
from agent_runtime import Conversations
from apps.worker.tiers import fixes_over
from argus_testkit import Assertion, Scenario, as_handed
from codefix_agent import CodeFix, ExplanationJudgeFor, FixSettings
from core.replay import Recorder
from read_mcp_client import ReadTier
from target_repository import CodeSearch, RepositoryOf
from write_mcp_client import WriteTier

SOME_QUERY = "monthly_spend"
SOME_DESCRIPTION = "divides by the purchases this month"
SOME_REF = "9f2c1ab4d5e60718293a4b5c6d7e8f9012345678"
SOME_BRANCH = "main"
SOME_SERVICE = "payments"


@pytest.mark.unit
@pytest.mark.parametrize(("asked_through", "the_tool_asked"), [
    # Swapped, a deployment searching by name alone asks for the index on every
    # search and is refused every time.
    pytest.param(lambda code_fix: code_fix.readers.search(SOME_QUERY, SOME_REF,
                                                          service=SOME_SERVICE),
                 call.search_repository(SOME_QUERY, SOME_REF, service=SOME_SERVICE),
                 id="searching-by-name"),
    pytest.param(lambda code_fix: code_fix.readers.search_by_meaning(SOME_DESCRIPTION, SOME_REF,
                                                                     service=SOME_SERVICE),
                 call.search_repository_by_meaning(SOME_DESCRIPTION, SOME_REF,
                                                   service=SOME_SERVICE),
                 id="searching-by-meaning"),
    # Swapped, every file is read at a sentence about the index, and the model is
    # told a commit's hash as what has to be said of the index.
    pytest.param(lambda code_fix: code_fix.readers.index_notice(SOME_REF, service=SOME_SERVICE),
                 call.get_repository_index_freshness(SOME_REF, service=SOME_SERVICE),
                 id="what-is-said-of-the-index"),
    pytest.param(lambda code_fix: code_fix.branch_head(SOME_BRANCH, service=SOME_SERVICE),
                 call.get_branch_head(SOME_BRANCH, service=SOME_SERVICE),
                 id="where-the-branch-is")
])
def test_each_read_whose_shape_another_shares_is_bound_to_its_own_tool(
    asked_through: Callable[[CodeFix], object], the_tool_asked: Any
) -> None:
    Scenario() \
        .given(
            read := create_autospec(ReadTier, instance=True)
        ) \
        .when(
            lambda: asked_through(_code_fix_over(read))
        ) \
        .then(
            _the_read_tier_was_asked_only(read, the_tool_asked)
        )


def _code_fix_over(read: ReadTier) -> CodeFix:
    """Code-Fix as the worker's root builds it over `read`, everything else it is
    built from being whatever satisfies it."""
    return fixes_over(read,
                      create_autospec(WriteTier, instance=True),
                      as_handed(FixSettings)(),
                      create_autospec(Conversations, instance=True),
                      create_autospec(Recorder, instance=True),
                      repository_of=create_autospec(RepositoryOf, instance=True),
                      code_search=CodeSearch.BOTH,
                      model="a-model",
                      judge=create_autospec(ExplanationJudgeFor, instance=True))


def _the_read_tier_was_asked_only(read: Any, tool: Any) -> Assertion[object]:
    """`tool` asked of the read tier, with what the port was asked with, and no
    other call made."""
    def assertion(dont_care_answer: object) -> bool:
        if read.method_calls != [tool]:
            raise AssertionError(
                f"Expected the read tier to be asked [{tool}] alone, got {read.method_calls}."
            )

        return True

    return assertion
