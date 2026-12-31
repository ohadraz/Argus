"""What the suites of the proposal share: a model that says what a case has it say, the
repository it reads and writes, the judge of its explanation, and what is asserted of each.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any, TypedDict, Unpack
from unittest.mock import Mock, create_autospec

from agent_runtime import (
    Ask,
    Conversation,
    Conversations,
    CountsRejections,
    FlaggedClaim,
    ModelDidNotAnswer,
    ModelPolicy,
    OutOfTime,
    Reasoning,
    ToolCall,
    ToolDefinition,
    ToolResults,
    Transcript,
    Turn,
)
from argus_testkit import as_handed
from argus_testkit.assertions import Assertion
from codefix_agent.budget import FixSettings
from codefix_agent.judging import ExplanationJudge, ExplanationJudgeFor
from codefix_agent.proposing import BranchWriter, CodeFix, PullRequestOpener
from codefix_agent.repository_at import RepositoryReaders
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
    CodeUse,
    FixAnswer,
    FixClaimed,
    NoRepository,
    NotAnswered,
    NotTaken,
    OpenedPullRequest,
    ProposedFix,
    RevisionThatRan,
    SourceSearched,
)
from mitigation_contract import WhatArgusDid
from target_repository import CodeSearch, RepositoryOf, TargetRepository

from codefix_agent_test.framework.incident import SOME_SERVICE
from codefix_agent_test.framework.repository import (
    SOME_DEPLOYED_BRANCH,
    SOME_HEAD_OF_THE_BRANCH,
    SOME_PATH,
    some_repository,
)

SOME_SOURCE = "def average_spend_per_item_this_month(account):\n    ...\n"
SOME_FIXED_SOURCE = "def average_spend_per_item_this_month(account):\n    return 0\n"
# The same fix written another way.
ANOTHER_FIXED_SOURCE = "def average_spend_per_item_this_month(account):\n    return 0.0\n"
SOME_TEST_PATH = "tests/io_shop/test_spend_summary.py"
SOME_TEST_SOURCE = (
    "def test_an_empty_month_averages_nothing():\n"
    "    assert average_spend_per_item_this_month(None) == 0\n"
)

# What the live run actually submitted where a file's content belongs, and it is
# valid JSON, a valid string and a schema-valid argument - which is the whole
# reason nothing refused it. Not valid Python, which is the one thing that can be
# checked here.
A_PLACEHOLDER_WHERE_SOURCE_BELONGS = "(see above)"

# The words the complaint has to carry, not the sentence carrying them - a test pinning the whole
# wording breaks whenever the prose is improved.
WHAT_IS_NOT_SOURCE = "not source"
WHAT_NO_TEST_IS = "brought no test"

# What stood where a module's content belongs and is valid Python, which is why
# parsing it proves nothing - and what a submission holding one is told, in words
# rather than the sentence, as the complaint above is.
A_BARE_WORD = "PLACEHOLDER"
WHAT_A_PLACEHOLDER_IS = "is a placeholder"

# What a submission whose files leave out code the files they replace hold is told,
# and names a file might have lost.
WHAT_LEAVING_CODE_OUT_IS = "leave out code"
SOME_NAME_LEFT_OUT = "render_spend_summary"
ANOTHER_NAME_LEFT_OUT = "average_spend_per_item"

SOME_MODEL = "claude-sonnet-5"
SOME_EFFORT = Reasoning.MEDIUM
SOME_MAX_OUTPUT_TOKENS = 128_000

# Past every bound a test can set, so the two bounds a test did not name stay
# out of the way of the one it did.
ROOM_TO_SPARE_IN_TOKENS = 1_000_000
ROOM_TO_SPARE_IN_SECONDS = 3600.0

DONT_CARE_REASON = "dont care"

# What a turn costs where the test is not about cost. Zero rather than a
# plausible number, so a bound is only ever reached by a test that asked.
NO_TOKENS = 0

# What a submission is asked before it is opened - words rather than the sentence, as
# the complaint above is.
THE_QUESTION_A_SUBMISSION_IS_ASKED = "only once code outside this repository changes"

# What a submission speaking of several pieces of code outside its patch at once
# is told - words rather than sentences, as the complaint above is.
SPOKEN_OF_TOGETHER = "speaks of several pieces of code outside your patch"

# What a walk that ran out with its last submission sent back says it ended on.
WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS = "last submission was sent back"

DONT_CARE_SUMMARY = "a summary"
DONT_CARE_EXPLANATION = "an explanation"

# A reader and a checker of the stored figure, and an explanation speaking of the
# two together - which a check sends a submission back for.
SOME_READER = "src/io_shop/spend_report.py"
SOME_CHECKER = "src/io_shop/spend_reconciliation.py"
SOME_GROUP = f"{SOME_READER} and {SOME_CHECKER} keep trusting the stored figure."
# How the code outside a patch uses what it changes, as the read tier answers it.
SOME_USE = CodeUse(name="month", path=SOME_CHECKER, line=9, function="reconcile",
                   does="compares it with bought(account)")

# The judge of a submission's explanation: an explanation it finds nothing in, a
# sentence it finds unsupported, the explanation built around that sentence, and
# what Code-Fix writes in its place once it is sent back.
SOME_SOUND_EXPLANATION = "The division by zero is gone: the function returns 0 for an empty month."
SOME_UNSUPPORTED_SENTENCE = "every shopper's account page now loads"
SOME_WHY_IT_IS_UNSUPPORTED = "nothing has run the fix; that a page loads is what it should do"
SOME_FLAGGED_EXPLANATION = (
    f"{SOME_SOUND_EXPLANATION.removesuffix('.')}, so {SOME_UNSUPPORTED_SENTENCE}."
)
SOME_FLAGGED_CLAIM = FlaggedClaim(quote=SOME_UNSUPPORTED_SENTENCE, rows=(),
                                  why=SOME_WHY_IT_IS_UNSUPPORTED)
SOME_REWRITTEN_EXPLANATION = (
    f"{SOME_SOUND_EXPLANATION.removesuffix('.')}, so the page that shows it should load again."
)

# Explanations no flag could be kept in: nothing is left of them once a quote
# is matched in them, so a judge asked of one is paid for nothing.
AN_EMPTY_EXPLANATION = ""
AN_EXPLANATION_OF_QUOTE_MARKS_AND_A_DASH_ALONE = "“ — ”"


def the_model_was_told(model: Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if said not in model.everything_it_was_told():
            raise AssertionError(
                f"Expected the model to have been told [{said!r}]; it was not."
            )

        return True

    return assertion


def a_result_said(model: Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if said not in model.what_its_results_said():
            raise AssertionError(
                f"Expected a result handed back to the model to carry "
                f"[{said!r}]; none did."
            )

        return True

    return assertion


def the_branch_written_mentions(repository: Repository, incident: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written = repository.write_branch.call_args.kwargs["branch"]

        if incident not in written:
            raise AssertionError(
                f"Expected a branch naming [{incident}], got [{written}]."
            )

        return True

    return assertion


def the_head_was_read_of(repository: Repository, branch: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = [call.args for call in repository.branch_head.call_args_list]

        if asked != [(branch,)]:
            raise AssertionError(
                f"Expected the head of [{branch}] read once, it was read for {asked}."
            )

        return True

    return assertion


def the_patch_written_was(repository: Repository,
                          patch: dict[str, str]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written = repository.write_branch.call_args.kwargs["files"]

        if written != patch:
            raise AssertionError(f"Expected the patch {patch}, got {written}.")

        return True

    return assertion


def the_line_saying(use: CodeUse) -> str:
    """How one use of the changed code is said, to the model and on the pull
    request: where it is, the function it is in, and what it does."""
    return f"{use.path}:{use.line}, in {use.function}: {use.does}"


def a_pull_request_was_opened(repository: Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if not repository.open_pull_request.call_args_list:
            raise AssertionError("Expected a pull request to be opened, none was.")

        return True

    return assertion


def wanted_for(asks: int) -> StillWanted:
    """A walk that is still wanted the first `asks` times it is asked, and
    never after - asked before each of Code-Fix's turns, before a submission is
    judged, and before a fix is written."""
    asked: list[bool] = []

    def still_wanted() -> bool:
        wanted = len(asked) < asks
        asked.append(wanted)
        return wanted

    return still_wanted


def the_answer_was(expected: type[FixAnswer]) -> Assertion[FixAnswer]:
    def assertion(answer: FixAnswer) -> bool:
        if not isinstance(answer, expected):
            raise AssertionError(
                f"Expected asking for a fix to come to [{expected.__name__}], got [{answer!r}].")

        return True

    return assertion


def the_answer_says(wanted: str) -> Assertion[FixAnswer]:
    """The reason an answer gives: its own words, or those of the failure it
    holds."""
    def assertion(answer: FixAnswer) -> bool:
        match answer:
            case NoRepository() | NotAnswered():
                said = answer.because
            case NotTaken():
                said = str(answer.failure)
            case _:
                said = ""

        if wanted not in said:
            raise AssertionError(f"Expected the answer to say [{wanted}], got [{answer!r}].")

        return True

    return assertion


def no_branch_was_written(repository: Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if repository.write_branch.call_args_list:
            raise AssertionError(
                f"Expected nothing written, got "
                f"{repository.write_branch.call_count} branch writes."
            )

        if repository.open_pull_request.call_args_list:
            raise AssertionError(
                f"Expected nothing proposed, got "
                f"{repository.open_pull_request.call_count} pull requests."
            )

        return True

    return assertion


def nothing_was_proposed() -> Assertion[ProposedFix]:
    def assertion(proposed: ProposedFix) -> bool:
        if proposed.pull_request is not None:
            raise AssertionError(f"Expected no proposal, got [{proposed.pull_request}].")

        return True

    return assertion


def it_explained(explanation: str) -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if came_back.explanation != explanation:
            raise AssertionError(
                f"Expected Code-Fix's account of the code to come back as "
                f"[{explanation}], got [{came_back.explanation}]."
            )

        return True

    return assertion


def it_came_back_needing_code_outside() -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if not came_back.needs_code_outside:
            raise AssertionError(
                "Expected the fix to come back as needing code outside the "
                "repository, and it came back as not needing any."
            )

        return True

    return assertion


def the_conversation_said(model: Model, said: str, times: int) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        counted = model.what_the_last_request_said().count(said)

        if counted != times:
            raise AssertionError(
                f"Expected the conversation to say [{said!r}] {times} times, and "
                f"it said it {counted} times."
            )

        return True

    return assertion


def asks_to_list_files(costing: int = NO_TOKENS) -> Turn:
    return a_turn_calling("list_repository_files", {}, costing)


def asks_to_search_for(query: str) -> Turn:
    return a_turn_calling("search_repository", {"query": query})


def asks_to_read(path: str, costing: int = NO_TOKENS) -> Turn:
    return a_turn_calling("read_repository_file", {"path": path}, costing)


def asks_to_search_by_meaning_for(description: str) -> Turn:
    return a_turn_calling(
        "search_repository_by_meaning", {"description": description}
    )


def reports_nothing_to_change(explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    return a_turn_calling("report_nothing_to_change", {
        "explanation": explanation
    })


def submits_a_fix_touching(*paths: str,
                           summary: str = DONT_CARE_SUMMARY,
                           explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    """A fix of these files, with the test every fix brings - none at all where
    no path is given, since that is a patch with nothing in it."""
    return a_turn_calling("submit_fix", {
        "summary": summary,
        "explanation": explanation,
        "files": [
            *({"path": path, "content": SOME_FIXED_SOURCE} for path in paths),
            *([{"path": SOME_TEST_PATH, "content": SOME_TEST_SOURCE}] if paths else [])
        ]
    })


def submits_a_fix_whose_content_is(content: str,
                                   path: str = SOME_PATH,
                                   summary: str = DONT_CARE_SUMMARY,
                                   explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    """A submission attaching one file whose content is whatever a test says,
    and the test every fix brings.

    Beside the builder above rather than a parameter on it: what that one says
    is "a fix of these files", and every caller of it means a fix that is fine.
    """
    return a_turn_calling("submit_fix", {
        "summary": summary,
        "explanation": explanation,
        "files": [{"path": path, "content": content},
                  {"path": SOME_TEST_PATH, "content": SOME_TEST_SOURCE}]
    })


def submits_a_fix_bringing_no_test(path: str = SOME_PATH,
                                   content: str = SOME_FIXED_SOURCE) -> Turn:
    """A fix of one file and nothing else - sound in itself, and proving
    nothing."""
    return a_turn_calling("submit_fix", {
        "summary": DONT_CARE_SUMMARY,
        "explanation": DONT_CARE_EXPLANATION,
        "files": [{"path": path, "content": content}]
    })


def answers_it_works_on_its_own(explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    """No to the question a submission is asked: the change helps this
    incident's users with nothing outside the repository changed."""
    return a_turn_calling("answer_question", {
        "answer": False,
        "explanation": explanation
    })


