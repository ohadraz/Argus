"""Code-Fix over the client production builds for it, given a submission that is
not of the shape its tool asks for.

Joined because neither half says it alone: the client's suite knows no agent, and
the loop's hands it turns nothing checked. What is pinned is that a patch wrapped
in a text reaches the branch, and that one nobody can read goes back to the model
saying which part of it that was, whoever the provider is.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import (
    LLMClient,
    ModelPolicy,
    Reasoning,
    ToolCall,
    ToolDefinition,
    ToolResults,
    Transcript,
    Turn,
    conversations_through,
)
from argus_testkit import Assertion, Scenario, all_of, as_handed
from codefix_agent import CodeFix, FixSettings, RepositoryReaders
from codefix_agent.judging import ExplanationJudge, ExplanationJudgeFor
from codefix_agent.prompting import (
    ANSWER_FIELD,
    ANSWER_TOOL_NAME,
    CONTENT_FIELD,
    EXPLANATION_FIELD,
    FILES_FIELD,
    PATH_FIELD,
    SUBMIT_TOOL_NAME,
    SUMMARY_FIELD,
)
from codefix_agent.proposing import BranchWriter, PullRequestOpener
from codefix_agent.retrieval import (
    BranchHead,
    BranchMembership,
    CodeOutsideReader,
    FileLister,
    FileReader,
    IndexNotice,
    MeaningSearcher,
    ReadTierTools,
    SourceSearcher,
)
from conversation_contract import Leads
from core.replay import Recorder
from core.still_wanted import StillWanted
from fix_contract import (
    ClaimFix,
    CodeOutsideThePatch,
    FixAnswer,
    FixClaimed,
    OpenedPullRequest,
    SourceSearched,
)
from target_repository import CodeSearch, RepositoryOf

from codefix_agent_test.framework.incident import (
    DONT_CARE_HYPOTHESIS,
    DONT_CARE_INCIDENT,
    SOME_SERVICE,
)
from codefix_agent_test.framework.repository import (
    SOME_HEAD_OF_THE_BRANCH,
    SOME_PATH,
    some_repository,
)

SOME_TEST_PATH = "tests/io_shop/test_spend_summary.py"
SOME_PATCH = {
    SOME_PATH: "def average_spend_per_item_this_month(account):\n    return 0\n",
    SOME_TEST_PATH: "def test_an_empty_month_averages_nothing():\n    assert True\n"
}
SOME_FILES = [{PATH_FIELD: path, CONTENT_FIELD: content} for path, content in SOME_PATCH.items()]
A_FILE_WITH_NO_CONTENT = {PATH_FIELD: SOME_PATH}
SOME_BRANCH = "some-branch"
DONT_CARE_TOKENS = 1


@pytest.mark.component
def test_files_sent_as_text_are_the_patch_they_hold() -> None:
    # A real answer, on the largest fix recorded: `files` as a string holding the
    # list's JSON. The wrapping is wrong and the patch is not.
    a_provider = _AProvider(_a_submission_of(json.dumps(SOME_FILES)), _an_answer_of_no())
    write_branch = create_autospec(BranchWriter, instance=True, return_value=SOME_BRANCH)

    Scenario() \
        .when(
            lambda: _a_code_fix(a_provider, write_branch).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with())
        ) \
        .then(all_of(
            _the_branch_was_written_with(write_branch, SOME_PATCH),
            _it_was_asked(a_provider, times=2)
        ))


@pytest.mark.component
def test_a_file_with_no_content_is_asked_for_again_and_the_model_is_told_which() -> None:
    # The other two are not proposed without it: a patch short of a file is not
    # the patch the model meant. It is told which file that was, with its whole
    # answer beside it, and what it submits next is what is written.
    the_place = f"{SUBMIT_TOOL_NAME}: {FILES_FIELD}[{len(SOME_FILES)}].{CONTENT_FIELD} is missing"
    a_provider = _AProvider(_a_submission_of([*SOME_FILES, A_FILE_WITH_NO_CONTENT]),
                            _a_submission_of(SOME_FILES), _an_answer_of_no())
    write_branch = create_autospec(BranchWriter, instance=True, return_value=SOME_BRANCH)

    Scenario() \
        .when(
            lambda: _a_code_fix(a_provider, write_branch).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with())
        ) \
        .then(all_of(
            _the_branch_was_written_with(write_branch, SOME_PATCH),
            _it_was_asked(a_provider, times=3),
            _the_second_request_ended_by_saying(a_provider, the_place)
        ))


class _AProvider:
    """A `ModelProvider` whose model gives these turns in order, and keeps what it
    was asked."""

    def __init__(self, *turns: Turn) -> None:
        self._turns = list(turns)
        self.asked: list[Transcript] = []

    @property
    def name(self) -> str:
        return "some-provider"

    def client(self, policy: ModelPolicy, /) -> LLMClient:
        return self

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 *,
                 within: float | None = None) -> Turn:
        self.asked.append(list(transcript))

        return self._turns.pop(0)


def _a_submission_of(files: object) -> Turn:
    return _a_turn_calling(SUBMIT_TOOL_NAME, {SUMMARY_FIELD: "a summary",
                                              EXPLANATION_FIELD: "an explanation",
                                              FILES_FIELD: files})


def _an_answer_of_no() -> Turn:
    """That the patch needs no code outside the repository changed, so it is
    proposed."""
    return _a_turn_calling(ANSWER_TOOL_NAME, {ANSWER_FIELD: False,
                                              EXPLANATION_FIELD: "an explanation"})


def _a_turn_calling(tool: str, arguments: dict[str, Any]) -> Turn:
    return Turn(text="", tool_calls=[ToolCall(id=f"call-{tool}", name=tool, arguments=arguments)],
                input_tokens=DONT_CARE_TOKENS, output_tokens=DONT_CARE_TOKENS)


def _a_code_fix(provider: _AProvider, write_branch: Mock) -> CodeFix:
    """A Code-Fix over the provider's model, with room to spare in every bound, a
    repository with nothing to say of the patch and a judge that flags nothing."""
    judge = create_autospec(ExplanationJudge, instance=True, return_value=[])

    return CodeFix(
        settings=as_handed(FixSettings)(
            codefix_max_tool_calls=12, codefix_max_tokens=1_000_000, codefix_max_seconds=3_600.0,
            codefix_effort=Reasoning.MEDIUM, codefix_max_output_tokens=128_000),
        repository_of=create_autospec(RepositoryOf, instance=True,
                                      return_value=some_repository()),
        code_search=CodeSearch.BOTH,
        model="dont-care-model",
        conversations=conversations_through(provider),
        recorder=create_autospec(Recorder, instance=True),
        judge=create_autospec(ExplanationJudgeFor, instance=True, return_value=judge),
        read_tier_tools=create_autospec(ReadTierTools, instance=True, return_value=[]),
        readers=RepositoryReaders(
            list_files=create_autospec(FileLister, instance=True, return_value=[SOME_PATH]),
            search=create_autospec(SourceSearcher, instance=True,
                                   return_value=SourceSearched(found=[])),
            search_by_meaning=create_autospec(MeaningSearcher, instance=True,
                                              return_value=SourceSearched(found=[])),
            index_notice=create_autospec(IndexNotice, instance=True, return_value=""),
            code_outside=create_autospec(
                CodeOutsideReader, instance=True,
                return_value=CodeOutsideThePatch(uses=[], defined={}, gone={}, unread=[])),
            contains=create_autospec(BranchMembership, instance=True, return_value=True),
            read_file=create_autospec(FileReader, instance=True, return_value="dont care")
        ),
        branch_head=create_autospec(BranchHead, instance=True,
                                    return_value=SOME_HEAD_OF_THE_BRANCH),
        write_branch=write_branch,
        open_pull_request=create_autospec(
            PullRequestOpener, instance=True,
            return_value=OpenedPullRequest(number=1, url="https://github.invalid/pull/1",
                                           branch=SOME_BRANCH))
    )


def _asked_with() -> dict[str, Any]:
    """An incident still wanted, that nobody wrote about, that nothing was done about
    and that nothing was claimed for before."""
    return {
        "service": SOME_SERVICE,
        "still_wanted": create_autospec(StillWanted, instance=True, return_value=True),
        "leads": create_autospec(Leads, instance=True, return_value=[]),
        "done": (),
        "deployed": None,
        "claimed": create_autospec(FixClaimed, instance=True, return_value=None),
        "claim": create_autospec(ClaimFix, instance=True, side_effect=lambda fix: fix)
    }


def _the_branch_was_written_with(write_branch: Mock,
                                 expected: dict[str, str]) -> Assertion[FixAnswer]:
    def assertion(_: FixAnswer) -> bool:
        written = [asked.kwargs["files"] for asked in write_branch.call_args_list]
        if written != [expected]:
            raise AssertionError(f"Expected one branch written with {expected}, got {written}")

        return True

    return assertion


def _it_was_asked(provider: _AProvider, *, times: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if len(provider.asked) != times:
            raise AssertionError(
                f"Expected the model to be asked [{times}] times, got [{len(provider.asked)}].")

        return True

    return assertion


def _the_second_request_ended_by_saying(provider: _AProvider, place: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        last = provider.asked[1][-1]
        if not isinstance(last, ToolResults) or place not in last.results[0].content:
            raise AssertionError(
                f"Expected the second request to end by saying [{place}], got {last}")

        return True

    return assertion
