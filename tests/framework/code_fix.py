"""Code-Fix over a real write tier, with its reads stubbed.

For the cross-module suites about what happens to a fix once the model has
answered with it: the writes are the write tier's and the model is the double's,
so the answer travels over everything that carries it, and the read side is no
part of what they ask.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from typing import Any
from unittest.mock import create_autospec

from agent_runtime import ToolDefinition, conversations_through
from codefix_agent import CodeFix, FixSettings, RepositoryReaders
from core.replay import Recorder
from fix_contract import CodeOutsideThePatch, SourceSearched
from llm_anthropic import AnthropicSettings
from target_repository import RepositorySettings
from write_mcp_client import WriteTier

from tests.framework.code_host import the_head_of
from tests.framework.models import the_configured_models
from tests.framework.repository import the_shops_repository


def a_code_fix_through(write: WriteTier) -> CodeFix:
    """A Code-Fix whose writes are `write`'s, asking the configured model, with
    nothing to read but where a branch points, receipts nobody reads and a judge
    that flags nothing."""
    return CodeFix(
        settings=FixSettings(),
        repository_of=RepositorySettings().of,
        code_search=RepositorySettings().code_search,
        model=AnthropicSettings().codefix_model,
        read_tier_tools=_nothing_served,
        readers=RepositoryReaders(
            search=_nothing_found,
            search_by_meaning=_nothing_found,
            index_notice=_nothing_to_say,
            list_files=_one_file_of_the_shop,
            contains=_contained,
            read_file=_an_empty_file,
            code_outside=_nothing_outside
        ),
        branch_head=the_head_of,
        write_branch=write.commit_to_new_branch,
        open_pull_request=write.open_pull_request,
        conversations=conversations_through(the_configured_models()),
        recorder=create_autospec(Recorder, instance=True),
        judge=_a_judge_flagging_nothing
    )


# The read side, which nothing reaches but the head while the model's first
# answer is a submission - and the listing, which the opening is written from.
# That one holds a file, because a shop with none in the directories declared for
# it is one no model is asked about. The rest are empty rather than raising,
# because a read that raised would be answered to the model as a failed tool call -
# and the test would fail on the queue running dry, a step later and for a reason
# that reads like the double's.
def _nothing_served(_holds: Mapping[str, Collection[str]], /) -> list[ToolDefinition]:
    return []


def _nothing_found(_asked: str, _ref: str, /, *, service: str) -> SourceSearched:
    return SourceSearched(found=[])


def _nothing_to_say(_ref: str, /, *, service: str) -> str:
    return ""


def _one_file_of_the_shop(_ref: str, /, *, service: str) -> list[str]:
    return [f"{the_shops_repository().source_paths[0]}/dont_care.py"]


def _contained(_branch: str, _revision: str, /, *, service: str) -> bool:
    return True


def _an_empty_file(_path: str, _ref: str, /, *, service: str) -> str:
    return ""


def _nothing_outside(_files: dict[str, str],
                     _ref: str,
                     /,
                     *,
                     service: str) -> CodeOutsideThePatch:
    return CodeOutsideThePatch(uses=[], defined={}, gone={}, unread=[])


def _a_judge_flagging_nothing(incident_id: str, recorder: Recorder) -> Callable[..., list[Any]]:
    """The explanation's judge, which asks no model here: the answers queued are
    Code-Fix's own."""
    return lambda dont_care_explanation, *, record, within: []