def answers_it_needs_code_outside(explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    """Yes to the question a submission is asked: the change helps nobody until
    code outside the repository changes too."""
    return a_turn_calling("answer_question", {
        "answer": True,
        "explanation": explanation
    })


def a_turn_calling(tool: str,
                   arguments: dict[str, Any],
                   costing: int = NO_TOKENS) -> Turn:
    """One turn asking for one thing, costing nothing unless a test says so.

    Free by default so that a bound is only ever reached by a test that asked
    for one - the same reason the investigator's turns are free. Costed where
    it matters, which is the reading: Code-Fix reads whole files, so what a
    turn costs is most of what a run costs, and until now no turn here could
    cost anything at all.
    """
    return Turn(
        text="",
        tool_calls=[ToolCall(id=f"call-{tool}", name=tool, arguments=arguments)],
        input_tokens=costing,
        output_tokens=NO_TOKENS
    )


class Model:
    """A scripted conversation: one prepared turn per time it is asked.

    A stub rather than a mock, because what a test says about it is what the
    model *did*, and a scripted sequence says that in the order the loop drives
    it. Runs out deliberately - a loop asking for more turns than a test
    prepared is a loop that did not stop when it should have, and a stub that
    repeated its last turn forever would hide that behind a hang.
    """

    def __init__(self,
                 turns: list[Turn | ModelDidNotAnswer | OutOfTime],
                 clock: Clock | None = None,
                 each_taking: float = 0.0) -> None:
        self.turns = list(turns)
        self.transcripts: list[Transcript] = []
        self.tools_offered: list[list[ToolDefinition]] = []
        # How long each call was given to answer in, in order.
        self.given: list[float | None] = []
        self._clock = clock
        self._each_taking = each_taking

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 /,
                 *,
                 within: float | None = None) -> Turn:
        self.transcripts.append(list(transcript))
        self.tools_offered.append(list(tools))
        self.given.append(within)

        if not self.turns:
            raise AssertionError("The loop asked for more turns than were scripted.")

        answered = self.turns.pop(0)

        # Each turn takes its time before it arrives, or fails to.
        if self._clock is not None:
            self._clock.reading += self._each_taking

        # A turn that is an exception is raised rather than returned, because
        # that is what the seam does with it: a turn the model did not finish
        # carries nothing to hand back, and what the loop does about it is the
        # point of the tests that script one.
        if isinstance(answered, ModelDidNotAnswer | OutOfTime):
            raise answered

        return answered

    def conversations(self,
                      incident_id: str,
                      recorder: Recorder,
                      *,
                      policy: ModelPolicy) -> Conversation:
        """The `Conversations` seam, handing back this script whatever it is
        asked to build - which incident, recorder and policy are the subject
        of the tests that hand over a specced double instead."""
        return self.converse

    def everything_it_was_told(self) -> str:
        """Every word put to the model across the whole conversation.

        One string rather than a structure: what a test here cares about is
        whether a fact reached the model at all, not which message carried it -
        and an assertion naming a message index would break whenever the
        conversation gained a line.
        """
        said: list[str] = []

        for transcript in self.transcripts:
            for exchange in transcript:
                if isinstance(exchange, Ask):
                    said.append(exchange.text)
                elif isinstance(exchange, ToolResults):
                    said.extend(result.content for result in exchange.results)

        return "\n".join(said)

    def what_it_was_told_first(self) -> str:
        """The opening message, which is everything said before it read
        anything."""
        opening = self.transcripts[0][0] if self.transcripts else None

        return opening.text if isinstance(opening, Ask) else ""

    def what_its_results_said(self) -> str:
        """Every result handed back to it, across the whole conversation."""
        return "\n".join(
            result.content
            for exchange in self.what_it_was_last_sent()
            if isinstance(exchange, ToolResults)
            for result in exchange.results
        )

    def what_the_last_request_said(self) -> str:
        """Every word in the last request, which carries the whole conversation
        - so a fact said twice anywhere in it is said twice here."""
        said: list[str] = []

        for exchange in self.what_it_was_last_sent():
            if isinstance(exchange, Ask):
                said.append(exchange.text)
            elif isinstance(exchange, ToolResults):
                said.extend(result.content for result in exchange.results)

        return "\n".join(said)

    def what_it_was_last_sent(self) -> Transcript:
        return self.transcripts[-1] if self.transcripts else []


def a_model_that(*turns: Turn | OutOfTime,
                 clock: Clock | None = None,
                 each_taking: float = 0.0) -> Model:
    """A model answering with these turns, each taking `each_taking` seconds on
    `clock` where one is given."""
    return Model(list(turns), clock=clock, each_taking=each_taking)


class Clock:
    """The budget's clock, moved only by the model's turns taking their time."""

    def __init__(self) -> None:
        self.reading = 0.0

    def now(self) -> float:
        return self.reading


def a_patch_leaving_out(*names: str) -> CodeOutsideThePatch:
    """What the read tier answers of a patch whose module leaves out `names` - or,
    with none, of one that left nothing out."""
    return CodeOutsideThePatch(uses=[], defined={},
                               gone={SOME_PATH: [*names]} if names else {}, unread=[])


class _RepositoryPorts(TypedDict):
    """The ports the loop reaches the repository through, as the fields a
    `CodeFix` is built from."""

    read_tier_tools: ReadTierTools
    readers: RepositoryReaders
    branch_head: BranchHead
    write_branch: BranchWriter
    open_pull_request: PullRequestOpener


class Repository:
    """The ports the loop reaches the repository through.

    Spec'd against the `Protocol`s, which are what the loop is asked through:
    the read tier's methods satisfy them where the process is assembled, and
    the loop is asked about a repository and never learns there is a tier. The
    same reasoning that puts `Protocol`s in the investigator's `retrieval`.
    """

    def __init__(self,
                 holding: list[str],
                 whose_source_is: str,
                 found: list[str],
                 reading_like: list[str],
                 whose_index_says: str,
                 *, containing_what_ran: bool,
                 serving: list[ToolDefinition],
                 whose_code_outside_is: CodeOutsideThePatch) -> None:
        self.read_tier_tools: Any = create_autospec(
            ReadTierTools, instance=True, return_value=serving
        )
        self.list_files: Any = create_autospec(
            FileLister, instance=True, return_value=holding
        )
        self.search: Any = create_autospec(
            SourceSearcher, instance=True, return_value=SourceSearched(found=found)
        )
        self.search_by_meaning: Any = create_autospec(
            MeaningSearcher, instance=True, return_value=SourceSearched(found=reading_like)
        )
        self.index_notice: Any = create_autospec(
            IndexNotice, instance=True, return_value=whose_index_says
        )
        self.read_file: Any = create_autospec(
            FileReader, instance=True, return_value=whose_source_is
        )
        self.code_outside: Any = create_autospec(
            CodeOutsideReader, instance=True, return_value=whose_code_outside_is
        )
        self.contains: Any = create_autospec(
            BranchMembership, instance=True, return_value=containing_what_ran
        )
        self.branch_head: Any = create_autospec(
            BranchHead, instance=True, return_value=SOME_HEAD_OF_THE_BRANCH
        )
        self.write_branch: Any = create_autospec(
            BranchWriter, instance=True, return_value="a-branch"
        )
        self.open_pull_request: Any = create_autospec(
            PullRequestOpener,
            instance=True,
            return_value=OpenedPullRequest(
                number=1,
                url="https://github.invalid/dont-care/dont-care/pull/1",
                branch="a-branch"
            )
        )

    def ports(self) -> _RepositoryPorts:
        """The seams, as the fields a `CodeFix` is built from.

        Handed over as one mapping because a test that reads the repository
        needs all of them and only ever cares about one - naming the rest at
        each call site would bury the line the test is actually about.
        """
        return _RepositoryPorts(
            read_tier_tools=self.read_tier_tools,
            readers=RepositoryReaders(
                list_files=self.list_files,
                search=self.search,
                search_by_meaning=self.search_by_meaning,
                index_notice=self.index_notice,
                code_outside=self.code_outside,
                contains=self.contains,
                read_file=self.read_file
            ),
            branch_head=self.branch_head,
            write_branch=self.write_branch,
            open_pull_request=self.open_pull_request
        )


def a_repository(holding: list[str] | None = None,
                 whose_source_is: str = SOME_SOURCE,
                 where: list[str] | None = None,
                 reading_like: list[str] | None = None,
                 whose_index_says: str = "",
                 *, containing_what_ran: bool = True,
                 serving: list[ToolDefinition] | None = None,
                 whose_code_outside_is: CodeOutsideThePatch | None = None) -> Repository:
    """The repository as the loop sees it - indexed, and current unless said.

    `whose_index_says` empty is an index describing the commit being fixed,
    which is the ordinary state and the one that must add nothing to what the
    model is told. `containing_what_ran` is the same for the branch read: it contains
    the revision that ran unless said.

    `serving` is the read tier's tools the loop offers beside its own - none
    unless said, since which reads a deployment holds is `tools`' to decide and
    `test_tools`' to pin.
    """
    return Repository(
        holding or [SOME_PATH],
        whose_source_is,
        where if where is not None else [f"{SOME_PATH}:8: the flag is read here"],
        reading_like if reading_like is not None else [
            f"{SOME_PATH}:4-9\n{SOME_SOURCE}"
        ],
        whose_index_says,
        containing_what_ran=containing_what_ran,
        serving=serving or [],
        whose_code_outside_is=whose_code_outside_is or CodeOutsideThePatch(uses=[], defined={},
                                                                                    gone={},
                                                                                    unread=[])
    )


class _Configuration(TypedDict):
    """What the fix loop is bounded and aimed by, as the fields a `CodeFix` is
    built from - its own settings, which repository holds the service, the ways
    code is searched and the model."""

    settings: FixSettings
    repository_of: RepositoryOf
    code_search: CodeSearch
    model: str


def a_configuration(base_branch: str = SOME_DEPLOYED_BRANCH,
                    max_tool_calls: int = 12,
                    retrieval: CodeSearch = CodeSearch.BOTH,
                    model: str = SOME_MODEL,
                    effort: Reasoning = SOME_EFFORT,
                    max_output_tokens: int = SOME_MAX_OUTPUT_TOKENS,
                    max_tokens: int = ROOM_TO_SPARE_IN_TOKENS,
                    max_seconds: float = ROOM_TO_SPARE_IN_SECONDS
                    ) -> _Configuration:
    """What the fix loop is bounded and aimed by.

    Handed over as one mapping for the reason `ports` is: a test about one
    figure in one of them needs them all.

    `base_branch` is what a fix is cut from and proposed onto - the branch that
    is actually deployed.

    The three bounds exist for the reason the investigation's do: they fail
    differently and none implies the others. An agent reading whole files is
    cheap in calls and ruinous in tokens, which is exactly the case a call
    count alone cannot see. Generous by default, so that a bound binding in a
    test which never mentioned one would be the test's own doing.

    `retrieval` is which ways of finding code the model is offered. Both by
    default, because a deployment that has an index should use it - and because
    the tests that care which are offered say so, where the rest are about what
    happens once something has been found.

    `model` and `effort` are which model writes the fix and how hard it is
    asked to think. Deliberately not the production defaults: a test asserting
    that the configured model is the one asked for would pass against a loop
    ignoring the setting entirely, if the setting happened to name what the
    code would have reached for anyway.
    """
    return _Configuration(
        settings=some_settings(max_tool_calls=max_tool_calls,
                               effort=effort,
                               max_output_tokens=max_output_tokens,
                               max_tokens=max_tokens,
                               max_seconds=max_seconds),
        repository_of=held_in(some_repository(base_branch=base_branch)),
        code_search=retrieval,
        model=model
    )


def some_settings(max_tool_calls: int = 12,
                  effort: Reasoning = SOME_EFFORT,
                  max_output_tokens: int = SOME_MAX_OUTPUT_TOKENS,
                  max_tokens: int = ROOM_TO_SPARE_IN_TOKENS,
                  max_seconds: float = ROOM_TO_SPARE_IN_SECONDS
                  ) -> FixSettings:
    """What one attempt at a fix may spend, how hard it thinks and how much
    room its answer gets (`a_configuration`)."""
    return as_handed(FixSettings)(
        codefix_max_tool_calls=max_tool_calls,
        codefix_max_tokens=max_tokens,
        codefix_max_seconds=max_seconds,
        codefix_effort=effort,
        codefix_max_output_tokens=max_output_tokens
    )


def held_in(repository: TargetRepository | None) -> Mock:
    """The lookup Code-Fix's root hands it, answering `repository` for any service -
    or, with none, a deployment that declares no repository for it."""
    repository_of: Mock = create_autospec(RepositoryOf, instance=True, return_value=repository)

    return repository_of


class _Ports(TypedDict, total=False):
    """Any of what a `CodeFix` is built from, named by a case that means it."""

    settings: FixSettings
    repository_of: RepositoryOf
    code_search: CodeSearch
    model: str
    conversations: Conversations
    recorder: Recorder
    judge: ExplanationJudgeFor
    read_tier_tools: ReadTierTools
    readers: RepositoryReaders
    branch_head: BranchHead
    write_branch: BranchWriter
    open_pull_request: PullRequestOpener
    now: Callable[[], float]
    rejected: CountsRejections


def a_code_fix(**instead: Unpack[_Ports]) -> CodeFix:
    """A Code-Fix with room to spare in every bound, over a repository that is
    indexed and current, whose model nobody scripted, whose receipts nobody
    reads and whose judge flags nothing - but for what a case names. Built
    afresh at each call, so no case hears another's."""
    built = CodeFix(**a_configuration(), **a_repository().ports(),
                    conversations=create_autospec(Conversations, instance=True),
                    recorder=create_autospec(Recorder, instance=True),
                    judge=a_judge_for(create_autospec(ExplanationJudge, instance=True,
                                                      return_value=[])))

    return replace(built, **instead)


class _AskedWith(TypedDict):
    """What a `CodeFix` is asked for a fix with, beside the hypothesis and the
    incident."""

    service: str
    still_wanted: StillWanted
    leads: Leads
    done: Sequence[WhatArgusDid]
    deployed: RevisionThatRan | None
    claimed: FixClaimed
    claim: ClaimFix


class _Instead(TypedDict, total=False):
    """Any of `_AskedWith`, named by a case that asks with it instead."""

    service: str
    still_wanted: StillWanted
    leads: Leads
    done: Sequence[WhatArgusDid]
    deployed: RevisionThatRan | None
    claimed: FixClaimed
    claim: ClaimFix


def asked_with(**instead: Unpack[_Instead]) -> _AskedWith:
    """What a fix is asked for with, as a case about something else needs it: an
    incident on one service, wanted throughout, that nobody wrote about, that nothing was done
    about and that no revision is known to have run for, with nothing claimed
    before and a claim that stands as it is asked. A case names what it asks
    with instead."""
    built = _AskedWith(service=SOME_SERVICE,
                       still_wanted=create_autospec(StillWanted, instance=True,
                                                    return_value=True),
                       leads=create_autospec(Leads, instance=True, return_value=[]),
                       done=(),
                       deployed=None,
                       claimed=create_autospec(FixClaimed, instance=True, return_value=None),
                       claim=a_claim_standing_as_asked())
    built.update(instead)

    return built


def a_claim_standing_as_asked() -> Mock:
    """Claims a fix where none was claimed before, so the one asked stands."""
    claim: Mock = create_autospec(ClaimFix, instance=True, side_effect=lambda fix: fix)

    return claim


def a_judge_finding(*finding: list[FlaggedClaim] | None) -> Any:
    """A judge of a submission's explanation, finding these claims unsupported
    in each explanation it is handed, in turn - `None`, not answering.

    Runs out past them with an error saying so, as `Model` does: an
    explanation judged more times than a test scripted is a loop that judged
    when it should not have.
    """
    return create_autospec(ExplanationJudge, instance=True,
                           side_effect=[*finding, _judged_too_often()])


def a_judge_out_of_time() -> Any:
    """A judge whose call the walk's time ran out under."""
    return create_autospec(ExplanationJudge, instance=True,
                           side_effect=[OutOfTime(DONT_CARE_REASON), _judged_too_often()])


def _judged_too_often() -> AssertionError:
    """What a judge asked past its script raises, in place of a bare
    `StopIteration`."""
    return AssertionError("The loop judged more explanations than were scripted.")


def a_judge_for(judge: Any) -> Any:
    """The `ExplanationJudgeFor` seam, building `judge` whatever it is asked for
    - which incident and recorder are the subject of the test that asks."""
    return create_autospec(ExplanationJudgeFor, instance=True, return_value=judge)


def _the_explanation_judged(asked: Any) -> str:
    """The explanation one call to the judge was handed, by position or name."""
    return str(asked.args[0] if asked.args else asked.kwargs["explanation"])


def judged_only(judge: Any, explanations: list[str]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        judged = [_the_explanation_judged(asked) for asked in judge.call_args_list]

        if judged != explanations:
            raise AssertionError(
                f"Expected the judge handed only {explanations}, and it was handed {judged}")

        return True

    return assertion
