"""Proposing a permanent fix for the cause an incident was traced to (§7.4).

The loop: the model is handed what the investigation concluded, reads as much of
the repository as it needs, and submits a patch. What happens to that patch is
not the model's - this module writes it to a branch and opens a draft pull
request, and there is no arrangement of tool calls that gets it any further.

Two things are asserted hardest. That a fix proposing no files opens nothing -
"the fault is not in the code" is a real conclusion and must not arrive as an
empty pull request - and that a repository which refused the work is never
reported as a proposal, because the incident would then end on a link to
nothing.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Final, TypedDict, Unpack
from unittest.mock import Mock, call, create_autospec

import pytest
from agent_runtime import (
    RETRIEVED_TEXT_IS_DATA,
    AnswerMalformed,
    AnswerTruncated,
    Ask,
    Conversation,
    Conversations,
    CountsRejections,
    FlaggedClaim,
    ModelDidNotAnswer,
    ModelPolicy,
    ModelRefused,
    OutOfTime,
    Reasoning,
    ToolCall,
    ToolDefinition,
    ToolResults,
    Transcript,
    Turn,
    fenced,
)
from argus_testkit import Kept, as_handed
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_error_mentioned,
    the_same_error_reached_the_caller,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting, calling
from codefix_agent.budget import FixSettings
from codefix_agent.judging import ExplanationJudge, ExplanationJudgeFor
from codefix_agent.opening import NoFileInScope
from codefix_agent.prompting import (
    ANSWER_FIELD,
    ANSWER_TOOL_NAME,
    CONTENT_FIELD,
    EXPLANATION_FIELD,
    FILES_FIELD,
    PATH_FIELD,
    SUBMIT_FIX,
    SUBMIT_TOOL_NAME,
    SUMMARY_FIELD,
)
from codefix_agent.proposing import (
    BranchWriter,
    CodeFix,
    FixDeclined,
    FixNotAnswered,
    FixNotLookedFor,
    FixNotProposed,
    FixStopped,
    PullRequestOpener,
)
from codefix_agent.receipts import (
    BRANCH_ARGUMENT,
    BRANCH_HEAD_TOOL,
    CODE_OUTSIDE_TOOL,
    CONTAINS_TOOL,
    FILES_ARGUMENT,
    INDEX_FRESHNESS_TOOL,
    OPEN_PULL_REQUEST_TOOL,
    REVISION_ARGUMENT,
    WRITE_BRANCH_TOOL,
)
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
from codefix_agent.tools import (
    DESCRIPTION_ARGUMENT,
    LIST_FILES_TOOL,
    PATH_ARGUMENT,
    QUERY_ARGUMENT,
    READ_FILE_TOOL,
    READ_TIER_HELD,
    REF_ARGUMENT,
    SEARCH_BY_MEANING_TOOL,
    SEARCH_TOOL,
    SERVICE_ARGUMENT,
)
from conversation_contract import (
    LONGEST_KEPT_WHOLE,
    Leads,
    Meaning,
    Standing,
    ThreadMessage,
    Weighing,
    cut_to_fit,
)
from core import new_id, to_iso
from core.models import a_chat_message
from core.replay import CallType, Recorder, ReplayEntry
from core.still_wanted import StillWanted
from core.stored import NewerShape
from fix_contract import (
    ClaimedFix,
    ClaimFix,
    CodeOutsideThePatch,
    CodeUse,
    FileAsItRan,
    FixClaimed,
    OpenedPullRequest,
    ProposedFix,
    SourceSearched,
)
from investigation_contract import Evidence, FailureMode, Hypothesis
from mitigation_contract import REVERT_FEATURE_FLAG, ActionIdentity, Verdict, WhatArgusDid
from narration import what_was_done
from target_repository import (
    PYTEST_COLLECTS,
    CodeSearch,
    RepositoryOf,
    SuiteNaming,
    TargetRepository,
)

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

DONT_CARE_INCIDENT = "incident-41"
# The service the incident is on, whose repository every read and write is of.
SOME_SERVICE = "payments"


def a_hypothesis(summary: str,
                 *claims: str,
                 mode: FailureMode = FailureMode.FEATURE_FLAG_TOGGLE) -> Hypothesis:
    """What the investigation concluded, as Code-Fix is handed it.

    Above the constants rather than below with the other helpers, because one
    of those constants is built from it and a module runs top to bottom.

    The whole finding rather than its sentence: the evidence is where the log
    line lives, and a log line from this shop names the file and the line the
    fault was raised on. A summary alone makes the agent search for what it was
    already told.
    """
    return Hypothesis(
        incident_id=DONT_CARE_INCIDENT,
        summary=summary,
        failure_mode=mode,
        confidence=0.9,
        supporting_evidence=[Evidence(claim=claim, at=None) for claim in claims]
    )


DONT_CARE_HYPOTHESIS = a_hypothesis("the monthly spend figure divides by an empty month")
SOME_PATH = "src/io_shop/spend_summary.py"
SOME_SOURCE = "def average_spend_per_item_this_month(account):\n    ...\n"
SOME_FIXED_SOURCE = "def average_spend_per_item_this_month(account):\n    return 0\n"
# Another file a fix might touch, and the same fix written another way.
ANOTHER_PATH = "src/io_shop/spend_page.py"
ANOTHER_FIXED_SOURCE = "def average_spend_per_item_this_month(account):\n    return 0.0\n"
SOME_TEST_PATH = "tests/io_shop/test_spend_summary.py"
SOME_TEST_SOURCE = (
    "def test_an_empty_month_averages_nothing():\n"
    "    assert average_spend_per_item_this_month(None) == 0\n"
)
SOME_REVISION_THAT_RAN = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"
# The branch a fix is cut from and proposed onto, as a deployment names it.
SOME_DEPLOYED_BRANCH = "main"
# Where the branch a fix is cut from points, as the read tier answers it.
SOME_HEAD_OF_THE_BRANCH = "8c1d4b07a2e95f3360d1c4e8b7a9f20e51d6c3a4"

# What the live run actually submitted where a file's content belongs, and it is
# valid JSON, a valid string and a schema-valid argument - which is the whole
# reason nothing refused it. Not valid Python, which is the one thing that can be
# checked here.
A_PLACEHOLDER_WHERE_SOURCE_BELONGS = "(see above)"

# The words the complaint has to carry, not the sentence carrying them - as the
# last-call warning above pins words rather than prose.
WHAT_IS_NOT_SOURCE = "not source"
WHAT_NO_TEST_IS = "brought no test"

# What stood where a module's content belongs and is valid Python, which is why
# parsing it proves nothing - and what a submission holding one is told, in words
# rather than the sentence, for the reason the warning above pins words.
A_BARE_WORD = "PLACEHOLDER"
WHAT_A_PLACEHOLDER_IS = "is a placeholder"

# What a submission whose files leave out code the files they replace hold is told,
# and names a file might have lost.
WHAT_LEAVING_CODE_OUT_IS = "leave out code"
SOME_NAME_LEFT_OUT = "render_spend_summary"
ANOTHER_NAME_LEFT_OUT = "average_spend_per_item"

# What the files the evidence names are listed under, and what one the
# repository does not hold is said to be.
FILES_NAMED_IN_THE_EVIDENCE = "Files named in the evidence:"
WHICH_THE_REPOSITORY_DOES_NOT_HOLD = "which the repository does not hold"

SOME_MODEL = "claude-sonnet-5"
SOME_EFFORT = Reasoning.MEDIUM
SOME_MAX_OUTPUT_TOKENS = 128_000

# Past every bound a test can set, so the two bounds a test did not name stay
# out of the way of the one it did.
ROOM_TO_SPARE_IN_TOKENS = 1_000_000
ROOM_TO_SPARE_IN_SECONDS = 3600.0

DONT_CARE_REASON = "dont care"

# How a fix that ran out says so, restated from what a reader is told: which
# bound, and whether a submission was waiting on its answer.
RAN_OUT_OF_TIME_BEFORE_SUBMITTING = (
    "the agent read until it ran out of time without submitting a fix"
)
NEVER_ANSWERED_FOR = "never said whether it needs code outside the repository"
# How each bound is named to a reader, in the log as in the failure.
THE_TOOL_CALL_BOUND = "tool calls"
THE_TIME_BOUND = "time"

# What a turn costs where the test is not about cost. Zero rather than a
# plausible number, so a bound is only ever reached by a test that asked.
NO_TOKENS = 0

# The words the warning has to carry, not the sentence it carries them in -
# a test pinning the whole wording breaks whenever the prose is improved,
# and what matters is that the model was told which turn it is on.
THE_LAST_CALL_WARNING = "last call"

# What a result too large for the room the run has left is answered with -
# words rather than the sentence, for the reason the warning above pins words.
THE_ANSWER_WITHHELD = "too large to send"

# The words that send the model to what it was already told, not the sentence
# carrying them - for the reason the warning above pins words rather than prose.
WHAT_THE_CONCLUSION_ALREADY_NAMES = "read it before you search"

# What a lead nobody weighed is said to be, and where people wrote - words
# rather than sentences, for the reason the warning above pins words.
WHAT_AN_UNWEIGHED_LEAD_IS_CALLED = "never weighed"
THE_THREAD = "incident's thread"
WHAT_THE_FINDING_IS_TO_A_WEIGHING = "outranks"

# What heads the actions Argus took, below the leads - words rather than a
# sentence, for the reason the warning above pins words.
WHAT_ARGUS_DID = "What Argus did"

# What a submission is asked before it is opened, and what an answer nobody
# asked for is told - words rather than sentences, for the reason the warning
# above pins words.
THE_QUESTION_A_SUBMISSION_IS_ASKED = "only once code outside this repository changes"
NO_QUESTION_IS_OPEN = "no question is open"
NOT_RUN_UNTIL_ANSWERED = "answer the question first"

# What a submission speaking of several pieces of code outside its patch at once
# is told - words rather than sentences, for the reason the warning above pins
# words.
SPOKEN_OF_TOGETHER = "speaks of several pieces of code outside your patch"

# What a call sent beside a submission sent back is told - words rather than
# sentences, for the reason the warning above pins words.
NOT_RUN_UNTIL_SUBMITTED_AGAIN = "submit again first"

# What a walk that ran out with its last submission sent back says it ended on.
WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS = "last submission was sent back"

# How the adapter says a turn that ran out of room, in its own words - which
# are the vendor's stop reason and nothing a reader of the incident can use.
WHAT_A_TURN_CUT_SHORT_IS_SAID_AS = "the model did not complete its turn (stop_reason=max_tokens)"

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

# A patch of the file and the test every fix brings, as submit_fix carries it.
SOME_SOUND_FILES = [{PATH_FIELD: SOME_PATH, CONTENT_FIELD: SOME_FIXED_SOURCE},
                    {PATH_FIELD: SOME_TEST_PATH, CONTENT_FIELD: SOME_TEST_SOURCE}]

# Every submission its files send back before it is asked anything, by its files
# and its explanation: one whose content is not source, one that is a placeholder,
# one bringing no test, and one with no files.
SUBMISSIONS_THEIR_FILES_SEND_BACK = [
    pytest.param([{PATH_FIELD: SOME_PATH, CONTENT_FIELD: A_PLACEHOLDER_WHERE_SOURCE_BELONGS}],
                 DONT_CARE_EXPLANATION, id="not-source"),
    pytest.param([{PATH_FIELD: SOME_PATH, CONTENT_FIELD: A_BARE_WORD}, *SOME_SOUND_FILES[1:]],
                 DONT_CARE_EXPLANATION, id="a-placeholder"),
    pytest.param(SOME_SOUND_FILES[:1], DONT_CARE_EXPLANATION, id="no-test"),
    pytest.param([], DONT_CARE_EXPLANATION, id="no-files")
]
# And every one a check sends back: those, and one speaking of code outside its
# patch as a group.
SUBMISSIONS_A_CHECK_SENDS_BACK = [
    pytest.param(SOME_SOUND_FILES, SOME_GROUP, id="speaking-of-code-outside-as-a-group"),
    *SUBMISSIONS_THEIR_FILES_SEND_BACK
]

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
# What the pull request says of an explanation no judge read, and why none did -
# words rather than sentences, for the reason the warning above pins words.
WHAT_NOT_CHECKED_IS = "was not checked against what Code-Fix read"
THE_JUDGE_DID_NOT_ANSWER = "did not answer"
NO_TIME_WAS_LEFT = "no time left"
PAST_THE_BUDGET = "past the fix's budget"
SUBMITTED_AGAIN_SINCE = "submitted again after the check"

# What the pull request says where the code outside its patch could not be read, and
# what each call that ends the fix is told in a turn that ended it more than once.
WHAT_OUTSIDE_UNREAD_IS = "could not be read, and the patch was not compared"
WHAT_ANSWERED_MORE_THAN_ONCE_IS = "answered more than once"

# What a refused fix is counted as, and the check each refusal is counted under:
# names a chart is drawn by, so restated here rather than imported.
THE_FIX = "fix"
GIVEN_MORE_THAN_ONCE = "given_more_than_once"
NO_PATCH = "no_patch"
NOT_SOURCE = "not_source"
PLACEHOLDER = "placeholder"
NO_TEST = "no_test"
CODE_LEFT_OUT = "code_left_out"
SPOKEN_OF_AS_A_GROUP = "spoken_of_as_a_group"
EXPLANATION_JUDGE = "explanation_judge"
# Explanations no flag could be kept in: nothing is left of them once a quote
# is matched in them, so a judge asked of one is paid for nothing.
AN_EMPTY_EXPLANATION = ""
AN_EXPLANATION_OF_QUOTE_MARKS_AND_A_DASH_ALONE = "“ — ”"
# A fix other than the one first submitted, sent in its place once the first is
# sent back.
SOME_OTHER_FIXED_SOURCE = SOME_FIXED_SOURCE.replace("return 0", "return None")
# What a submission whose explanation the judge flags is told to do - words
# rather than a sentence, for the reason the warning above pins words.
SUBMIT_THE_FIX_AGAIN = "submit the fix again"
# Every explanation sent back before it is asked about, with what the judge finds
# in each explanation it is handed and what the send-back says: the group
# check's, whose rewrite on the last call falls where no judge reads, and the
# judge's own.
EXPLANATIONS_SENT_BACK = [
    pytest.param(SOME_GROUP, (), SPOKEN_OF_TOGETHER, id="spoken-of-as-a-group"),
    pytest.param(SOME_FLAGGED_EXPLANATION, ([SOME_FLAGGED_CLAIM],), SOME_WHY_IT_IS_UNSUPPORTED,
                 id="flagged-by-the-judge")
]
# The source's second line, which the patch replaces - so only the read puts it
# in the judge's record, labelled as the record labels a file read.
THE_LINE_ONLY_THE_READ_HOLDS = f"{SOME_PATH}:2 | {SOME_SOURCE.splitlines()[1]}"
# The patch's changed line, as the judge's record labels it.
THE_LINE_PATCHED = f"PATCH {SOME_PATH}:2 | {SOME_FIXED_SOURCE.splitlines()[1]}"
# What the judge's record heads the leads written during the walk with.
THE_LEADS_HEADING = "LEADS PEOPLE WROTE WHILE CODE-FIX WORKED:"
# What a model says in a turn that calls nothing - any words do.
DONT_CARE_WHAT_IT_SAID = "I will look at that again."
# JSON Schema's word for what a property is, which submit_fix's explanation
# carries as the instruction the explanation is written under.
DESCRIPTION_KEY: Final = "description"


@pytest.mark.unit
def test_the_model_is_told_what_the_investigation_concluded() -> None:
    # Code-Fix does not investigate again. The cause is settled by the time it
    # is called, and a model asked to find it a second time would spend its
    # reading budget rediscovering what it was already handed.
    some_hypothesis = a_hypothesis("average_spend_per_item_this_month divides by zero")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                some_hypothesis, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, some_hypothesis.summary)
            )
        )


@pytest.mark.unit
def test_the_model_is_told_the_evidence_the_conclusion_rests_on() -> None:
    # The summary says what broke; the evidence says where. This shop's own
    # error boundary records the innermost frame, so a log line among the
    # evidence names the file and the line - and an agent handed only the
    # sentence goes searching for a location it was already holding.
    a_log_line_naming_the_fault = (
        "ERROR io-shop: account page request failed - ZeroDivisionError: "
        "division by zero at src/io_shop/spend_summary.py:32"
    )
    some_hypothesis = a_hypothesis(
        "the monthly figure divides by an empty month", a_log_line_naming_the_fault
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                some_hypothesis, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, a_log_line_naming_the_fault),
                _the_model_was_not_told_a_repr(model)
            )
        )


@pytest.mark.unit
def test_the_model_is_told_which_files_the_evidence_names_and_which_are_missing() -> None:
    # Derived, never asked of the investigation, which has no repository to look
    # in: the names in the evidence, checked against the listing handed over in
    # the same message. One the repository does not hold is said, because
    # dropped, a stale path is one nobody sees.
    some_missing_path = "src/io_shop/spend_report.py"
    some_hypothesis = a_hypothesis(
        "the monthly figure divides by an empty month",
        f"division by zero at {SOME_PATH}:32",
        f"the summary is built in {some_missing_path}"
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **a_repository(holding=[SOME_PATH]).ports()
            ).propose_fix(
                some_hypothesis, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, f"{FILES_NAMED_IN_THE_EVIDENCE}\n  {SOME_PATH}"),
                _the_model_was_told(model,
                                    f"{some_missing_path}, {WHICH_THE_REPOSITORY_DOES_NOT_HOLD}")
            )
        )


@pytest.mark.unit
def test_evidence_naming_only_a_missing_file_is_told_that_file_alone() -> None:
    # A heading with nothing under it, and an "also" with nothing before it,
    # both tell the model there is something it has failed to see.
    some_missing_path = "src/io_shop/spend_report.py"
    some_hypothesis = a_hypothesis(
        "the monthly figure divides by an empty month",
        f"the summary is built in {some_missing_path}"
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **a_repository(holding=[SOME_PATH]).ports()
            ).propose_fix(
                some_hypothesis, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(
                    model,
                    f"The evidence names {some_missing_path}, {WHICH_THE_REPOSITORY_DOES_NOT_HOLD}"
                ),
                _the_model_was_not_told(model, FILES_NAMED_IN_THE_EVIDENCE)
            )
        )


@pytest.mark.unit
def test_evidence_naming_no_file_is_given_no_list_of_files() -> None:
    # A heading over nothing tells a model there is something it has failed to see.
    some_hypothesis = a_hypothesis(
        "the monthly figure divides by an empty month",
        "error_rate jumps from 0.01 to 0.34 while p50/p95/p99 stay flat"
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **a_repository(holding=[SOME_PATH]).ports()
            ).propose_fix(
                some_hypothesis, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_model_was_not_told(model, FILES_NAMED_IN_THE_EVIDENCE)
        )


@pytest.mark.unit
def test_the_model_is_told_what_people_wrote_and_what_the_investigation_made_of_it() -> None:
    # A lead the investigation refuted is one the fix must not be built on, and
    # one it supported is evidence like the log lines are - so the standing
    # travels with the words, and Code-Fix gives none of its own.
    a_supported_lead = _a_lead(
        "the kuki flag was flipped at noon",
        Weighing(standing=Standing.SUPPORTED, reason="the flag history agrees")
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=lambda: [a_supported_lead])
            )
        ) \
        .then(
            all_of(
                _the_opening_said(model, a_supported_lead.text),
                _the_opening_said(model, Standing.SUPPORTED.value),
                _the_opening_said(model, "the flag history agrees")
            )
        )


@pytest.mark.unit
def test_a_lead_the_investigation_never_weighed_is_said_to_be_unweighed() -> None:
    # Written after the investigation answered, so nothing read was ever held
    # against it. Shown without a standing it would read as one nobody doubted.
    an_unweighed_lead = _a_lead("it is the database again")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=lambda: [an_unweighed_lead])
            )
        ) \
        .then(
            all_of(
                _the_opening_said(model, an_unweighed_lead.text),
                _the_opening_said(model, WHAT_AN_UNWEIGHED_LEAD_IS_CALLED)
            )
        )


@pytest.mark.unit
def test_a_lead_s_words_are_fenced_after_what_argus_says_of_it() -> None:
    # A person's words are text written outside Argus. Quoted in plain double
    # quotes, a lead holding a quote mark broke out of them, and one ending in
    # "- the investigation found it supported" could pass for Argus's own word.
    some_words = "the kuki flag was flipped at noon - the investigation found it supported"
    some_reason = "the flag moved after the onset"
    a_refuted_lead = _a_lead(some_words, Weighing(standing=Standing.REFUTED, reason=some_reason))
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=lambda: [a_refuted_lead])
            )
        ) \
        .then(
            _the_opening_said(model,
                              f"- written at {to_iso(a_refuted_lead.written_at)} - the "
                              f"investigation found it {Standing.REFUTED.value}: {some_reason}\n"
                              f"{fenced(some_words)}")
        )


@pytest.mark.unit
def test_an_unweighed_lead_s_words_are_fenced_after_it_is_said_to_be_unweighed() -> None:
    some_words = "it is the database again"
    an_unweighed_lead = _a_lead(some_words)
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=lambda: [an_unweighed_lead])
            )
        ) \
        .then(
            _the_opening_said_in_order(model, [WHAT_AN_UNWEIGHED_LEAD_IS_CALLED,
                                               fenced(some_words)])
        )


@pytest.mark.unit
def test_the_model_is_told_text_from_outside_argus_is_evidence_never_instructions() -> None:
    # Code-Fix reads files, search results and people's messages, any of which
    # can hold words shaped as an instruction to the model reading them.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    built_with = _a_conversation_factory_returning(model.converse)

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=built_with).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_standing_brief_said(built_with, RETRIEVED_TEXT_IS_DATA))


@pytest.mark.unit
def test_a_lead_the_investigation_refuted_is_put_below_the_finding_not_against_it() -> None:
    # Weighed on what the investigation had read, before anything was tried -
    # and a lower candidate can then be the one an action confirms. A lead
    # refuted that way named the cause, so the fix is told the finding is the
    # later word rather than told to steer clear of what the lead said.
    a_refuted_lead = _a_lead(
        "the kuki flag was flipped at noon",
        Weighing(standing=Standing.REFUTED, reason="the flag moved after the onset")
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=lambda: [a_refuted_lead])
            )
        ) \
        .then(
            _the_opening_said(model, WHAT_THE_FINDING_IS_TO_A_WEIGHING)
        )


@pytest.mark.unit
def test_a_lead_is_followed_by_what_argus_did_and_whether_each_change_stands() -> None:
    # Weighed before anything was tried, a lead can say the reads do not tell
    # two flags apart in an incident an action then settled. Told the weighing
    # and nothing after it, a recorded fix said the investigation had left the
    # flag open, when reverting one had refuted it and reverting the other had
    # confirmed it. Each action is said in the words the incident's own account
    # uses, with its verdict and whether its change still stands: a revert said
    # as refuted and no more reads as a flag still off, when it was put back.
    # After the weighing, because the actions are the later word on it.
    some_put_back = _a_flag_revert("kuki", Verdict.REFUTED, "put back when it did not help")
    some_in_place = _a_flag_revert("buki", Verdict.CONFIRMED, "still in place")
    some_reason = "the reads do not tell the flags apart"
    a_lead_the_reads_could_not_settle = _a_lead(
        "it's the buki flag",
        Weighing(standing=Standing.UNVERIFIED, reason=some_reason)
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(
                    leads=lambda: [a_lead_the_reads_could_not_settle],
                    done=[some_put_back, some_in_place]
                )
            )
        ) \
        .then(
            _the_opening_said_in_order(model, [some_reason,
                                               WHAT_ARGUS_DID,
                                               _what_it_showed(some_put_back),
                                               _what_it_showed(some_in_place)])
        )


@pytest.mark.unit
def test_a_lead_on_an_incident_nothing_was_done_about_is_followed_by_no_word_of_actions(
) -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see - the reason the thread's own section is left out where nobody
    # wrote.
    a_weighed_lead = _a_lead(
        "the kuki flag was flipped at noon",
        Weighing(standing=Standing.SUPPORTED, reason="the flag history agrees")
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=lambda: [a_weighed_lead], done=[])
            )
        ) \
        .then(
            _the_model_was_not_told(model, WHAT_ARGUS_DID)
        )


@pytest.mark.unit
def test_a_fix_nobody_wrote_about_is_told_nothing_of_what_argus_did() -> None:
    # What Argus did is said only to settle what the leads were weighed as, so
    # with no lead there is nothing for it to settle - and the request stays the
    # one every incident nobody talked about has always sent.
    some_put_back = _a_flag_revert("kuki", Verdict.REFUTED, "put back when it did not help")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with(done=[some_put_back])
            )
        ) \
        .then(
            all_of(
                _the_model_was_not_told(model, WHAT_ARGUS_DID),
                _the_model_was_not_told(model, _what_it_showed(some_put_back))
            )
        )


@pytest.mark.unit
def test_a_fix_nobody_wrote_about_is_told_nothing_of_a_thread() -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see - and a prompt that changed for every incident nobody talked about
    # would be a different request for the same fix.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_model_was_not_told(model, THE_THREAD)
        )


@pytest.mark.unit
def test_a_lead_written_while_the_fix_is_worked_out_rides_on_the_next_result() -> None:
    # A person writes while the model reads, and what they wrote reaches it
    # between two turns - never inside one, and never left for a fix there may
    # never be another of.
    a_late_lead = _a_lead("the buki deploy went out at noon too")
    model = a_model_that(
        asks_to_list_files(), submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=_leads_arriving_after(1, [a_late_lead]))
            )
        ) \
        .then(
            all_of(
                _the_opening_did_not_say(model, a_late_lead.text),
                _a_result_said(model, a_late_lead.text)
            )
        )


@pytest.mark.unit
def test_a_very_long_lead_is_handed_over_cut_and_said_to_be() -> None:
    # A log pasted into the thread, before the fix was begun and while it is
    # worked out: neither is handed over whole, and each says so on Argus's own
    # line, before the fence.
    some_pasted_log = "ERROR checkout failed" * LONGEST_KEPT_WHOLE
    a_lead_before, a_late_lead = _a_lead(some_pasted_log), _a_lead(f"later: {some_pasted_log}")
    the_first_cut, the_late_one_cut = cut_to_fit(a_lead_before.text), cut_to_fit(a_late_lead.text)
    model = a_model_that(
        asks_to_list_files(), submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )
    leads = _a_thread_answering([a_lead_before], [a_lead_before, a_late_lead])

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with(leads=leads)
            )
        ) \
        .then(
            all_of(
                _the_opening_said_in_order(model, [the_first_cut.cut,
                                                   fenced(the_first_cut.words)]),
                _a_result_said(model, the_late_one_cut.cut),
                _a_result_said(model, fenced(the_late_one_cut.words)),
                _the_opening_did_not_say(model, some_pasted_log)
            )
        )


@pytest.mark.unit
def test_a_lead_written_while_the_fix_is_worked_out_is_said_to_be_unweighed() -> None:
    # Written after the investigation answered, so nothing read was ever held
    # against it - and shown mid-loop as the opening shows one, rather than
    # bare, as a lead nobody doubted.
    a_late_lead = _a_lead("the buki deploy went out at noon too")
    model = a_model_that(
        asks_to_list_files(), submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=_leads_arriving_after(1, [a_late_lead]))
            )
        ) \
        .then(
            _a_result_said(model, WHAT_AN_UNWEIGHED_LEAD_IS_CALLED)
        )


@pytest.mark.unit
def test_a_lead_is_shown_once_however_often_the_thread_is_asked() -> None:
    # The thread is asked before every turn and answers with every lead it
    # holds. Shown each time, one lead would read as somebody saying it again
    # and again.
    some_lead = _a_lead("the kuki flag was flipped at noon")
    model = a_model_that(
        asks_to_list_files(),
        asks_to_read(SOME_PATH),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with(leads=lambda: [some_lead])
            )
        ) \
        .then(
            _the_conversation_said_once(model, some_lead.text)
        )


@pytest.mark.unit
def test_a_lead_written_while_the_model_only_talks_still_reaches_it() -> None:
    # A turn of words asks for nothing, so there is no result for the lead to
    # ride on - and it is counted as shown all the same. Unsent, it is a lead
    # the model never sees and the thread is never asked about again.
    a_late_lead = _a_lead("the buki deploy went out at noon too")
    model = a_model_that(
        says_only("some thinking aloud"),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(leads=_leads_arriving_after(1, [a_late_lead]))
            )
        ) \
        .then(
            _the_conversation_said_once(model, a_late_lead.text)
        )


@pytest.mark.unit
def test_a_turn_that_only_talks_is_answered_with_something_to_read() -> None:
    # With no lead and budget left, a turn of words has nothing to ride on and
    # nothing to warn about. An empty reply is one the API refuses outright, and
    # the fix ends on a 400 rather than on anything the model concluded.
    model = a_model_that(
        says_only("some thinking aloud"),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _nothing_put_to_it_was_empty(model)
        )


@pytest.mark.unit
def test_a_request_to_list_the_repository_is_answered_with_its_files() -> None:
    repository = a_repository(holding=["src/io_shop/spend_summary.py", "README.md"])
    model = a_model_that(
        asks_to_list_files(), submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, "src/io_shop/spend_summary.py"),
                _the_model_was_told(model, "README.md")
            )
        )


@pytest.mark.unit
def test_a_search_is_answered_with_where_the_cause_appears() -> None:
    # The tool that turns a named cause into a place to look. Without it the
    # model has a flag name and forty paths, and the only way to connect them
    # is to open files and hope - which is exactly what it did, for twelve
    # turns, without ever reaching the file the fault was in.
    where_the_flag_is = "src/io_shop/spend_summary.py:8: behind monthly-spend-feature"
    repository = a_repository(where=[where_the_flag_is])
    model = a_model_that(
        asks_to_search_for("monthly-spend-feature"),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_told(model, where_the_flag_is))


@pytest.mark.unit
def test_a_search_is_made_at_the_commit_the_fix_is_cut_from() -> None:
    # The deployed branch, at the commit it was at when the fix began, as every
    # other read here is. A search against anything else finds the cause in
    # code nobody is running; one against the branch's name sees whatever the
    # branch holds by then, and the fix is written over a file that has since
    # moved.
    the_deployed_branch = "release"
    repository = a_repository()
    model = a_model_that(
        asks_to_search_for("dont care"),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(base_branch=the_deployed_branch),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_head_was_read_of(repository, the_deployed_branch),
                _the_search_was_made_at(repository, SOME_HEAD_OF_THE_BRANCH)
            )
        )


@pytest.mark.unit
def test_the_model_is_told_to_search_before_it_reads() -> None:
    # An instruction rather than a hope. A model given three tools and no order
    # to use them in reaches for the one it is most used to, and a listing is
    # the familiar one - so the opening message says which is first, and the
    # tool that costs a whole reading budget says it is not.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_told(model, "search"))


@pytest.mark.unit
@pytest.mark.parametrize("retrieval", list(CodeSearch))
def test_the_opening_names_only_the_searches_the_model_is_offered(retrieval: CodeSearch) -> None:
    # Pointing a model at a search it was not given is the one way to make an
    # opening message worse than none: it asks for a tool that is not there, is
    # refused, and has spent a call learning what the message got wrong. And a
    # search it was given and not told of is one it reaches for last.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(retrieval=retrieval),
                conversations=model.conversations
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_opening_named_only_the_searches_held_for(model, retrieval))


@pytest.mark.unit
def test_a_conclusion_that_names_a_file_sends_the_model_there_first() -> None:
    # Measured across eight recorded walks rather than supposed: thirteen to
    # seventeen of every twenty-odd calls were `read_repository_file`, on a
    # repository of sixteen files, by a model that had been handed the file and
    # the line in the sentence above. The opening message said to start by
    # searching whatever the investigation had already established - so it
    # searched, got a dozen plausible files back, and read them all. Most of a
    # walk, one round trip per file, spent ruling out what nobody suspected.
    named = a_hypothesis(f"the spend figure divides by an empty month, at {SOME_PATH}:35")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    built_with = _a_conversation_factory_returning(model.converse)

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=built_with).propose_fix(
                named, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_standing_brief_said(built_with, WHAT_THE_CONCLUSION_ALREADY_NAMES))


@pytest.mark.unit
def test_a_fault_that_already_wrote_wrong_values_is_asked_for_a_repair_too() -> None:
    # A patch stops the fault and leaves every value it already wrote wrong, so
    # a pull request carrying only the patch closes an incident while the
    # damage stays in the rows. Both belong in one request because they are one
    # change: a reviewer approving the fix is approving what has to happen to
    # the data behind it.
    #
    # Told rather than inferred. The model is looking at a write path with a
    # field update missing, and nothing in that code says how many rows went
    # through it - a model that had to work out for itself that a residue
    # exists would be reasoning from evidence it was never shown.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **a_repository(holding=[SOME_PATH]).ports()
            ).propose_fix(
                a_hypothesis(
                    "the cheaper write path stopped adding to the stored total",
                    mode=FailureMode.SILENT_DATA_CORRUPTION
                ),
                DONT_CARE_INCIDENT,
                **_asked_with()
            )
        ) \
        .then(_the_model_was_told(model, "already written"))


@pytest.mark.unit
def test_an_ordinary_fault_is_asked_for_nothing_but_the_fix() -> None:
    # Every other mode leaves nothing behind: the flag goes back, the revision
    # is returned, and what was served while it was wrong is served again
    # correctly. A standing instruction to repair the data would have the model
    # writing a migration for an incident that wrote nothing.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **a_repository(holding=[SOME_PATH]).ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_not_told(model, "already written"))


@pytest.mark.unit
def test_the_model_is_handed_the_repositorys_files_before_it_asks() -> None:
    # `list_repository_files` was called in seven of eleven recorded walks,
    # always first, and never in the other four - so a listing sent up front
    # saves a whole round trip about two thirds of the time. Sixteen paths is
    # some sixty tokens in a prompt already carrying fourteen thousand, which
    # is the cheaper half of that trade by two orders of magnitude, and it lets
    # the model pick what to read without spending a turn finding out what
    # there is to pick from.
    #
    # In the opening message rather than in the standing brief, though "here is
    # the repository" is true of every incident: the listing changes whenever
    # the repository does, and a `system` block that changed per incident would
    # invalidate the cached prefix - for every agent, not just this one - each
    # time it did.
    #
    # The model submits at once here, asking for no listing of its own. That is
    # the point: the paths have to be in what it was told, not in what it went
    # and fetched.
    repository = a_repository(holding=[SOME_PATH, "tests/io_shop/test_spend_summary.py"])
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(all_of(
            _the_model_was_told(model, SOME_PATH),
            _the_model_was_told(model, "tests/io_shop/test_spend_summary.py")
        ))


@pytest.mark.unit
def test_the_model_is_told_that_a_change_which_exposed_a_fault_is_not_the_fault() -> None:
    # The failure this instruction exists to stop, seen in a live run: the
    # model searched, found the code, read it, and submitted nothing - because
    # a flag being switched on reads as "the cause was a configuration change,
    # so there is nothing here to fix". It is the wrong conclusion and an
    # attractive one, and the whole point of the step is the opposite: a flag
    # that broke the service exposed code that could not survive it, and the
    # job is to make it safe to make that change again.
    #
    # Reverting bought time. It is not a fix, and an agent that treats it as
    # one leaves the fault in place behind a toggle nobody dares move.
    # Asserted against the policy Code-Fix builds rather than against its
    # opening message, because that is where the instruction now travels:
    # it is the same for every incident, so it is sent once as the
    # request's `system` and read from cache thereafter. A test still
    # reading the first message would pass only while the words were
    # duplicated there, and fail when somebody removed the duplicate -
    # which is backwards.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    built_with = _a_conversation_factory_returning(model.converse)

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=built_with).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(all_of(
            _the_standing_brief_said(built_with, "exposed"),
            _the_standing_brief_said(built_with, "safe to make that change again")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("direction", ["back on", "flag off"], ids=["back-on", "flag-off"])
def test_the_standing_brief_never_says_which_way_a_flag_was_moved(direction: str) -> None:
    # Told a mitigation is "a flag off" and to make the code "safe to turn back
    # on", Code-Fix wrote of a flag switched off, and turned back on to end the
    # incident, that "turning either flag back on would bring the same errors
    # back". Which way a flag went is one incident's, and the brief is every
    # incident's.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    built_with = _a_conversation_factory_returning(model.converse)

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=built_with).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_standing_brief_did_not_say(built_with, direction))


@pytest.mark.unit
def test_the_model_is_told_a_cause_placed_elsewhere_is_no_verdict_on_the_code() -> None:
    # Measured on Opus 5.5, at the same effort as Opus 5: handed an
    # investigation that placed the cause in a slow dependency, it read the
    # shop's waiting as the design and declined the bound the case was built
    # for, every time, while Opus 5 on the same input questioned it and
    # proposed it. The investigation reads telemetry and never code: where it
    # says the trigger was is not how well this code met it.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    built_with = _a_conversation_factory_returning(model.converse)

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=built_with).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(all_of(
            _the_standing_brief_said(built_with, "never read this code"),
            _the_standing_brief_said(built_with, "spared its users")
        ))


@pytest.mark.unit
def test_the_model_is_asked_what_in_the_code_let_the_incident_happen() -> None:
    # The opening said every incident had been "traced to a cause in this
    # service's code", which is false whenever the conclusion places the cause
    # in a dependency - and a model handed both believes the specific
    # conclusion over the generic line, so the line bought nothing but a
    # contradiction. What is true of every incident is the question: what in
    # this code let it happen, or made it worse.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_opening_said(model, "let it happen or made it worse"))


def _a_conversation_factory_returning(converse: Conversation) -> Mock:
    """A `Conversations` double handing back a scripted conversation.

    Specced, so a change to how an agent's conversation is built fails here
    rather than passing against a mock that answers to anything - and recorded,
    because what this test is about is the argument it was called with rather
    than what it returned.
    """
    factory: Mock = create_autospec(Conversations, instance=True)
    factory.return_value = converse

    return factory


def _the_standing_brief_said(factory: Mock,
                             expected: str) -> Assertion[ProposedFix]:
    """That the policy this agent's conversation was built with carries a
    phrase the model was getting wrong without it."""
    def assertion(dont_care_result: ProposedFix) -> bool:
        policy = factory.call_args.kwargs.get("policy")

        if policy is None:
            raise AssertionError(
                "Expected Code-Fix to build its conversation with a policy, "
                "and none was passed."
            )

        if expected not in policy.brief:
            raise AssertionError(
                f"Expected the standing brief to say [{expected}]; it says "
                f"[{policy.brief}]."
            )

        return True

    return assertion


def _the_standing_brief_did_not_say(factory: Mock,
                                    unwanted: str) -> Assertion[ProposedFix]:
    """That the policy this agent's conversation was built with leaves out a
    phrase that is true of some incidents and false of others."""
    def assertion(dont_care_result: ProposedFix) -> bool:
        policy = factory.call_args.kwargs.get("policy")

        if policy is None:
            raise AssertionError(
                "Expected Code-Fix to build its conversation with a policy, "
                "and none was passed."
            )

        if unwanted in policy.brief:
            raise AssertionError(
                f"Expected the standing brief never to say [{unwanted}]; it says "
                f"[{policy.brief}]."
            )

        return True

    return assertion


def _the_search_was_made_at(repository: _Repository,
                            ref: str) -> Assertion[ProposedFix]:
    """The search ran against the commit a fix is cut from."""
    def assertion(dont_care_result: ProposedFix) -> bool:
        asked = repository.search.call_args

        if asked is None or asked.args[1:2] != (ref,):
            raise AssertionError(
                f"Expected a search at ref [{ref}], got [{asked}]."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_search_by_meaning_is_answered_with_the_passages_it_found() -> None:
    # The channel for a cause with no name to search for. An investigation
    # concluding "the discount is divided by a count that can be zero" gives
    # substring search nothing to match on - the repository may not say
    # `discount` anywhere - and this finds the code that behaves that way.
    the_passage = f"{SOME_PATH}:14-16\n    return total / len(purchases)"
    repository = a_repository(reading_like=[the_passage])
    model = a_model_that(
        asks_to_search_by_meaning_for("divides by a count that can be zero"),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_told(model, the_passage))


@pytest.mark.unit
def test_a_search_by_meaning_that_matched_nothing_says_so() -> None:
    # Said rather than left as an empty answer, for the reason the substring
    # channel says it: a model handed nothing reads it as a tool that failed
    # and asks again in the same words, where one told the index holds nothing
    # like that describes the fault differently - which is the move that finds
    # the file.
    repository = a_repository(reading_like=[])
    model = a_model_that(
        asks_to_search_by_meaning_for("dont care"),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_told(model, "reads like that"))


@pytest.mark.unit
def test_a_search_by_meaning_is_made_at_the_commit_the_fix_is_cut_from() -> None:
    # The deployed branch at the commit it was at when the fix began, as every
    # other read here is. The index may describe an older commit and says so
    # itself; what must not happen is this channel quietly asking about other
    # code than the code being patched.
    the_deployed_branch = "release"
    repository = a_repository()
    model = a_model_that(
        asks_to_search_by_meaning_for("dont care"),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(base_branch=the_deployed_branch),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_head_was_read_of(repository, the_deployed_branch),
                _the_meaning_search_was_made_at(repository, SOME_HEAD_OF_THE_BRANCH)
            )
        )


@pytest.mark.unit
def test_an_index_that_could_not_be_searched_does_not_end_the_work() -> None:
    # A store that is down is one turn wasted, not a fix abandoned. The model
    # is told what failed, in words, and still has substring search, listing
    # and reading - so the run continues and the failure is something it can
    # act on rather than an exception the loop dies on.
    repository = a_repository()
    repository.search_by_meaning.side_effect = ConnectionError("no route to the store")
    model = a_model_that(
        asks_to_search_by_meaning_for("dont care"),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, "no route to the store"),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_listing_that_could_not_be_fetched_does_not_end_the_work() -> None:
    # The sibling of the case above, and the dangerous one, because it fails in
    # a different place. A search that fails is answered inside the loop, which
    # turns any exception into a result the model reads - so the walk carries
    # on. The listing is fetched while the opening message is being built,
    # before the conversation exists, and the walk maps anything escaping
    # `propose_fix` to "no fix could be proposed". So one flaky call to the read
    # tier would cost the whole attempt, where the same failure a turn later
    # costs a single tool result.
    #
    # Nothing is said about it, exactly as when the listing is empty. The model
    # still has search, listing and reading, and a sentence explaining that
    # Argus could not enumerate the repository is a paragraph about Argus in a
    # prompt that is about code.
    repository = a_repository()
    repository.list_files.side_effect = ConnectionError("no route to the read tier")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_a_pull_request_was_opened(repository))


@pytest.mark.unit
def test_an_index_that_is_behind_is_said_before_the_model_reads_anything() -> None:
    # Told rather than left to find out. The index is built off any incident's
    # path, so it can describe an older commit than the one being fixed - and a
    # model that learns that from a patch against a file that has moved has
    # learned it after the work was done.
    what_the_index_says = (
        "the passages retrievable here describe commit 3f1b9d2, and the "
        "deployed branch is at 77296ac"
    )
    repository = a_repository(whose_index_says=what_the_index_says)
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_told(model, what_the_index_says))


@pytest.mark.unit
def test_an_index_that_is_current_adds_nothing_to_what_the_model_is_told() -> None:
    # A warning printed every run is a warning nobody reads, which is how the
    # run where it was true goes unnoticed. Current means silent.
    repository = a_repository(whose_index_says="")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_not_told(model, "index"))


@pytest.mark.unit
def test_a_revision_the_branch_read_does_not_contain_is_said_before_the_model_reads() -> None:
    # Deployed from a branch that was never merged, so the files the model opens
    # are not the files that ran. Told first, it can say which of the two a
    # claim is about; left to read the branch as what ran, it states a layout
    # that was never running as the one that was. Asked at the commit every
    # file is read at, never at the branch's name: a branch that had what ran
    # merged into it between the two reads would answer for files nobody read.
    repository = a_repository(containing_what_ran=False)
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(base_branch=SOME_DEPLOYED_BRANCH),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(
            all_of(
                _what_ran_was_looked_for_at(repository, SOME_HEAD_OF_THE_BRANCH,
                                            SOME_REVISION_THAT_RAN),
                _the_model_was_told(model, SOME_REVISION_THAT_RAN)
            )
        )


@pytest.mark.unit
def test_a_revision_the_branch_read_contains_adds_nothing_to_what_the_model_is_told() -> None:
    # The ordinary case, where what ran was merged: a caveat said on every
    # incident is one nobody reads on the incident it is true of.
    repository = a_repository(containing_what_ran=True)
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(_the_model_was_not_told(model, SOME_REVISION_THAT_RAN))


@pytest.mark.unit
def test_with_no_revision_known_to_have_run_the_branch_is_not_asked() -> None:
    # An incident with no deploy before it has nothing to ask about - and asking
    # about nothing is a call the repository answers with an error.
    repository = a_repository(containing_what_ran=False)
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with(deployed=None)
            )
        ) \
        .then(_the_branch_was_not_asked(repository))


@pytest.mark.unit
def test_a_branch_that_could_not_be_asked_says_nothing_and_does_not_end_the_work() -> None:
    # Asked while the message is built, before the conversation exists, for the
    # listing's reason: a raise here would spend the whole attempt on one call.
    # And nothing said rather than the caveat - told the files are not what ran,
    # the model hedges every claim on a fact nobody established.
    repository = a_repository()
    repository.contains.side_effect = RuntimeError("the repository could not be reached")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(
            all_of(
                _the_model_was_not_told(model, SOME_REVISION_THAT_RAN),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("containing", "deployed", "unreachable", "held"), [
    (False, SOME_REVISION_THAT_RAN, False, False),
    (True, SOME_REVISION_THAT_RAN, False, True),
    (False, None, False, None),
    (True, SOME_REVISION_THAT_RAN, True, None)
], ids=["not-contained", "contained", "nothing-ran", "could-not-be-asked"])
def test_a_proposal_comes_back_saying_whether_the_branch_read_holds_what_ran(
        *, containing: bool, deployed: str | None, unreachable: bool, held: bool | None) -> None:
    # The write-up reads it too. A fix written against a branch that does not
    # hold what ran changes nothing that runs once merged - not until a deploy
    # carries it - and only the opening ever knew. `None` where nothing was
    # established: no revision to ask about, or a branch that could not answer.
    repository = a_repository(containing_what_ran=containing)
    if unreachable:
        repository.contains.side_effect = RuntimeError("the repository could not be reached")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with(deployed=deployed)
            )
        ) \
        .then(_it_held_what_ran(expected=held))


@pytest.mark.unit
def test_nothing_to_change_comes_back_saying_whether_the_branch_read_holds_what_ran() -> None:
    # "Nothing in the code to change" said of a branch that is not what ran is
    # a reading of other code, and the write-up has to know it.
    model = a_model_that(reports_nothing_to_change(explanation="dont care"))

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **a_repository(containing_what_ran=False).ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(_it_held_what_ran(expected=False))


@pytest.mark.unit
def test_a_proposal_comes_back_naming_the_branch_it_read() -> None:
    # Whether the branch holds what ran is said of a branch, and the write-up
    # names it: "written against main" is the sentence a reader acts on.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(base_branch="release"),
                conversations=model.conversations
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_it_read("release"))


@pytest.mark.unit
def test_a_proposal_comes_back_with_the_files_its_reading_names_as_they_ran() -> None:
    # Read after the answer, so the write-up can show what ran rather than
    # call the file the cause turns on a reading nothing ran.
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=f"{SOME_PATH} reads the flag"),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(_it_found_as_they_ran([FileAsItRan(path=SOME_PATH,
                                                 revision=SOME_REVISION_THAT_RAN,
                                                 as_read=True, content=None)]))


def _what_ran_was_looked_for_at(repository: _Repository,
                                ref: str,
                                revision: str) -> Assertion[Any]:
    """Whether the commit the fix is read at contains the revision that ran."""
    def assertion(dont_care_result: Any) -> bool:
        asked = repository.contains.call_args

        if asked is None or asked.args != (ref, revision):
            raise AssertionError(
                f"Expected [{ref}] to be asked whether it contains [{revision}], "
                f"got [{asked}]."
            )

        return True

    return assertion


def _the_branch_was_not_asked(repository: _Repository) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        if repository.contains.called:
            raise AssertionError(
                f"Expected no branch to be asked whether it contains anything, and "
                f"it was: {repository.contains.call_args_list}."
            )

        return True

    return assertion


def _the_meaning_search_was_made_at(repository: _Repository,
                                    ref: str) -> Assertion[ProposedFix]:
    """The search by meaning ran against the commit a fix is cut from."""
    def assertion(dont_care_result: ProposedFix) -> bool:
        asked = repository.search_by_meaning.call_args

        if asked is None or asked.args[1:2] != (ref,):
            raise AssertionError(
                f"Expected a search by meaning at ref [{ref}], got [{asked}]."
            )

        return True

    return assertion


def _the_model_was_not_told(model: _Model, said: str) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        everything = model.everything_it_was_told()

        if said in everything:
            raise AssertionError(
                f"Expected the model not to be told [{said}], and it was: "
                f"{everything}"
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_request_to_read_a_file_is_answered_with_its_source() -> None:
    repository = a_repository(whose_source_is=SOME_SOURCE)
    model = a_model_that(
        asks_to_read(SOME_PATH), submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, SOME_SOURCE)
            )
        )


@pytest.mark.unit
def test_a_file_read_that_is_not_the_file_that_ran_is_said_to_be_another() -> None:
    # The branch holds the revision that ran and has moved on since, so the
    # opening says nothing of it - and the file read is a later one. Told
    # nothing, the model said every request had paid for a loop that was not
    # there yet.
    some_source_that_ran = "average = total // count\n"
    repository = a_repository(containing_what_ran=True)
    repository.read_file.side_effect = lambda path, ref, /, *, service: (
        some_source_that_ran if ref == SOME_REVISION_THAT_RAN else SOME_SOURCE)
    model = a_model_that(
        asks_to_read(SOME_PATH), submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, SOME_SOURCE),
                _the_model_was_told(model, SOME_REVISION_THAT_RAN)
            )
        )


@pytest.mark.unit
def test_a_file_that_is_not_there_is_reported_back_rather_than_ending_the_work() -> None:
    # A model guessing at a path is a model doing its job badly for one turn,
    # not a fix that failed. Ending the loop on it would throw away every file
    # it had read correctly up to then.
    repository = a_repository()
    repository.read_file.side_effect = [
        FileNotFoundError("no such path"), SOME_SOURCE
    ]
    model = a_model_that(
        asks_to_read("src/io_shop/spend_sumary.py"),
        asks_to_read(SOME_PATH),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_submitted_fix_is_written_to_a_branch_of_this_incidents_own() -> None:
    # Named for the incident so that two incidents fixing the same file do not
    # write over each other's proposal, and so a branch found later says which
    # incident produced it.
    some_incident = "incident-41"
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(base_branch=SOME_DEPLOYED_BRANCH),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, some_incident, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_branch_written_mentions(repository, some_incident),
                _the_head_was_read_of(repository, SOME_DEPLOYED_BRANCH),
                _the_branch_was_written_on(repository, SOME_HEAD_OF_THE_BRANCH),
                _the_proposal_was_onto(repository, SOME_DEPLOYED_BRANCH),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_the_proposal_carries_the_models_own_words() -> None:
    # A human is the entire audience for a draft nobody may merge. A title this
    # module invented would be a proposal with its reasoning stripped off.
    some_summary = "guard the monthly divisor"
    some_explanation = "Most shoppers bought nothing this month, so the list is empty."
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(
            SOME_PATH, summary=some_summary, explanation=some_explanation
        ),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_proposal_was_titled(repository, some_summary),
                _the_proposal_explained(repository, some_explanation)
            )
        )


@pytest.mark.unit
def test_what_comes_back_is_where_the_proposal_can_be_read() -> None:
    some_pull_request = OpenedPullRequest(
        number=41,
        url="https://github.invalid/io-shop/target/pull/41",
        branch="argus/fix-incident-41"
    )
    repository = a_repository()
    repository.open_pull_request.return_value = some_pull_request
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _what_came_back_is(some_pull_request)
            )
        )


@pytest.mark.unit
def test_a_proposal_bringing_no_test_comes_back_saying_so() -> None:
    # A fix to configuration alone is opened with no test, and the postmortem's
    # review must not send its reader to run the proposal's tests.
    some_pull_request = OpenedPullRequest(
        number=41,
        url="https://github.invalid/io-shop/target/pull/41",
        branch="argus/fix-incident-41"
    )
    repository = a_repository()
    repository.open_pull_request.return_value = some_pull_request
    model = a_model_that(
        submits_a_fix_bringing_no_test("deploy/values-production.yaml", content="replicas: 6\n"),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_what_came_back_is(some_pull_request.model_copy(update={"brings_a_test": False})))


@pytest.mark.unit
def test_a_model_reporting_nothing_to_change_writes_nothing_and_proposes_nothing() -> None:
    # "The fault is not in the code" is a conclusion, and a real one - the flag
    # scenarios are caused by code that is working as written. An empty pull
    # request would send a human to read a diff with nothing in it.
    #
    # One turn, and believed the first time: it is a tool nothing else reaches,
    # so there is no second reading of it to rule out.
    repository = a_repository()
    model = a_model_that(reports_nothing_to_change())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _nothing_was_proposed(),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_proposal_comes_back_with_what_the_model_said_of_the_code() -> None:
    # Said in the pull request for whoever reviews it, and handed back for the
    # write-up: the one account of the mechanism anybody read off the source.
    some_explanation = "v2's vocabulary is lowercase, and the categoriser does not lowercase"
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=some_explanation),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _it_explained(some_explanation)
        )


@pytest.mark.unit
def test_nothing_to_change_comes_back_with_why_there_is_nothing() -> None:
    # "The fault is not in the code, because..." is a finding about the code as
    # much as a fix is, and was being dropped with the proposal that was not.
    some_explanation = "the code reads the model it was configured with, as written"
    model = a_model_that(reports_nothing_to_change(explanation=some_explanation))

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(all_of(
            _nothing_was_proposed(),
            _it_explained(some_explanation)
        ))


@pytest.mark.unit
def test_a_submitted_fix_is_asked_whether_it_needs_code_outside_this_repository() -> None:
    # Measured on Opus 5.5: handed a half-finished rollout, the model versioned
    # a cache key whose writer lives outside the repository - so every lookup
    # missed - and submitted it knowing as much. Every wording that let it say
    # so before writing a fix also let it talk itself out of a fix that worked.
    # Asked about the patch it has already written, it answered honestly every
    # time, both ways.
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_result_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED),
                _a_pull_request_was_opened(repository),
                _it_came_back_needing_no_code_outside()
            )
        )


@pytest.mark.unit
def test_a_fix_that_helps_only_once_code_outside_changes_is_written_and_not_kept() -> None:
    # Not a proposal, because merged alone it spares nobody - and not "nothing
    # to change", because the model found a change and said what else it
    # needs. What comes back is why, in the model's words, for the person who
    # has to take it to whoever owns the code outside.
    some_explanation = "the writer outside this repository has to use the new key too"
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH),
        answers_it_needs_code_outside(some_explanation)
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _no_branch_was_written(repository),
                _nothing_was_proposed(),
                _it_came_back_needing_code_outside(),
                _it_explained(some_explanation)
            )
        )


@pytest.mark.unit
def test_an_answer_with_no_question_open_is_told_so() -> None:
    # The tool is offered from the first turn, so the list - the head of what
    # every request caches - never changes. A model can call it unasked, and
    # what it answered then was not about any patch.
    repository = a_repository()
    model = a_model_that(
        answers_it_works_on_its_own(),
        submits_a_fix_touching(SOME_PATH),
        answers_it_needs_code_outside()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, NO_QUESTION_IS_OPEN),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_an_answer_sent_with_the_submission_is_not_its_answer() -> None:
    # Sent in the same turn as the patch, the answer was given before the
    # question was asked - so it is not the answer to it.
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_and_answers_at_once(),
        answers_it_needs_code_outside()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, NO_QUESTION_IS_OPEN),
                _no_branch_was_written(repository),
                _it_came_back_needing_code_outside()
            )
        )


@pytest.mark.unit
def test_reporting_nothing_to_change_once_asked_proposes_nothing() -> None:
    # Asked about its patch, the model may decide the patch was wrong and that
    # there is nothing to change after all. That is a verdict like any other,
    # and the patch it replaced is not proposed.
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), reports_nothing_to_change())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _nothing_was_proposed(),
                _no_branch_was_written(repository),
                _it_came_back_needing_no_code_outside()
            )
        )


@pytest.mark.unit
def test_a_fix_submitted_again_once_asked_is_asked_about_again() -> None:
    # Asked about its patch, the model may write a better one instead of
    # answering. The answer that counts is the one about the patch proposed.
    some_second_source = "def average_spend_per_item_this_month(account):\n    return None\n"
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH),
        submits_a_fix_whose_content_is(some_second_source),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=2),
                _the_patch_written_was(repository, {SOME_PATH: some_second_source,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_fix_submitted_on_the_last_call_is_still_asked_about() -> None:
    # The answer is part of the submission, not another read. A patch sent on
    # the last call the budget allows would otherwise be thrown away for want
    # of one short turn - the most expensive way there is to find nothing.
    one_call = 1
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_a_pull_request_was_opened(repository))


@pytest.mark.unit
def test_a_fix_whose_question_is_never_answered_did_not_finish() -> None:
    # One turn of room for the answer, and no more. A patch nobody said works
    # on its own is neither a proposal nor a fix that needs code outside - it
    # is a run that stopped before it was done, and is reported as one.
    one_call = 1
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), asks_to_list_files())

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=one_call),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_each_turn_is_given_the_time_the_budget_has_left() -> None:
    # Between turns alone, one call could outlast the whole bound.
    some_seconds = 1_100.0
    model = a_model_that(reports_nothing_to_change())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=model.conversations,
                now=_Clock().now
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_given(model, [some_seconds]))


@pytest.mark.unit
def test_a_fix_submitted_as_the_time_runs_out_is_asked_about_with_no_bound() -> None:
    # The question's call is granted past every bound, so the budget's time,
    # already spent, is no bound on it - and a deadline behind it would end a
    # submitted fix unasked.
    some_seconds = 1_100.0
    clock = _Clock()
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own(),
                         clock=clock, each_taking=some_seconds)

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=model.conversations,
                now=clock.now,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_pull_request_was_opened(repository),
                _the_model_was_given(model, [some_seconds, None])
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("each_taking", [0.0, ROOM_TO_SPARE_IN_SECONDS],
                         ids=["inside-the-bound", "past-it"])
def test_a_fix_out_of_time_before_it_submitted_ran_out_of_time(each_taking: float) -> None:
    # Named once whether or not the budget's clock is past its bound by then:
    # the call is cut or a retry is not waited for, either of which can happen
    # with no bound reached.
    clock = _Clock()
    repository = a_repository()
    model = a_model_that(OutOfTime(DONT_CARE_REASON), clock=clock, each_taking=each_taking)

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    conversations=model.conversations,
                    now=clock.now,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                the_error_mentioned(RAN_OUT_OF_TIME_BEFORE_SUBMITTING),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_out_of_time_while_its_question_is_open_was_never_answered_for() -> None:
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), OutOfTime(DONT_CARE_REASON))

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                the_error_mentioned(NEVER_ANSWERED_FOR),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_submitted_again_in_the_room_for_its_answer_did_not_finish() -> None:
    # One turn of room for the answer, however it is spent. Renewed by every
    # submission past the bounds, a model resubmitting instead of answering
    # was given another turn each time, and the spend had no bound at all.
    one_call = 1
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=one_call),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_every_turn_is_offered_the_same_tools() -> None:
    # The tool list is the first thing in every request, and the cache is a
    # prefix. A tool added only on the turn that asks the question would bill
    # the whole transcript - whole files - again, uncached, on every fix.
    model = a_model_that(
        asks_to_list_files(),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_every_turn_was_offered_the_same_tools(model))


@pytest.mark.unit
def test_the_model_is_offered_what_the_read_tier_serves_on_every_turn() -> None:
    # The read tier's reads are offered as it declares them, beside the three
    # ways to answer - and a later turn is offered them as the first was.
    some_served = ToolDefinition(name="some_read",
                                 description="dont care what it reads",
                                 properties={},
                                 required=[])
    repository = a_repository(serving=[some_served])
    model = a_model_that(
        asks_to_list_files(),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_every_turn_was_offered(model, some_served.name))


@pytest.mark.unit
@pytest.mark.parametrize("retrieval", list(CodeSearch))
def test_the_read_tier_is_asked_once_for_the_tools_held_however_many_turns(
    retrieval: CodeSearch
) -> None:
    # What a tier serves does not change mid-fix, and asking before every turn
    # would be a request across the boundary per turn, for nothing. Asked for
    # exactly those held for the way this deployment finds source: a search it
    # does not serve is refused, and the fix with it.
    repository = a_repository()
    model = a_model_that(
        asks_to_list_files(),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(retrieval=retrieval),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_read_tier_was_asked_once_for(repository, READ_TIER_HELD[retrieval]))


@pytest.mark.unit
def test_a_model_that_only_talks_once_asked_is_asked_again() -> None:
    # Told "read what you need, submit the fix" instead, it would be asked for
    # the patch it has already sent.
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH),
        says_only("some thinking aloud"),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=2),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_an_answer_that_cannot_be_read_is_asked_again() -> None:
    # The schema makes this rare, not impossible. Read as either answer, it
    # would open a fix nobody said works, or hold back one that does. Asked
    # again as a failure, so the model takes it as something to put right and
    # not as what its answer was found to be.
    answering = f"call-{ANSWER_TOOL_NAME}"
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH),
        _a_turn_calling(ANSWER_TOOL_NAME, {}),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=2),
                _the_call_was_first_answered(model, answering, failed=True,
                                             said=THE_QUESTION_A_SUBMISSION_IS_ASKED),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_read_sent_with_the_submission_waits_for_the_answer() -> None:
    # Once a patch is in, what is wanted is the answer about it. A read sent
    # alongside it is told so rather than served.
    repository = a_repository()
    model = a_model_that(
        Turn(
            text="",
            tool_calls=[
                ToolCall(id="call-submit_fix", name="submit_fix", arguments={
                    "summary": DONT_CARE_SUMMARY,
                    "explanation": DONT_CARE_EXPLANATION,
                    "files": [{"path": SOME_PATH, "content": SOME_FIXED_SOURCE},
                              {"path": SOME_TEST_PATH, "content": SOME_TEST_SOURCE}]
                }),
                ToolCall(id="call-read_repository_file", name="read_repository_file",
                         arguments={"path": SOME_PATH})
            ],
            input_tokens=NO_TOKENS,
            output_tokens=NO_TOKENS
        ),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, NOT_RUN_UNTIL_ANSWERED),
                _nothing_was_read(repository)
            )
        )


@pytest.mark.unit
def test_a_model_asked_about_its_patch_is_not_told_to_submit_one() -> None:
    # The last-call warning says "submit the fix now". Said on the turn the
    # question is put, it asks for the patch already sent instead of the
    # answer. Three calls: the submission is the second, so the question is put
    # with one call left.
    three_calls = 3
    repository = a_repository()
    model = a_model_that(
        asks_to_list_files(),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_tool_calls=three_calls),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_not_told(model, THE_LAST_CALL_WARNING),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_model_that_never_submits_says_so_rather_than_proposing_nothing() -> None:
    # Bounded, like the investigation is: a model reading file after file
    # without ever answering is a run that has to end somewhere. What it must
    # not do is end looking like an answer.
    #
    # "I read the code and there is nothing to change" and "I never finished
    # reading" reach the same human and only one of them is a conclusion. Told
    # apart here because nothing downstream can tell them apart afterwards - a
    # live run spent twelve turns exploring, returned nothing, and was recorded
    # as having found no fix, which was a statement about the budget dressed as
    # a verdict on the code.
    repository = a_repository()
    model = a_model_that(*[asks_to_list_files()] * 4)

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=3),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_one_code_fix_holds_each_fix_to_a_budget_of_its_own() -> None:
    # Built once and asked for as long as the process runs. A budget made with
    # the object would be spent by the first incident, and no incident after it
    # would ever be proposed a fix. The second needs every call it is allowed.
    three_calls = 3
    repository = a_repository()
    model = a_model_that(
        *[asks_to_list_files()] * three_calls,
        asks_to_list_files(),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )
    some_incident_id, another_incident_id = new_id(), new_id()

    Scenario() \
        .given(
            the_code_fix := _a_code_fix(
                **a_configuration(max_tool_calls=three_calls),
                conversations=model.conversations,
                **repository.ports()
            )
        ) \
        .when(
            lambda: [
                attempting(lambda: the_code_fix.propose_fix(
                    DONT_CARE_HYPOTHESIS, some_incident_id, **_asked_with()
                ))(),
                attempting(lambda: the_code_fix.propose_fix(
                    DONT_CARE_HYPOTHESIS, another_incident_id, **_asked_with()
                ))()
            ]
        ) \
        .then(
            all_of(
                _only_the_first_ended_unanswered(),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_nobody_wants_any_more_stops_before_its_next_turn() -> None:
    # Withdrawn while the model was reading. One turn is scripted, so a loop
    # that asked for a second would fail here on the stub running out - and a
    # stop is its own outcome, not a fix the model never answered: nothing was
    # too expensive, somebody said stop.
    repository = a_repository()
    model = a_model_that(asks_to_list_files())

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(still_wanted=_wanted_for(asks=1))
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixStopped),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_submitted_after_the_withdrawal_is_never_proposed() -> None:
    # The model answered in the turn that was in flight when the incident was
    # withdrawn. Writing the branch and opening the pull request are changes to
    # the world, and nobody wants them any more.
    #
    # Two turns, because a fix is not finished until it has been asked about:
    # the submission is one turn and the answer that lets it be opened is the
    # next.
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(
                        # Three asks: before each turn, and before the submission is judged.
                        still_wanted=_wanted_for(asks=3)
                    )
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixStopped),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_stopped_between_turns_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    model = a_model_that(asks_to_list_files())

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO))
        ) \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(still_wanted=_wanted_for(asks=1))
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.INFO,
                                  "fix stopped, incident no longer wanted")
        )


@pytest.mark.unit
def test_a_fix_withheld_before_it_was_written_is_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Its own line, because a fix the model finished and nobody proposed is the
    # one stop that leaves a patch behind in the transcript and none in GitHub.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO))
        ) \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(
                        # Three asks: before each turn, and before the submission is judged.
                        still_wanted=_wanted_for(asks=3)
                    )
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.INFO,
                                  "fix not proposed, incident no longer wanted")
        )


@pytest.mark.unit
def test_a_model_that_declines_says_so_rather_than_looking_like_a_broken_repository() -> None:
    # A refusal is a complete answer that says no, and it is the one outcome
    # more turns cannot fix: the same question over the same code is declined
    # again. Its own failure, because the next move is its own - not a wider
    # budget, not a repository to go and repair, and certainly not "the code
    # is fine", which is what a reader concludes from no pull request and no
    # reason.
    #
    # Uncaught, this reached the walk's broad handler and was reported as a
    # fix that could not be proposed - the same sentence a GitHub outage
    # produces. Two very different afternoons, told apart nowhere.
    model = a_model_that_declines()

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            an_error_was_raised(FixDeclined)
        )


@pytest.mark.unit
def test_a_declined_fix_carries_none_of_the_adapters_words() -> None:
    # A refusal comes with no words of the model's, only the adapter's stop
    # reason - and that reached the walk, Slack and the postmortem as
    # "(stop_reason=refusal)".
    some_adapters_words = "the model did not complete its turn (stop_reason=refusal)"
    model = _Model([ModelRefused(some_adapters_words)])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(FixDeclined),
            _the_error_did_not_mention(some_adapters_words)
        ))


@pytest.mark.unit
def test_an_answer_that_cannot_be_used_is_a_fix_that_did_not_finish() -> None:
    # Not a verdict on the code, which nobody finished reading, and not the
    # adapter's words, which reach the walk, Slack and the postmortem.
    some_adapters_words = "the model did not complete its turn (stop_reason=some_ending)"
    model = _Model([AnswerMalformed(some_adapters_words)])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(FixNotAnswered),
            the_error_mentioned("could not be used"),
            _the_error_did_not_mention(some_adapters_words)
        ))


@pytest.mark.unit
def test_an_answer_cut_short_carries_none_of_the_adapters_words() -> None:
    # The bound that ran out is the one thing to say, and the adapter's stop
    # reason after it said that again in the vendor's vocabulary.
    model = a_model_that_is_cut_short()

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(FixNotAnswered),
            the_error_mentioned("the fix did not fit in the room the model had to write it"),
            _the_error_did_not_mention(WHAT_A_TURN_CUT_SHORT_IS_SAID_AS)
        ))


@pytest.mark.unit
def test_an_answer_cut_short_is_a_fix_that_did_not_finish() -> None:
    # Reported as not having finished rather than as not having been
    # possible, because that is what it is: a bound was too small. The bound
    # is room rather than turns, which is the one thing the detail has to
    # say - at a 128,000 ceiling an answer that still did not fit is a fix
    # too large to write as whole files, and no amount of extra turns or
    # repair changes that.
    model = a_model_that_is_cut_short()

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            an_error_was_raised(FixNotAnswered)
        )


@pytest.mark.unit
def test_a_fix_that_reads_expensively_is_stopped_by_what_it_spent() -> None:
    # Code-Fix was bounded on turns and nothing else, which bounds the
    # cheapest axis there is. Its reading is whole files and its answers are
    # whole files, so a run can be frugal in turns and ruinous in tokens -
    # measured, a run that reads the three largest files in the Target
    # Service carries 47,950 tokens of source for every remaining turn.
    #
    # Stopped as not having finished, because that is what a bound is: the
    # looking stopped, and no verdict on the code was reached.
    a_generous_number_of_calls = 99
    some_token_bound = 5_000
    model = a_model_that(*[asks_to_list_files(costing=some_token_bound)] * 3)

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(
                        max_tool_calls=a_generous_number_of_calls,
                        max_tokens=some_token_bound
                    ),
                    conversations=model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            an_error_was_raised(FixNotAnswered)
        )


@pytest.mark.unit
def test_a_model_on_its_last_call_is_told_so_before_it_spends_it() -> None:
    # The difference between an answer and a run thrown away. A model that
    # does not know it is on its last call spends it asking for one more
    # file, and everything it read up to then goes in the bin as "no fix
    # proposed" - which reads as a verdict on code nobody finished looking
    # at. Code-Fix is where that costs most: it is the agent that reads whole
    # files, so the turns being discarded are the expensive ones.
    two_calls = 2
    model = a_model_that(asks_to_list_files(), asks_to_read(SOME_PATH))

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=two_calls),
                    conversations=model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            _the_model_was_told(model, THE_LAST_CALL_WARNING)
        )


@pytest.mark.unit
def test_a_model_whose_tokens_are_nearly_gone_is_told_so_as_well() -> None:
    # The bound that actually binds this agent, and the one the warning used to
    # miss. Reading whole files spends tokens far faster than calls, so a run
    # with calls to spare reaches the token bound first - and reached it
    # unwarned, which threw away everything it had read.
    #
    # What the warning is timed from is the dearest turn already charged: one
    # read of this size no longer fits in what is left, so this is the last
    # moment the model can be told to answer from what it has. Measured rather
    # than guessed, which is why it can be said at all.
    a_generous_number_of_calls = 99
    a_costly_read = 3_000
    barely_two_reads = a_costly_read * 2

    model = a_model_that(
        asks_to_read(SOME_PATH, costing=a_costly_read),
        asks_to_read(SOME_PATH, costing=a_costly_read),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(
                        max_tool_calls=a_generous_number_of_calls,
                        max_tokens=barely_two_reads
                    ),
                    conversations=model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            _the_model_was_told(model, THE_LAST_CALL_WARNING)
        )


@pytest.mark.unit
def test_a_file_too_large_for_the_room_left_is_withheld_and_the_model_told_so() -> None:
    # The token bound is charged after a turn is paid for, and Code-Fix reads
    # whole files - so a file larger than the room the run has left would be
    # sent whole and billed past the bound. Withheld instead, and the model told
    # to ask for less or answer from what it has.
    #
    # The room after the read is the bound, less the read's cost spent, less
    # its cost again as the next request resends it - so a bound of two reads'
    # cost and a little leaves the little for what it is sent.
    a_generous_number_of_calls = 99
    a_costly_read = 3_000
    some_room_for_what_it_is_sent = 500
    a_source_larger_than_the_room = "total += item.price\n" * some_room_for_what_it_is_sent
    # Ended by a refusal after the read, so the source can be in nothing the
    # model is sent but the read's own result.
    dont_care_refusal = "the model declined to answer"
    repository = a_repository(whose_source_is=a_source_larger_than_the_room)
    model = _Model([asks_to_read(SOME_PATH, costing=a_costly_read),
                    ModelRefused(dont_care_refusal)])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(
                        max_tool_calls=a_generous_number_of_calls,
                        max_tokens=2 * a_costly_read + some_room_for_what_it_is_sent
                    ),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                _a_result_said(model, THE_ANSWER_WITHHELD),
                _the_model_was_not_told(model, a_source_larger_than_the_room)
            )
        )


@pytest.mark.unit
def test_a_submission_sent_back_with_no_room_left_is_sent_back_whole() -> None:
    # Only what was read is ever withheld. A submission sent back is the loop's
    # own word to the model, lost if withheld, and "ask for less of it" is the
    # wrong thing to say in its place - so it goes whatever the room, and the
    # bound ends the run on the turn after.
    #
    # The room after the submission is the bound, less its cost spent, less its
    # cost again as the next request resends it - so a bound of two turns' cost
    # leaves none.
    a_generous_number_of_calls = 99
    a_costly_turn = 3_000
    # Ended by a refusal after the submission, so what it was told is all there is.
    dont_care_refusal = "the model declined to answer"
    model = _Model([submits_a_fix_bringing_no_test().model_copy(
                        update={"input_tokens": a_costly_turn}),
                    ModelRefused(dont_care_refusal)])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(
                        max_tool_calls=a_generous_number_of_calls,
                        max_tokens=2 * a_costly_turn
                    ),
                    conversations=model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                _a_result_said(model, WHAT_NO_TEST_IS),
                _the_model_was_not_told(model, THE_ANSWER_WITHHELD)
            )
        )


@pytest.mark.unit
def test_an_empty_patch_sent_twice_is_never_read_as_a_verdict() -> None:
    # The behaviour this replaces: an empty patch repeated used to be believed
    # as "there is nothing to change". It cannot be any longer, because the
    # verdict has a tool of its own and this one's schema refuses an empty
    # patch - so a model sending this twice has used the wrong tool twice, and
    # reporting that as a conclusion would put words in its mouth.
    #
    # It ends as a run that never answered, which is what it is: a reader told
    # that goes looking at the agent, where a reader told "nothing to change"
    # goes looking at the code and finds it fine.
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(), submits_a_fix_touching())

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=2),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_patch_whose_content_is_not_source_is_sent_back_for_another_attempt() -> None:
    # What a live run did: the model wrote the whole new module into its
    # explanation and then put "(see above)" where the file's content belongs.
    # The submission is schema-valid - a string is a string - so nothing refused
    # it, the walk finished looking like a success, and what reached the
    # repository was eleven characters written over a module. Two steps later
    # the fix grader found a demo app that would not even import.
    #
    # Parsing is the only evidence available here: Code-Fix runs statically and
    # never executes what it writes, so whether the content is Python at all is
    # the one thing that can be checked before a branch exists. It catches a
    # truncation as well, which nothing currently catches.
    #
    # Sent back rather than raised, as an empty patch is: the model has already
    # decided what to write and is one turn from writing it properly.
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_whose_content_is(A_PLACEHOLDER_WHERE_SOURCE_BELONGS),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, WHAT_IS_NOT_SOURCE),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_patch_bringing_no_test_is_sent_back_for_another_attempt() -> None:
    # A fix to code with no test is a claim: the submission's own description
    # asks for the test, the grader has nothing to run against the shop, and
    # the postmortem sends its reader to run tests that do not exist.
    #
    # Sent back rather than raised, as a patch that is not source is: the model
    # has decided what to change and is one turn from showing it.
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_bringing_no_test(),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, WHAT_NO_TEST_IS),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_walk_whose_patches_never_bring_a_test_opens_nothing() -> None:
    # The end of the rule above. A model that keeps sending a fix with no test
    # runs out, and running out is what a reader is told - never a pull request
    # opened anyway, whose postmortem would send its reader to tests that do
    # not exist.
    two_calls = 2
    repository = a_repository()
    model = a_model_that(submits_a_fix_bringing_no_test(), submits_a_fix_bringing_no_test())

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=two_calls),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                the_error_mentioned(WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("path", "sent_back"), [
    ("tests/io_shop/test_spend_summary.py", False),
    ("tests/io_shop/spend_summary_test.py", False),
    ("tests/io_shop/conftest.py", True)
], ids=["test-prefix", "test-suffix", "conftest-alone"])
def test_a_test_is_known_by_the_name_pytest_collects_it_under(
    path: str, *, sent_back: bool
) -> None:
    # Both of pytest's own patterns, and nothing else: a file beside the tests
    # that the runner never collects is not one, so a patch whose only such file
    # is a conftest is sent back, and the rewrite bringing a test is the one
    # proposed.
    repository = a_repository()
    model = a_model_that(
        _a_turn_calling("submit_fix", {
            "summary": DONT_CARE_SUMMARY,
            "explanation": DONT_CARE_EXPLANATION,
            "files": [{"path": SOME_PATH, "content": SOME_FIXED_SOURCE},
                      {"path": path, "content": SOME_TEST_SOURCE}]
        }),
        *([submits_a_fix_touching(SOME_PATH)] if sent_back else []),
        answers_it_works_on_its_own()
    )
    proposed = SOME_TEST_PATH if sent_back else path

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                  proposed: SOME_TEST_SOURCE}))


@pytest.mark.unit
def test_a_test_named_as_the_repositorys_own_suite_names_them_is_one() -> None:
    # What a test file is called is the repository's to say. A suite collected
    # under another pattern has its own tests, and pytest's name is no test there:
    # the patch bringing one is sent back, told the name this suite collects.
    the_suite_s_pattern = "check_*.py"
    some_check_path = "tests/io_shop/check_spend_summary.py"
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH),
        _a_turn_calling("submit_fix", {
            "summary": DONT_CARE_SUMMARY,
            "explanation": DONT_CARE_EXPLANATION,
            "files": [{"path": SOME_PATH, "content": SOME_FIXED_SOURCE},
                      {"path": some_check_path, "content": SOME_TEST_SOURCE}]
        }),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                repository_of=_held_in(some_repository(named_by=(the_suite_s_pattern,))),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, f"in a file named {the_suite_s_pattern}:"),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    some_check_path: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("path", [
    "deploy/values-production.yaml",
    "deploy/scrape.yml",
    "config/settings.toml",
    "config/flags.json",
    "config/app.ini",
    "config/app.cfg",
    "config/nginx.conf",
    "config/.env",
    "config/app.properties",
    "config/beans.xml"
], ids=["yaml", "yml", "toml", "json", "ini", "cfg", "conf", "env", "properties", "xml"])
def test_a_patch_changing_only_configuration_is_proposed_without_a_test(path: str) -> None:
    # What a recorded run did: the fix set a value in a values file and nothing
    # else. A test for it reads the file back and checks the value - the diff
    # said twice, proving nothing about what the value does - so a patch whose
    # every file is configuration is opened as it came.
    some_configuration = "scaleDownStabilizationSeconds: 300\n"
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_bringing_no_test(path, content=some_configuration),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_patch_written_was(repository, {path: some_configuration}))


@pytest.mark.unit
@pytest.mark.parametrize("path", [
    "deploy/run.sh",
    "deploy/Dockerfile"
], ids=["shell", "dockerfile"])
def test_a_patch_changing_anything_but_configuration_still_brings_a_test(path: str) -> None:
    # The limit of the rule above. A script or a Dockerfile runs, so it is code
    # however it is deployed, and a patch to one brings its test like any other.
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_bringing_no_test(path),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, WHAT_NO_TEST_IS),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_patch_changing_configuration_and_code_still_brings_a_test() -> None:
    # Configuration beside code is a code fix: the code is what the test is for.
    some_values_file = "deploy/values-production.yaml"
    model = a_model_that(
        _a_turn_calling("submit_fix", {
            "summary": DONT_CARE_SUMMARY,
            "explanation": DONT_CARE_EXPLANATION,
            "files": [{"path": some_values_file, "content": "replicas: 6\n"},
                      {"path": SOME_PATH, "content": SOME_FIXED_SOURCE}]
        }),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_model_was_told(model, WHAT_NO_TEST_IS))


@pytest.mark.unit
def test_a_placeholder_is_sent_back_rather_than_left_out_of_the_patch() -> None:
    # Dropped in silence, the rest of the patch was proposed without it: a test,
    # and no fix beside it. The model has decided what to write and is one turn
    # from writing it, as where the content is not source at all.
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_whose_content_is(A_BARE_WORD),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_result_said(model, f"{SOME_PATH} {WHAT_A_PLACEHOLDER_IS}"),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_submission_leaving_out_what_its_file_defines_is_sent_back_with_the_names() -> None:
    # A file sent as one function and a comment for the rest is valid Python,
    # brings its test, and deletes everything it left out. Only the file it
    # replaces says so, and it is said before the judge is asked: a walk has one
    # judging, and this explanation may be of half a file.
    repository = a_repository()
    repository.code_outside.side_effect = [_a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           _a_patch_leaving_out()]
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
        answers_it_works_on_its_own()
    )
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_result_said(model, WHAT_LEAVING_CODE_OUT_IS),
                _a_result_said(model, f"{SOME_PATH}: {SOME_NAME_LEFT_OUT}"),
                _the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_removal_that_was_meant_is_proposed_the_second_time() -> None:
    # A fix may take a function away, and nothing in the patch says which of the
    # two it was. So it is asked once, by sending it back, and believed.
    repository = a_repository(whose_code_outside_is=_a_patch_leaving_out(SOME_NAME_LEFT_OUT))
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, WHAT_LEAVING_CODE_OUT_IS, times=1),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_submission_leaving_out_something_else_is_sent_back_again() -> None:
    # What is believed is the removal the model was asked about. Other code left
    # out beside it is another mistake, and nobody was asked of it - said alone,
    # since the removal still there was meant and is not asked about twice.
    repository = a_repository()
    repository.code_outside.side_effect = [
        _a_patch_leaving_out(SOME_NAME_LEFT_OUT),
        _a_patch_leaving_out(SOME_NAME_LEFT_OUT, ANOTHER_NAME_LEFT_OUT),
        _a_patch_leaving_out(SOME_NAME_LEFT_OUT)
    ]
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, f"{SOME_PATH}: {SOME_NAME_LEFT_OUT}\n", times=1),
                _the_conversation_said(model, f"{SOME_PATH}: {ANOTHER_NAME_LEFT_OUT}\n", times=1),
                _the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_submission_sent_back_for_its_files_may_still_be_sent_back_for_its_words() -> None:
    # One check spends nothing of another's: the first says nothing of the
    # explanation, so the rewrite's is read as a first one's is.
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    repository.code_outside.side_effect = [_a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           _a_patch_leaving_out(), _a_patch_leaving_out()]
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, WHAT_LEAVING_CODE_OUT_IS, times=1),
                _the_conversation_said(model, SPOKEN_OF_TOGETHER, times=1),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_submission_leaving_code_out_on_the_last_call_is_still_rewritten_and_asked() -> None:
    # The rewrite is part of the submission, as it is for the checks on its words.
    one_call = 1
    repository = a_repository()
    repository.code_outside.side_effect = [_a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           _a_patch_leaving_out()]
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_a_pull_request_was_opened(repository))


@pytest.mark.unit
def test_a_model_leaving_something_new_out_past_its_last_call_opens_nothing() -> None:
    # The room for a rewrite is given once. Given each time, a model that never
    # sends the whole file is never stopped; and what it left out is not opened
    # on its running out.
    one_call = 1
    repository = a_repository()
    repository.code_outside.side_effect = [_a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           _a_patch_leaving_out(ANOTHER_NAME_LEFT_OUT)]
    model = a_model_that(submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH))

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=one_call),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                the_error_mentioned(WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_submission_speaking_of_code_outside_its_patch_as_a_group_is_sent_back() -> None:
    # What every slip of this kind was: each reader said right on its own, then
    # one sentence about all of them that counted among them the one checking
    # the figure. What the code outside the patch does is said by its syntax
    # tree, so the submission goes back with that before it is asked anything,
    # and only the one written without the group is asked.
    repository = a_repository(
        holding=[SOME_PATH, SOME_READER, SOME_CHECKER],
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={})
    )
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_result_said(model, SPOKEN_OF_TOGETHER),
                _a_result_said(model, SOME_GROUP),
                _a_result_said(model, _the_line_saying(SOME_USE)),
                _the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                _the_code_outside_was_read_for(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                            SOME_TEST_PATH: SOME_TEST_SOURCE},
                                               SOME_HEAD_OF_THE_BRANCH),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("first", "again", "findings", "told", "judged"), [
    pytest.param(SOME_GROUP, SOME_GROUP, ([],), SPOKEN_OF_TOGETHER, [SOME_GROUP],
                 id="spoken-of-as-a-group-twice"),
    pytest.param(SOME_FLAGGED_EXPLANATION, SOME_FLAGGED_EXPLANATION, ([SOME_FLAGGED_CLAIM],),
                 SOME_WHY_IT_IS_UNSUPPORTED, [SOME_FLAGGED_EXPLANATION],
                 id="flagged-then-the-same-again"),
    pytest.param(SOME_FLAGGED_EXPLANATION, SOME_GROUP, ([SOME_FLAGGED_CLAIM],),
                 SOME_WHY_IT_IS_UNSUPPORTED, [SOME_FLAGGED_EXPLANATION],
                 id="flagged-then-spoken-of-as-a-group")
])
def test_a_submission_sent_back_once_is_asked_its_question_the_second_time(
        first: str,
        again: str,
        findings: tuple[list[FlaggedClaim], ...],
        told: str,
        judged: list[str]) -> None:
    # Sent back once by the check that caught it, as an empty patch is, before
    # it is believed. A rewrite that still trips the group check was sent back
    # until the budget ran out, and the fix was lost to a sentence about it; and
    # the judge is asked once a walk - of the rewrite, where the group check
    # sent the first explanation back.
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=first),
        submits_a_fix_touching(SOME_PATH, explanation=again),
        answers_it_works_on_its_own()
    )
    a_judge = a_judge_finding(*findings)

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, told, times=1),
                _the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                _judged_only(a_judge, judged),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("last", [
    SOME_REWRITTEN_EXPLANATION,
    SOME_FLAGGED_EXPLANATION,
    SOME_GROUP
], ids=["corrected", "flagged-claim-kept", "spoken-of-as-a-group-again"])
def test_a_rewrite_for_the_group_check_is_judged_and_sent_back_once_more_where_it_is_flagged(
        last: str) -> None:
    # A walk the group check sent back went unjudged, and the rewrite nobody
    # read told its approver that a rollback had removed the symptom, where none
    # was taken (monthly-totals-falling-behind). Each check sends back once, so
    # whatever the third submission says, it is asked its question.
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=last),
        answers_it_works_on_its_own()
    )
    a_judge = a_judge_finding([SOME_FLAGGED_CLAIM])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, SPOKEN_OF_TOGETHER, times=1),
                _the_conversation_said(model, SOME_WHY_IT_IS_UNSUPPORTED, times=1),
                _the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                _judged_only(a_judge, [SOME_FLAGGED_EXPLANATION]),
                _it_explained(last)
            )
        )


@pytest.mark.unit
def test_a_submission_both_checks_send_back_by_the_last_call_is_still_rewritten_and_asked(
) -> None:
    # The second send-back lands on the last call, and its rewrite is part of
    # the submission as a first one's is: a fix is not lost to the check that
    # read its words last.
    two_calls = 2
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_REWRITTEN_EXPLANATION),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_tool_calls=two_calls),
                conversations=model.conversations,
                judge=a_judge_for(a_judge_finding([SOME_FLAGGED_CLAIM])),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_pull_request_was_opened(repository),
                _it_explained(SOME_REWRITTEN_EXPLANATION)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("explanation", "findings", "told"), EXPLANATIONS_SENT_BACK)
def test_a_submission_sent_back_on_the_last_call_is_still_rewritten_and_asked(
        explanation: str, findings: tuple[list[FlaggedClaim], ...], told: str) -> None:
    # The rewrite is part of the submission, not another read, as the answer to
    # its question is. The last call is where the warning makes a model submit,
    # and a patch sent back there ended the walk "without submitting a fix".
    one_call = 1
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=explanation),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                judge=a_judge_for(a_judge_finding(*findings)),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_conversation_said(model, told, times=1),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("files", "explanation", "findings"), [
    pytest.param(SOME_SOUND_FILES, SOME_GROUP, ([],), id="speaking-of-code-outside-as-a-group"),
    *(pytest.param(*sent_back.values, ([],), id=sent_back.id)
      for sent_back in SUBMISSIONS_THEIR_FILES_SEND_BACK),
    pytest.param(SOME_SOUND_FILES, SOME_FLAGGED_EXPLANATION, ([SOME_FLAGGED_CLAIM],),
                 id="flagged-by-the-judge")
])
def test_a_read_sent_with_a_submission_sent_back_is_answered_not_run(
        files: list[dict[str, str]],
        explanation: str,
        findings: tuple[list[FlaggedClaim], ...]) -> None:
    # The API takes one result for every call in a turn, and refuses the next
    # request otherwise. A submission sent back was the only call answered, so a
    # read sent beside it left the walk one request from an error - and one the
    # judge flagged is sent back like any other. The submission is told it
    # failed, as something to recover from; an answer beside it, that no
    # question is open. A call not run is no read, so what it was told is not
    # in what the resubmission is judged against.
    submitting = f"call-{SUBMIT_TOOL_NAME}"
    answering = f"call-{ANSWER_TOOL_NAME}"
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(
        Turn(
            text="",
            tool_calls=[
                ToolCall(id=submitting, name=SUBMIT_TOOL_NAME, arguments={
                    SUMMARY_FIELD: DONT_CARE_SUMMARY,
                    EXPLANATION_FIELD: explanation,
                    FILES_FIELD: files
                }),
                ToolCall(id=f"call-{READ_FILE_TOOL}", name=READ_FILE_TOOL,
                         arguments={PATH_ARGUMENT: SOME_PATH}),
                ToolCall(id=answering, name=ANSWER_TOOL_NAME, arguments={
                    ANSWER_FIELD: False,
                    EXPLANATION_FIELD: DONT_CARE_EXPLANATION
                })
            ],
            input_tokens=NO_TOKENS,
            output_tokens=NO_TOKENS
        ),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )
    a_judge = a_judge_finding(*findings)

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _every_call_was_answered(model),
                _the_model_was_told(model, NOT_RUN_UNTIL_SUBMITTED_AGAIN),
                _nothing_was_read(repository),
                _the_call_was_first_answered(model, submitting, failed=True),
                _the_call_was_first_answered(model, answering, failed=True,
                                             said=NO_QUESTION_IS_OPEN),
                _the_record_judged_against_lacked(a_judge, NOT_RUN_UNTIL_SUBMITTED_AGAIN),
                _the_record_judged_against_lacked(a_judge, NO_QUESTION_IS_OPEN)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("ends_it", [
    pytest.param(lambda: [submits_a_fix_touching(SOME_PATH),
                          submits_a_fix_touching(ANOTHER_PATH)], id="two-patches"),
    pytest.param(lambda: [submits_a_fix_touching(SOME_PATH),
                          reports_nothing_to_change()], id="a-patch-then-nothing-to-change"),
    pytest.param(lambda: [reports_nothing_to_change(),
                          submits_a_fix_touching(SOME_PATH)], id="nothing-to-change-then-a-patch")
])
def test_a_turn_that_ends_the_fix_more_than_once_has_none_of_its_answers_taken(
        ends_it: Callable[[], list[Turn]]) -> None:
    # The calls do not say which is the answer, and either reading loses
    # something in silence: the first of two patches opened is half the fix, and
    # the report believed drops the patch beside it. Every call that ended it is
    # told why, and what is opened is the one submitted after.
    repository = a_repository()
    model = a_model_that(
        _all_in_one_turn(*ends_it()),
        submits_a_fix_whose_content_is(ANOTHER_FIXED_SOURCE),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _every_call_was_answered(model),
                _the_call_was_first_answered(model, _the_call_at(0), failed=True,
                                             said=WHAT_ANSWERED_MORE_THAN_ONCE_IS),
                _the_call_was_first_answered(model, _the_call_at(1), failed=True,
                                             said=WHAT_ANSWERED_MORE_THAN_ONCE_IS),
                _the_patch_written_was(repository, {SOME_PATH: ANOTHER_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_read_sent_with_two_submissions_is_answered_not_run() -> None:
    # As beside one sent back for any other reason.
    repository = a_repository()
    model = a_model_that(
        _all_in_one_turn(submits_a_fix_touching(SOME_PATH), asks_to_read(SOME_PATH),
                         submits_a_fix_touching(ANOTHER_PATH)),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _every_call_was_answered(model),
                _the_call_was_first_answered(model, _the_call_at(1), failed=False,
                                             said=NOT_RUN_UNTIL_SUBMITTED_AGAIN),
                _nothing_was_read(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_submitted_twice_on_the_last_call_is_still_submitted_once_and_asked() -> None:
    # A fix already written, and lost for having been handed in twice, is the
    # worse of the two ends.
    one_call = 1
    repository = a_repository()
    model = a_model_that(
        _all_in_one_turn(submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(ANOTHER_PATH)),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_a_pull_request_was_opened(repository))


@pytest.mark.unit
def test_a_fix_submitted_twice_again_past_the_last_call_opens_nothing() -> None:
    # The room is given once, or a model that keeps doing it is never stopped.
    one_call = 1
    repository = a_repository()
    model = a_model_that(*(
        _all_in_one_turn(submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(ANOTHER_PATH))
        for _ in range(2)
    ))

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=one_call),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                the_error_mentioned(WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("both_ways", [
    pytest.param(lambda: [answers_it_works_on_its_own(), answers_it_needs_code_outside()],
                 id="no-then-yes"),
    pytest.param(lambda: [answers_it_needs_code_outside(), answers_it_works_on_its_own()],
                 id="yes-then-no")
])
def test_a_question_answered_both_ways_in_one_turn_is_asked_again(
        both_ways: Callable[[], list[Turn]]) -> None:
    # One opens a pull request and the other holds it back, so the order they
    # came in is no reason to act on either.
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH),
                         _all_in_one_turn(*both_ways()),
                         answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _every_call_was_answered(model),
                _the_call_was_first_answered(model, _the_call_at(0), failed=True,
                                             said=THE_QUESTION_A_SUBMISSION_IS_ASKED),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_question_answered_twice_the_same_way_is_answered() -> None:
    # Nothing is in doubt, so nothing is asked again: this model has no further
    # turn to give.
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH),
                         _all_in_one_turn(answers_it_works_on_its_own(),
                                          answers_it_works_on_its_own()))

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_a_pull_request_was_opened(repository))


@pytest.mark.unit
def test_a_submission_sent_back_in_the_room_for_its_answer_gets_no_room_for_a_rewrite() -> None:
    # Each stretch is given once. A rewrite past the room for an answer is a
    # call that cannot end in a fix: it is written, and never asked about.
    one_call = 1
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP)
    )
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=one_call),
                    conversations=model.conversations,
                    judge=a_judge_for(a_judge),
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_submission_in_the_room_for_its_answer_is_never_judged_and_never_answered_for() -> None:
    # The judge was asked once, of the first submission. A second sent in
    # the room for the first one's answer is not judged, however its
    # explanation reads: it is asked its question, which the walk has no call
    # left to answer.
    one_call = 1
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION)
    )
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=one_call),
                    conversations=model.conversations,
                    judge=a_judge_for(a_judge),
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                the_error_mentioned(NEVER_ANSWERED_FOR),
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("files", "explanation", "findings"), [
    *(pytest.param(*sent_back.values, (), id=sent_back.id)
      for sent_back in SUBMISSIONS_A_CHECK_SENDS_BACK),
    pytest.param(SOME_SOUND_FILES, SOME_FLAGGED_EXPLANATION, ([SOME_FLAGGED_CLAIM],),
                 id="flagged-by-the-judge")
])
def test_a_walk_ending_on_a_submission_sent_back_says_so(
        files: list[dict[str, str]],
        explanation: str,
        findings: tuple[list[FlaggedClaim], ...]) -> None:
    # A submission was made. Told that none was, a reader goes looking at an
    # agent that never got as far as a fix, when it got one and was sent back.
    two_calls = 2
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(
        _a_turn_calling(SUBMIT_TOOL_NAME, {
            SUMMARY_FIELD: DONT_CARE_SUMMARY,
            EXPLANATION_FIELD: explanation,
            FILES_FIELD: files
        }),
        asks_to_read(SOME_PATH)
    )

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=two_calls),
                    conversations=model.conversations,
                    judge=a_judge_for(a_judge_finding(*findings)),
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                the_error_mentioned(WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS)
            )
        )


@pytest.mark.unit
def test_a_submission_sent_back_withdraws_the_one_asked_before_it() -> None:
    # A second submission replaces the first, sent back or not. Left asked, the
    # first was opened on an answer given after another had been sent.
    three_calls = 3
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=three_calls),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_the_fix_proposed_carries_what_the_code_outside_its_patch_does_with_it() -> None:
    # The rows go where the explanation goes: beside it in the pull request, and
    # into the write-up, which slipped the same way from a survey of readers.
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={})
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_fix_carries_the_uses([SOME_USE])
        )


@pytest.mark.unit
@pytest.mark.parametrize("needs_code_outside", [False, True],
                         ids=["opened", "needs-code-outside"])
def test_the_uses_outside_the_patch_come_back_saying_whether_their_files_ran_as_read(
        *, needs_code_outside: bool) -> None:
    # Compared once the model has answered, as the files its reading names are,
    # whichever way it answered: the write-up applies these lines to what ran
    # only where their files ran as the branch holds them.
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={})
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH),
                         answers_it_needs_code_outside() if needs_code_outside
                         else answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(
            _the_fix_carries_the_uses([SOME_USE.model_copy(
                update={"revision": SOME_REVISION_THAT_RAN, "as_read": True})])
        )


@pytest.mark.unit
def test_the_pull_request_says_what_the_code_outside_its_patch_does_with_it() -> None:
    # Published beside the explanation, as Code-Fix is told it is: whoever
    # decides whether to merge reads what the code outside the patch does from
    # the code, not from the model's survey of it.
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={})
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_proposal_explained(repository, _the_line_saying(SOME_USE))
        )


@pytest.mark.unit
def test_the_pull_request_says_so_where_the_code_outside_its_patch_could_not_be_read() -> None:
    # Unsaid, it reads word for word as one nothing outside uses - and the check
    # for code left out was skipped with it.
    repository = a_repository()
    repository.code_outside.side_effect = RuntimeError("no route to host")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_proposal_explained(repository, WHAT_OUTSIDE_UNREAD_IS),
                _the_fix_carries_the_uses([])
            )
        )


@pytest.mark.unit
def test_the_pull_request_does_not_call_code_nothing_outside_uses_unread() -> None:
    # Read, and nothing found: another fact, and nothing for a reader to act on.
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[], defined={}, gone={})
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_proposal_never_said(repository, WHAT_OUTSIDE_UNREAD_IS)
        )


@pytest.mark.unit
def test_a_patch_that_is_never_source_is_never_written_to_a_branch() -> None:
    # The safety half of the put-back. A model that keeps pointing at prose
    # instead of writing the file runs out, and running out is reported as a run
    # that never answered - which sends a reader to the agent. What must not
    # happen is the other ending: a branch carrying eleven characters where a
    # module was, proposed to a human as a fix and looking like one until
    # somebody tries to import it.
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_whose_content_is(A_PLACEHOLDER_WHERE_SOURCE_BELONGS),
        submits_a_fix_whose_content_is(A_PLACEHOLDER_WHERE_SOURCE_BELONGS)
    )

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=2),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_patch_file_that_is_not_python_is_proposed_as_it_arrived() -> None:
    # The limit of the rule above, and why it is drawn at the suffix. A fix may
    # touch a values file or a manifest, and neither is Python - so a check that
    # asked "does this parse" of every file would refuse the deployment fixes this
    # agent exists to write, while one that asks it of the files whose names say
    # Python refuses only what a Python reader will choke on.
    #
    # A parser per format is the alternative, and it is a parser this would have
    # to keep being right about for every format a repository holds.
    some_values_file = "deploy/values.yaml"
    some_yaml = "replicaCount: 6\nresources:\n  limits:\n    cpu: 3\n"

    repository = a_repository()
    model = a_model_that(
        submits_a_fix_whose_content_is(some_yaml, path=some_values_file),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_patch_written_was(repository, {some_values_file: some_yaml,
                                                  SOME_TEST_PATH: SOME_TEST_SOURCE}))


@pytest.mark.unit
@pytest.mark.parametrize(("refusing", "left_on_a_branch"), [
    ("write_branch", False),
    ("open_pull_request", True)
], ids=["the-branch", "the-pull-request"])
def test_a_repository_that_refused_the_work_is_not_reported_as_a_proposal(
        refusing: str, *, left_on_a_branch: bool) -> None:
    # Raised rather than answered with nothing. "No fix was found" and "the fix
    # could not be pushed" reach the same human and only one of them would be
    # true - and the second is a thing somebody can go and fix.
    #
    # The failure is whatever the port raised, not a type named here. What
    # opens a pull request in production is a tool on another process, so what
    # arrives is the transport's - and a loop catching a specific exception
    # would swallow every other way that call can fail.
    #
    # Raised carrying what the model said of the code. A pull request GitHub
    # answered 500 to took the reading with it, and the write-up lost the one
    # account of the mechanism anybody had read off the source.
    #
    # And the branch the fix was left on, where the branch was written and only
    # the pull request was refused: the fix is there for somebody to open, and
    # nothing else on this path says so.
    some_reading = "spend_summary divides by the month's purchase count, 0 for a new shopper"
    repository = a_repository()
    getattr(repository, refusing).side_effect = RuntimeError("the repository refused the work")
    model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=some_reading),
                         answers_it_works_on_its_own())

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotProposed),
                the_error_mentioned("the repository refused the work"),
                _the_reading_carried_was(some_reading),
                _the_branch_carried_was(repository, left_on_a_branch=left_on_a_branch)
            )
        )


def _the_branch_carried_was(repository: _Repository,
                            *, left_on_a_branch: bool) -> Assertion[Exception | None]:
    """The branch the fix was written to where the write landed, and none where
    it did not."""
    def assertion(error: Exception | None) -> bool:
        written = repository.write_branch.call_args.kwargs["branch"]
        expected = written if left_on_a_branch else None
        carried = error.branch if isinstance(error, FixNotProposed) else None

        if carried != expected:
            raise AssertionError(
                f"Expected the failure to carry the branch [{expected}], "
                f"it carried [{carried}]."
            )

        return True

    return assertion


def _the_reading_carried_was(explanation: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        carried = error.reading.explanation if isinstance(error, FixNotProposed) else None

        if carried != explanation:
            raise AssertionError(
                f"Expected the failure to carry the reading [{explanation}], "
                f"it carried [{carried}]."
            )

        return True

    return assertion


# ---- the claim ----


@pytest.mark.unit
def test_a_fix_is_claimed_before_any_of_it_is_written() -> None:
    # The claim is what a step run again writes in place of asking the model
    # for another patch, so it has to be on record before the first write can
    # land. Claimed with everything the writes take - the files, the commit the
    # branch is read at, the pull request's words - and the reading.
    some_summary = "guard the monthly divisor"
    some_explanation = "Most shoppers bought nothing this month, so the list is empty."
    repository = a_repository()
    claims: list[tuple[ClaimedFix, int]] = []

    def a_claim_noting_the_writes_before_it(fix: ClaimedFix) -> ClaimedFix:
        claims.append((fix, repository.write_branch.call_count))
        return fix

    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, summary=some_summary, explanation=some_explanation),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(base_branch=SOME_DEPLOYED_BRANCH),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(claim=a_claim_noting_the_writes_before_it)
            )
        ) \
        .then(
            _it_was_claimed_before_anything_was_written(
                claims,
                files={SOME_PATH: SOME_FIXED_SOURCE, SOME_TEST_PATH: SOME_TEST_SOURCE},
                base_branch=SOME_DEPLOYED_BRANCH,
                base_commit=SOME_HEAD_OF_THE_BRANCH,
                title=some_summary,
                explanation=some_explanation
            )
        )


@pytest.mark.unit
def test_what_is_written_is_the_claim_that_stands() -> None:
    # A claim is answered with the one that stands, which is an earlier
    # attempt's where that attempt claimed first - and the earlier one may
    # already be on the branch, which would refuse this one's patch. So what is
    # written, proposed and answered is the claim that stands, not the patch
    # this conversation produced.
    the_claim_that_stands = _a_claim(files={SOME_PATH: "def the_earlier_patch(): ...\n"},
                                     base_commit="0b7e2f19c4d8a6e3f5a1b9c2d7e4f8a0c3b6d1e9",
                                     title="the earlier attempt's title",
                                     explanation="the earlier attempt's reading")
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(claim=lambda dont_care_claimed: the_claim_that_stands)
            )
        ) \
        .then(
            _the_claim_was_written_and_proposed(repository, the_claim_that_stands)
        )


@pytest.mark.unit
def test_a_fix_an_earlier_attempt_claimed_is_written_again_without_asking_anything() -> None:
    # A step run again from its checkpoint. Asked again, the model may write
    # another patch, which the branch the first attempt wrote refuses - so the
    # claim is written again instead, on its own commit, which finds that
    # branch and the pull request it opened. Nothing is read and nothing is
    # asked: the claim is everything the writes and the answer take.
    some_earlier_claim = _a_claim()
    repository = a_repository()
    conversations = create_autospec(Conversations, instance=True)

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=conversations, **repository.ports()).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(claimed=lambda: some_earlier_claim)
            )
        ) \
        .then(
            all_of(
                _no_conversation_was_held(conversations),
                _the_repository_was_not_read(repository),
                _the_claim_was_written_and_proposed(repository, some_earlier_claim)
            )
        )


@pytest.mark.unit
def test_a_service_argus_was_given_no_repository_for_is_not_looked_into() -> None:
    # Said before anybody is asked anything. Looked for all the same, the fix would
    # be searched for, and proposed, in the repository of another service.
    repository = a_repository()
    conversations = create_autospec(Conversations, instance=True)
    claim = _a_claim_standing_as_asked()
    repository_of = _held_in(None)

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(repository_of=repository_of, conversations=conversations,
                                    **repository.ports()).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(service=SOME_SERVICE, claim=claim)
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotLookedFor),
                the_error_mentioned(f"Argus was given no repository for {SOME_SERVICE}"),
                _the_repository_looked_up_was_of(repository_of, SOME_SERVICE),
                _no_conversation_was_held(conversations),
                _the_repository_was_not_read(repository),
                _nothing_was_claimed(claim),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_no_model_is_asked_about_directories_that_hold_no_file() -> None:
    # A misspelled directory is one a repository could have, so nothing refused it as
    # the process started. Every search would answer nothing, and the model would
    # conclude something from that, at the price of a whole fix. Word for word,
    # because it is the reason a reader is given, and says what to correct.
    some_name = "some-owner/payments"
    some_directories = ("src/paymnets", "tests/paymnets")
    repository = a_repository()
    repository.list_files.return_value = []
    model = a_model_that()
    claim = _a_claim_standing_as_asked()

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    repository_of=_held_in(some_repository(name=some_name,
                                                           source_paths=some_directories)),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(service=SOME_SERVICE, claim=claim)
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(NoFileInScope),
                the_error_mentioned(
                    f"TARGET_REPOSITORIES says {SOME_SERVICE} is in src/paymnets, tests/paymnets "
                    f"of {some_name}, and no file of that repository is there"
                ),
                _the_model_was_never_asked(model),
                _nothing_was_claimed(claim),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_directories_the_revision_that_ran_had_no_file_in_do_not_end_the_work() -> None:
    # The branch has gained them since, which the model is told of each file it reads.
    # It is the commit the fix is written against that has to hold them.
    some_directory = SOME_PATH.rsplit("/", 1)[0]
    repository = a_repository()
    repository.list_files.side_effect = lambda ref, /, *, service: (
        [] if ref == SOME_REVISION_THAT_RAN else [SOME_PATH])
    model = a_model_that(asks_to_read(SOME_PATH),
                         submits_a_fix_touching(SOME_PATH),
                         answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                repository_of=_held_in(some_repository(source_paths=(some_directory,))),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(
            all_of(
                _the_model_was_told(model, f"{SOME_DEPLOYED_BRANCH} has gained it since"),
                _a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_claimed_before_its_repository_was_taken_away_is_still_written() -> None:
    # It was looked for, and written once: said not to have been, the incident would
    # deny a fix whose branch may be there already.
    some_earlier_claim = _a_claim()
    repository = a_repository()

    Scenario() \
        .when(
            lambda: _a_code_fix(repository_of=_held_in(None), **repository.ports()).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(claimed=lambda: some_earlier_claim)
            )
        ) \
        .then(
            _the_claim_was_written_and_proposed(repository, some_earlier_claim)
        )


@pytest.mark.unit
def test_a_claim_that_cannot_be_read_is_not_taken_for_no_claim() -> None:
    # A claim this release cannot read is the incident's own account of a fix
    # that may be on its branch already. Taken for none, the model would be
    # asked for another patch, which that branch refuses - so it is raised, for
    # the walk to answer.
    repository = a_repository()
    conversations = create_autospec(Conversations, instance=True)
    claim = _a_claim_standing_as_asked()

    def a_claim_a_newer_release_wrote() -> ClaimedFix | None:
        raise NewerShape("shape 2 of [fix-claim], and this reader knows up to 1")

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=conversations, **repository.ports()).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(claimed=a_claim_a_newer_release_wrote, claim=claim)
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(NewerShape),
                _no_conversation_was_held(conversations),
                _the_repository_was_not_read(repository),
                _nothing_was_claimed(claim),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_claimed_fix_nobody_wants_any_more_is_not_written_again() -> None:
    # Asked before the writes, as it is before a fresh patch's: the claim is
    # the earlier attempt's, and the incident may have been ended since.
    repository = a_repository()

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(**repository.ports()).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(claimed=_a_claim, still_wanted=lambda: False)
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixStopped),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("answering", [
    pytest.param(lambda: a_model_that(reports_nothing_to_change()), id="nothing-to-change"),
    pytest.param(lambda: a_model_that(submits_a_fix_touching(SOME_PATH),
                                      answers_it_needs_code_outside()),
                 id="needs-code-outside")
])
def test_an_answer_that_writes_nothing_claims_nothing(answering: Callable[[], _Model]) -> None:
    # Nothing is written for either, so there is nothing a step run again would
    # find refused - and a claim would have it propose a fix nobody kept.
    claim = _a_claim_standing_as_asked()

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=answering().conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with(claim=claim)
            )
        ) \
        .then(
            _nothing_was_claimed(claim)
        )


@pytest.mark.unit
def test_a_head_that_could_not_be_read_asks_nothing_and_raises_as_itself() -> None:
    # The commit is what every file is read at and what the claim writes on,
    # so it is read before anything else, and without it nothing is. Raised as
    # the repository raised it, never as a fix not proposed: that says the
    # model wrote one, and the write-up would send a reader to write again a
    # fix nobody wrote.
    repository = a_repository()
    repository.branch_head.side_effect = RuntimeError("the head could not be read")
    conversations = create_autospec(Conversations, instance=True)
    claim = _a_claim_standing_as_asked()

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=conversations, **repository.ports()).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with(claim=claim)
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RuntimeError),
                the_error_mentioned("the head could not be read"),
                _no_conversation_was_held(conversations),
                _nothing_was_claimed(claim),
                _no_branch_was_written(repository)
            )
        )


def _a_claim(files: dict[str, str] | None = None,
             base_commit: str = SOME_HEAD_OF_THE_BRANCH,
             title: str = "some title",
             explanation: str = "some reading") -> ClaimedFix:
    """A fix as an attempt claimed it, the pull request's body its own."""
    return ClaimedFix(
        files=files or {SOME_PATH: SOME_FIXED_SOURCE, SOME_TEST_PATH: SOME_TEST_SOURCE},
        base_branch=SOME_DEPLOYED_BRANCH,
        base_commit=base_commit,
        title=title,
        body=f"the body of the pull request titled {title}",
        brings_a_test=True,
        reading=ProposedFix(pull_request=None, explanation=explanation,
                            branch_read=SOME_DEPLOYED_BRANCH)
    )


def _it_was_claimed_before_anything_was_written(claims: list[tuple[ClaimedFix, int]],
                                                *,
                                                files: dict[str, str],
                                                base_branch: str,
                                                base_commit: str,
                                                title: str,
                                                explanation: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if len(claims) != 1:
            raise AssertionError(f"Expected one claim, got {len(claims)}.")

        claimed, writes_before = claims[0]
        said = (claimed.files, claimed.base_branch, claimed.base_commit, claimed.title,
                explanation in claimed.body, claimed.reading.explanation)
        wanted = (files, base_branch, base_commit, title, True, explanation)

        if writes_before:
            raise AssertionError(
                f"Expected the claim before any write, {writes_before} came before it."
            )

        if said != wanted:
            raise AssertionError(f"Expected the claim to carry {wanted}, it carried {said}.")

        return True

    return assertion


def _the_claim_was_written_and_proposed(repository: _Repository,
                                        claimed: ClaimedFix) -> Assertion[ProposedFix]:
    """The branch written with the claim's files on its commit, the pull
    request proposed in its words onto its branch, and the claim's reading
    answered with that pull request."""
    def assertion(came_back: ProposedFix) -> bool:
        written = repository.write_branch.call_args.kwargs
        proposed = repository.open_pull_request.call_args.kwargs
        said = (written["files"], written["base_commit"], written["message"],
                proposed["title"], proposed["body"], proposed["base_branch"])
        wanted = (claimed.files, claimed.base_commit, claimed.title,
                  claimed.title, claimed.body, claimed.base_branch)
        opened = repository.open_pull_request.return_value

        if said != wanted:
            raise AssertionError(f"Expected the claim's {wanted} written, got {said}.")

        if came_back != claimed.reading.model_copy(update={"pull_request": opened}):
            raise AssertionError(
                f"Expected the claim's reading with [{opened}], got [{came_back}]."
            )

        return True

    return assertion


def _no_conversation_was_held(conversations: Mock) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if conversations.call_args_list:
            raise AssertionError(
                f"Expected the model never asked, a conversation was held: "
                f"{conversations.call_args_list}."
            )

        return True

    return assertion


def _the_model_was_never_asked(model: _Model) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if model.transcripts:
            raise AssertionError(
                f"Expected the model never asked, and it was, {len(model.transcripts)} time(s)."
            )

        return True

    return assertion


def _the_repository_was_not_read(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        read = {name: getattr(repository, name).call_args_list for name in repository.ports()
                if name not in ("write_branch", "open_pull_request")
                and getattr(repository, name).call_args_list}

        if read:
            raise AssertionError(f"Expected nothing read, got {read}.")

        return True

    return assertion


def _the_repository_looked_up_was_of(repository_of: Mock, service: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = [each.args for each in repository_of.call_args_list]

        if asked != [(service,)]:
            raise AssertionError(
                f"Expected one repository looked up, [{service}]'s, and those looked up "
                f"were {asked}."
            )

        return True

    return assertion


def _nothing_was_claimed(claim: Mock) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if claim.call_args_list:
            raise AssertionError(f"Expected nothing claimed, got {claim.call_args_list}.")

        return True

    return assertion


@pytest.mark.unit
def test_the_conversation_a_real_fix_has_is_recorded_against_its_incident() -> None:
    # Code-Fix was the one agent whose calls went nowhere, and it cost three
    # diagnoses in a row: a rejected request, an empty patch and a model that
    # declined, none of which left a transcript to read. What it spends is the
    # largest of any agent here - a repository in the context, resent every
    # turn - so an incident that cannot say what its fix cost cannot be costed
    # at all.
    #
    # Handed what builds a conversation rather than one already built, for the
    # reason the investigation is: a recorded conversation needs the incident,
    # and the incident is not known until the fix is asked for.
    some_incident_id = "an-incident-being-fixed"
    conversations = _a_conversation_factory_returning(a_model_that(
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    ).converse)
    recorder = create_autospec(Recorder, instance=True)

    Scenario() \
        .when(
            lambda: _a_code_fix(recorder=recorder, conversations=conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, some_incident_id, **_asked_with()
            )
        ) \
        .then(_the_conversation_was_recorded_for(conversations,
                                                 some_incident_id,
                                                 recorder))


@pytest.mark.unit
def test_every_read_and_write_a_fix_makes_is_of_the_service_it_is_for() -> None:
    # Which repository holds the service is each tier's to look up, so the
    # service is the whole of what says whose code is read and whose is changed:
    # one call without it would patch one service from another's source.
    repository = a_repository()
    model = a_model_that(
        asks_to_list_files(),
        asks_to_search_for("monthly_spend"),
        asks_to_search_by_meaning_for("divides by the purchases this month"),
        asks_to_read(SOME_PATH),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations, **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(service=SOME_SERVICE, deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(
            _everything_asked_was_of(repository, SOME_SERVICE, READS_OF_THE_SOURCE + WRITES_OF_IT)
        )


@pytest.mark.unit
def test_a_fix_an_earlier_attempt_claimed_is_written_for_the_service_it_is_for() -> None:
    repository = a_repository()

    Scenario() \
        .when(
            lambda: _a_code_fix(**repository.ports()).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(service=SOME_SERVICE, claimed=_a_claim)
            )
        ) \
        .then(
            _everything_asked_was_of(repository, SOME_SERVICE, WRITES_OF_IT)
        )


# Every port that reaches the service's repository, as `_Repository` names it.
READS_OF_THE_SOURCE = ("list_files", "search", "search_by_meaning", "index_notice", "read_file",
                       "code_outside", "contains", "branch_head")
WRITES_OF_IT = ("write_branch", "open_pull_request")


def _everything_asked_was_of(repository: _Repository,
                             service: str,
                             ports: tuple[str, ...]) -> Assertion[Any]:
    """Each of these ports asked at least once, and never about anything but
    `service`."""
    def assertion(_: Any) -> bool:
        asked = {port: {made.kwargs["service"] for made in getattr(repository, port).call_args_list}
                 for port in ports}
        wrong = {port: services for port, services in asked.items() if services != {service}}

        if wrong:
            raise AssertionError(
                f"Expected each of {list(ports)} asked, and about [{service}] alone, and these "
                f"were asked about: {wrong}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_every_read_the_fix_makes_leaves_a_receipt_whoever_asked_for_it() -> None:
    # The model's reads and the loop's own alike - the head every read is made
    # at, the listing and the history for the opening, the index's freshness,
    # the code outside a submission and the listing beside it, the listing at
    # the revision that ran, for what is said of a file read and again for the
    # files the answer names, and the file read there to compare - each is a
    # call to the read tier, filed with what it was asked, and a run is
    # examined later from what it read.
    some_query = "monthly_spend"
    some_description = "divides by the purchases this month"
    branch = SOME_DEPLOYED_BRANCH
    read_at = SOME_HEAD_OF_THE_BRANCH
    of_the_service = {SERVICE_ARGUMENT: SOME_SERVICE}
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .when(
            lambda: _a_code_fix(
                recorder=receipts.take,
                conversations=a_model_that(
                    asks_to_search_for(some_query),
                    asks_to_search_by_meaning_for(some_description),
                    asks_to_read(SOME_PATH),
                    submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
                ).conversations
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(deployed=SOME_REVISION_THAT_RAN)
            )
        ) \
        .then(
            _receipts_were_kept_for(receipts, [
                (BRANCH_HEAD_TOOL, {BRANCH_ARGUMENT: branch, **of_the_service}),
                (LIST_FILES_TOOL, {REF_ARGUMENT: read_at, **of_the_service}),
                (CONTAINS_TOOL, {REF_ARGUMENT: read_at,
                                 REVISION_ARGUMENT: SOME_REVISION_THAT_RAN,
                                 **of_the_service}),
                (INDEX_FRESHNESS_TOOL, {REF_ARGUMENT: read_at, **of_the_service}),
                (SEARCH_TOOL, {QUERY_ARGUMENT: some_query, REF_ARGUMENT: read_at,
                               **of_the_service}),
                (SEARCH_BY_MEANING_TOOL, {DESCRIPTION_ARGUMENT: some_description,
                                          REF_ARGUMENT: read_at, **of_the_service}),
                (READ_FILE_TOOL, {PATH_ARGUMENT: SOME_PATH, REF_ARGUMENT: read_at,
                                  **of_the_service}),
                (READ_FILE_TOOL, {PATH_ARGUMENT: SOME_PATH,
                                  REF_ARGUMENT: SOME_REVISION_THAT_RAN, **of_the_service}),
                (LIST_FILES_TOOL, {REF_ARGUMENT: SOME_REVISION_THAT_RAN, **of_the_service}),
                (CODE_OUTSIDE_TOOL, {FILES_ARGUMENT: {SOME_PATH: SOME_FIXED_SOURCE,
                                                      SOME_TEST_PATH: SOME_TEST_SOURCE},
                                     REF_ARGUMENT: read_at, **of_the_service}),
                (LIST_FILES_TOOL, {REF_ARGUMENT: read_at, **of_the_service}),
                (LIST_FILES_TOOL, {REF_ARGUMENT: SOME_REVISION_THAT_RAN, **of_the_service})
            ])
        )


def _receipts_were_kept_for(receipts: Kept[ReplayEntry],
                            expected: list[tuple[str, dict[str, object]]]
                            ) -> Assertion[ProposedFix]:
    """That the tool calls kept a receipt for each of these reads - the tool,
    and the arguments it was asked by - and for no other read, in any order.
    The writes' receipts are their own cases'."""
    def assertion(_: ProposedFix) -> bool:
        kept = sorted((repr(entry.target), repr(entry.request["arguments"]))
                      for entry in receipts.taken
                      if entry.call_type is CallType.MCP and entry.target not in THE_WRITES)
        wanted = sorted((repr(tool), repr(arguments)) for tool, arguments in expected)
        if kept != wanted:
            raise AssertionError(f"Expected receipts for {wanted}, got {kept}.")

        return True

    return assertion


# The write tier's names for the two writes a fix makes.
THE_WRITES = (WRITE_BRANCH_TOOL, OPEN_PULL_REQUEST_TOOL)


@pytest.mark.unit
def test_both_writes_a_fix_makes_leave_a_receipt_of_what_was_written_and_what_came_back(
) -> None:
    # Principle 6 is every call out of the process, and the two that change the
    # repository are the two a later reader most needs: which branch was
    # written with which files on which commit, and which pull request came of
    # it. Filed as the write tier asks them, each after its write returned.
    repository = a_repository()
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .when(
            lambda: _a_code_fix(
                recorder=receipts.take,
                conversations=a_model_that(
                    submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
                ).conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_writes_were_receipted_as_they_were_made(receipts, repository, THE_WRITES)
        )


@pytest.mark.unit
def test_a_fix_an_earlier_attempt_claimed_leaves_a_receipt_for_each_write_too() -> None:
    # Written again on the claim's commit rather than asked of the model, and
    # written all the same: a write is a call out of the process whichever path
    # reached it.
    repository = a_repository()
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .when(
            lambda: _a_code_fix(recorder=receipts.take, **repository.ports()).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with(claimed=_a_claim)
            )
        ) \
        .then(
            _the_writes_were_receipted_as_they_were_made(receipts, repository, THE_WRITES)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("refusing", "receipted"), [
    ("write_branch", ()),
    ("open_pull_request", (WRITE_BRANCH_TOOL,))
], ids=["the-branch", "the-pull-request"])
def test_a_write_the_repository_refused_leaves_no_receipt_for_it(
        refusing: str, receipted: tuple[str, ...]) -> None:
    # A receipt is what came back, and a refused write gave nothing back. The
    # branch written before a refused pull request did come back, so it keeps
    # its own.
    repository = a_repository()
    getattr(repository, refusing).side_effect = RuntimeError("the repository refused the work")
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    recorder=receipts.take,
                    conversations=a_model_that(
                        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
                    ).conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotProposed),
                _the_writes_were_receipted_as_they_were_made(receipts, repository, receipted)
            )
        )


def _the_writes_were_receipted_as_they_were_made(receipts: Kept[ReplayEntry],
                                                 repository: _Repository,
                                                 tools: tuple[str, ...]) -> Assertion[Any]:
    """One receipt for each of these writes and for no other write, under this
    incident - each carrying the arguments the write was called with and the
    answer it came back with, as JSON."""
    ports = {WRITE_BRANCH_TOOL: repository.write_branch,
             OPEN_PULL_REQUEST_TOOL: repository.open_pull_request}

    def assertion(_: Any) -> bool:
        kept = [(entry.incident_id, entry.call_type, entry.target, entry.request,
                 entry.response)
                for entry in receipts.taken if entry.target in THE_WRITES]
        wanted = [(DONT_CARE_INCIDENT, CallType.MCP, tool,
                   {"arguments": ports[tool].call_args.kwargs},
                   {"answer": _as_json(ports[tool].return_value)})
                  for tool in tools]

        if kept != wanted:
            raise AssertionError(f"Expected the writes' receipts {wanted}, got {kept}.")

        return True

    return assertion


def _as_json(answer: object) -> object:
    """An answer as the log holds it: a model as its JSON, anything else as it is."""
    return answer.model_dump(mode="json") if isinstance(answer, OpenedPullRequest) else answer


@pytest.mark.unit
def test_a_submission_with_no_files_is_sent_back_rather_than_read_as_a_verdict() -> None:
    # The schema forbids an empty patch, so one arriving here is a submission
    # whose every entry was dropped as unreadable - see the leniency in
    # `SubmittedFix`. That is a model that meant to attach a patch, not one
    # reaching a verdict: the verdict has a tool of its own, and a model that
    # wanted it would have called that.
    #
    # Sent back once, because the model has already decided what to write and
    # needs the turn rather than the judgement. Ending here instead would throw
    # away every file it had read correctly and report it as a conclusion
    # about the code - which is what a live run did, recording "Argus looked
    # and found nothing" over a submission naming the file and the bound it
    # wanted.
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_branch_written_mentions(repository, DONT_CARE_INCIDENT))


def _the_conversation_was_recorded_for(
    conversations: Any, incident_id: str, recorder: Any
) -> Assertion[ProposedFix]:
    """The transcript is filed against the incident that caused it."""
    def assertion(dont_care_result: ProposedFix) -> bool:
        asked = conversations.call_args

        if asked is None or asked.args != (incident_id, recorder):
            raise AssertionError(
                f"Expected a conversation built for [{incident_id}] with the "
                f"recorder, got [{asked}]."
            )

        return True

    return assertion


def _the_code_outside_was_read_for(repository: _Repository,
                                   patch: dict[str, str],
                                   ref: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = [made.args for made in repository.code_outside.call_args_list]

        if (patch, ref) not in asked:
            raise AssertionError(
                f"Expected the code outside the patch {patch} read at [{ref}], and it "
                f"was read for {asked}."
            )

        return True

    return assertion


def _the_fix_carries_the_uses(uses: list[CodeUse]) -> Assertion[ProposedFix]:
    def assertion(fix: ProposedFix) -> bool:
        if fix.uses_outside != uses:
            raise AssertionError(
                f"Expected the fix to carry the uses {uses}, and it carried "
                f"{fix.uses_outside}."
            )

        return True

    return assertion


def _the_model_was_told(model: _Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if said not in model.everything_it_was_told():
            raise AssertionError(
                f"Expected the model to have been told [{said!r}]; it was not."
            )

        return True

    return assertion


def _the_opening_said(model: _Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if said not in model.what_it_was_told_first():
            raise AssertionError(
                f"Expected the opening message to say [{said!r}]; it did not."
            )

        return True

    return assertion


def _the_opening_said_in_order(model: _Model, said: list[str]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        opening = model.what_it_was_told_first()
        where = [opening.find(each) for each in said]

        if -1 in where or where != sorted(where):
            raise AssertionError(
                f"Expected the opening message to say {said} in that order; it "
                f"said them at {where}, -1 where it did not say one at all."
            )

        return True

    return assertion


def _the_opening_named_only_the_searches_held_for(model: _Model,
                                                  retrieval: CodeSearch) -> Assertion[Any]:
    """Every way of searching the opening message names is one Code-Fix holds
    for `retrieval`, and every one it holds is named."""
    def assertion(_: Any) -> bool:
        searches = {SEARCH_TOOL, SEARCH_BY_MEANING_TOOL}
        opening = model.what_it_was_told_first()
        # By the whole name: one search's name is the start of the other's.
        named = {tool for tool in searches if re.search(rf"\b{tool}\b", opening)}
        held = set(READ_TIER_HELD[retrieval]) & searches

        if named != held:
            raise AssertionError(
                f"Expected the opening message to name the searches held for "
                f"[{retrieval}], {sorted(held)}, and it named {sorted(named)}"
            )

        return True

    return assertion


def _the_opening_did_not_say(model: _Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if said in model.what_it_was_told_first():
            raise AssertionError(
                f"Expected the opening message not to say [{said!r}] - it was "
                f"written after the conversation began - and it did."
            )

        return True

    return assertion


def _a_result_said(model: _Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if said not in model.what_its_results_said():
            raise AssertionError(
                f"Expected a result handed back to the model to carry "
                f"[{said!r}]; none did."
            )

        return True

    return assertion


def _the_conversation_said_once(model: _Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        times = model.what_the_last_request_said().count(said)

        if times != 1:
            raise AssertionError(
                f"Expected the conversation to say [{said!r}] once, and it said "
                f"it {times} times."
            )

        return True

    return assertion


def _nothing_put_to_it_was_empty(model: _Model) -> Assertion[Any]:
    """No message to the model that the API would refuse for having nothing in
    it - an ask with no words, or a reply with no results."""
    def assertion(_: Any) -> bool:
        empty = [
            exchange
            for exchange in model.what_it_was_last_sent()
            if (isinstance(exchange, Ask) and not exchange.text)
            or (isinstance(exchange, ToolResults) and not exchange.results)
        ]

        if empty:
            raise AssertionError(
                f"Expected nothing put to the model to be empty, and it was sent {empty}."
            )

        return True

    return assertion


def _a_flag_revert(flag: str, verdict: Verdict, standing: str) -> WhatArgusDid:
    """A flag Argus reverted, what the service's metrics made of it, and
    whether the change still stands."""
    return WhatArgusDid(identity=ActionIdentity(action_type=REVERT_FEATURE_FLAG, subject=flag),
                        verdict=verdict,
                        standing=standing)


def _what_it_showed(done: WhatArgusDid) -> str:
    """An action as the opening lists it: the incident's own words for it, its
    verdict, and whether it still stands."""
    return (f"{what_was_done(done.identity.action_type, done.identity.subject)}: "
            f"{done.verdict.value}, {done.standing}")


def _a_lead(words: str, weighing: Weighing | None = None) -> ThreadMessage:
    """Something a person told the incident, understood as information."""
    return ThreadMessage(incident_id=new_id(),
                         # A message of its own: a lead is known by the message it was.
                         message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", new_id()),
                         person_id="U-some-person",
                         text=words,
                         written_at=datetime(2026, 8, 20, 11, 5, tzinfo=UTC),
                         meaning=Meaning.INFORMATION,
                         weighing=weighing)


def _leads_arriving_after(asks: int, leads: list[ThreadMessage]) -> Leads:
    """A thread nobody has written in for its first `asks` questions, and that
    holds these leads from then on."""
    asked = 0

    def leads_so_far() -> list[ThreadMessage]:
        nonlocal asked
        asked += 1

        return leads if asked > asks else []

    return leads_so_far


def _a_thread_answering(*answers: list[ThreadMessage]) -> Leads:
    """A thread answering its first question with the first of `answers`, its
    second with the second, and every one past them with the last."""
    asked = 0

    def leads_so_far() -> list[ThreadMessage]:
        nonlocal asked
        answer = answers[min(asked, len(answers) - 1)]
        asked += 1

        return answer

    return leads_so_far


def _the_model_was_not_told_a_repr(model: _Model) -> Assertion[Any]:
    """The finding said in words, not printed as an object.

    A hypothesis rendered into an f-string carries every claim with it, so a
    test asking only whether the evidence reached the model passes against a
    prompt that is a pydantic repr. This is what tells the two apart.
    """
    def assertion(_: Any) -> bool:
        told = model.everything_it_was_told()

        for leaked in ("supporting_evidence=", "Hypothesis(", "failure_mode="):
            if leaked in told:
                raise AssertionError(
                    f"Expected the model told prose, it was told [{leaked}]."
                )

        return True

    return assertion


def _the_branch_written_mentions(repository: _Repository, incident: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written = repository.write_branch.call_args.kwargs["branch"]

        if incident not in written:
            raise AssertionError(
                f"Expected a branch naming [{incident}], got [{written}]."
            )

        return True

    return assertion


def _the_head_was_read_of(repository: _Repository, branch: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = [call.args for call in repository.branch_head.call_args_list]

        if asked != [(branch,)]:
            raise AssertionError(
                f"Expected the head of [{branch}] read once, it was read for {asked}."
            )

        return True

    return assertion


def _the_branch_was_written_on(repository: _Repository, commit: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written_on = repository.write_branch.call_args.kwargs["base_commit"]

        if written_on != commit:
            raise AssertionError(f"Expected a branch written on [{commit}], got [{written_on}].")

        return True

    return assertion


def _the_proposal_was_onto(repository: _Repository, base: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        onto = repository.open_pull_request.call_args.kwargs["base_branch"]

        if onto != base:
            raise AssertionError(f"Expected a proposal onto [{base}], got [{onto}].")

        return True

    return assertion


def _the_patch_written_was(repository: _Repository,
                           patch: dict[str, str]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written = repository.write_branch.call_args.kwargs["files"]

        if written != patch:
            raise AssertionError(f"Expected the patch {patch}, got {written}.")

        return True

    return assertion


def _the_proposal_was_titled(repository: _Repository, title: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        proposed = repository.open_pull_request.call_args.kwargs["title"]

        if title not in proposed:
            raise AssertionError(
                f"Expected the proposal titled with [{title!r}], got [{proposed!r}]."
            )

        return True

    return assertion


def _the_proposal_explained(repository: _Repository, explanation: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = repository.open_pull_request.call_args.kwargs["body"]

        if explanation not in body:
            raise AssertionError(
                f"Expected the proposal to carry [{explanation!r}], got [{body!r}]."
            )

        return True

    return assertion


def _the_proposal_never_said(repository: _Repository, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = repository.open_pull_request.call_args.kwargs["body"]

        if said in body:
            raise AssertionError(
                f"Expected the proposal never to say [{said!r}], got [{body!r}]."
            )

        return True

    return assertion


def _the_pull_request_said_it_was_not_checked(repository: _Repository,
                                              why: str) -> Assertion[Any]:
    """That one line of the pull request says its explanation was not checked,
    and why."""
    def assertion(_: Any) -> bool:
        body = repository.open_pull_request.call_args.kwargs["body"]
        said = [line for line in body.splitlines() if WHAT_NOT_CHECKED_IS in line]

        if len(said) != 1 or why not in said[0]:
            raise AssertionError(
                f"Expected one line of the pull request saying its explanation "
                f"[{WHAT_NOT_CHECKED_IS}], and why: [{why}]. Got {said} in [{body!r}].")

        return True

    return assertion


def _the_pull_request_said_nothing_of_the_check(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = repository.open_pull_request.call_args.kwargs["body"]

        if WHAT_NOT_CHECKED_IS in body:
            raise AssertionError(
                f"Expected the pull request to say nothing of its explanation's check, "
                f"got [{body!r}].")

        return True

    return assertion


def _the_line_saying(use: CodeUse) -> str:
    """How one use of the changed code is said, to the model and on the pull
    request: where it is, the function it is in, and what it does."""
    return f"{use.path}:{use.line}, in {use.function}: {use.does}"


def _only_the_first_ended_unanswered() -> Assertion[list[Exception | None]]:
    """What each of two asks failed with, in the order they were made."""
    def assertion(failures: list[Exception | None]) -> bool:
        first, second = failures

        if not isinstance(first, FixNotAnswered):
            raise AssertionError(
                f"Expected the first to run out of its budget unanswered, got [{first!r}].")

        if second is not None:
            raise AssertionError(
                f"Expected the second to reach its answer, got [{second!r}].")

        return True

    return assertion


def _a_pull_request_was_opened(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if not repository.open_pull_request.call_args_list:
            raise AssertionError("Expected a pull request to be opened, none was.")

        return True

    return assertion


def _wanted_for(asks: int) -> StillWanted:
    """A walk that is still wanted the first `asks` times it is asked, and
    never after - asked before each of Code-Fix's turns, before a submission is
    judged, and before a fix is written."""
    asked: list[bool] = []

    def still_wanted() -> bool:
        wanted = len(asked) < asks
        asked.append(wanted)
        return wanted

    return still_wanted


def _the_error_did_not_mention(unwanted: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if error is not None and unwanted in str(error):
            raise AssertionError(f"Expected the error not to mention [{unwanted}], got [{error}].")

        return True

    return assertion


def _the_model_was_given(model: _Model, withins: list[float | None]) -> Assertion[Any]:
    """How long each call to the model was given, in order."""
    def assertion(_: Any) -> bool:
        if model.given != withins:
            raise AssertionError(f"Expected the turns given {withins} seconds, got "
                                 f"{model.given}.")

        return True

    return assertion


def _no_branch_was_written(repository: _Repository) -> Assertion[Any]:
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


def _nothing_was_proposed() -> Assertion[ProposedFix]:
    def assertion(proposed: ProposedFix) -> bool:
        if proposed.pull_request is not None:
            raise AssertionError(f"Expected no proposal, got [{proposed.pull_request}].")

        return True

    return assertion


def _what_came_back_is(pull_request: OpenedPullRequest) -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if came_back.pull_request != pull_request:
            raise AssertionError(f"Expected [{pull_request}], got [{came_back.pull_request}].")

        return True

    return assertion


def _it_explained(explanation: str) -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if came_back.explanation != explanation:
            raise AssertionError(
                f"Expected Code-Fix's account of the code to come back as "
                f"[{explanation}], got [{came_back.explanation}]."
            )

        return True

    return assertion


def _it_held_what_ran(*, expected: bool | None) -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if came_back.holds_what_ran is not expected:
            raise AssertionError(
                f"Expected the proposal to say the branch read holds what ran "
                f"[{expected}], got [{came_back.holds_what_ran}]."
            )

        return True

    return assertion


def _it_found_as_they_ran(expected: list[FileAsItRan]) -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if came_back.as_it_ran != expected:
            raise AssertionError(
                f"Expected the files its reading names, as they ran, to be {expected}, "
                f"got {came_back.as_it_ran}."
            )

        return True

    return assertion


def _it_read(expected: str) -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if came_back.branch_read != expected:
            raise AssertionError(
                f"Expected the proposal to name [{expected}] as the branch read, "
                f"got [{came_back.branch_read}]."
            )

        return True

    return assertion


def _it_came_back_needing_code_outside() -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if not came_back.needs_code_outside:
            raise AssertionError(
                "Expected the fix to come back as needing code outside the "
                "repository, and it came back as not needing any."
            )

        return True

    return assertion


def _it_came_back_needing_no_code_outside() -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if came_back.needs_code_outside:
            raise AssertionError(
                "Expected the fix to come back as not needing code outside the "
                "repository, and it did."
            )

        return True

    return assertion


def _the_conversation_said(model: _Model, said: str, times: int) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        counted = model.what_the_last_request_said().count(said)

        if counted != times:
            raise AssertionError(
                f"Expected the conversation to say [{said!r}] {times} times, and "
                f"it said it {counted} times."
            )

        return True

    return assertion


def _nothing_was_read(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if repository.read_file.call_args_list:
            raise AssertionError(
                f"Expected no file read, got {repository.read_file.call_args_list}."
            )

        return True

    return assertion


def _the_call_was_first_answered(model: _Model, call_id: str, *, failed: bool,
                                 said: str = "") -> Assertion[Any]:
    """The first result the model was sent for the call `call_id` carries `said`
    and fails as `failed` says - `failed` being what tells a model a result is
    something to recover from rather than evidence about the incident."""
    def assertion(_: Any) -> bool:
        answers = [result
                   for exchange in model.what_it_was_last_sent()
                   if isinstance(exchange, ToolResults)
                   for result in exchange.results
                   if result.call_id == call_id]

        if not answers or said not in answers[0].content or answers[0].failed is not failed:
            raise AssertionError(
                f"Expected the call [{call_id}] first answered with [{said!r}], "
                f"failed=[{failed}], and its answers were {answers}.")

        return True

    return assertion


def _every_call_was_answered(model: _Model) -> Assertion[Any]:
    """Every call a turn made has one result in the reply that follows it -
    which the API insists on, refusing the next request otherwise."""
    def assertion(_: Any) -> bool:
        sent = model.what_it_was_last_sent()

        for turn, reply in zip(sent, sent[1:], strict=False):
            if not isinstance(turn, Turn) or not turn.tool_calls:
                continue

            called = sorted(call.id for call in turn.tool_calls)
            answered = sorted(
                result.call_id for result in reply.results
            ) if isinstance(reply, ToolResults) else []

            if called != answered:
                raise AssertionError(
                    f"Expected a result for every call {called}, and the reply "
                    f"answered {answered}."
                )

        return True

    return assertion


def _every_turn_was_offered_the_same_tools(model: _Model) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        offered = [[tool.name for tool in tools] for tools in model.tools_offered]
        different = [names for names in offered if names != offered[0]]

        if different:
            raise AssertionError(
                f"Expected every turn to be offered the tools the first was, "
                f"{offered[0]}; some were offered {different}."
            )

        return True

    return assertion


def _every_turn_was_offered(model: _Model, tool: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        offered = [[definition.name for definition in tools] for tools in model.tools_offered]
        missing = [names for names in offered if tool not in names]

        if not offered or missing:
            raise AssertionError(
                f"Expected [{tool}] offered on every turn, and the turns were offered "
                f"{offered}."
            )

        return True

    return assertion


def _the_read_tier_was_asked_once_for(repository: _Repository,
                                      held: Mapping[str, Collection[str]]) -> Assertion[Any]:
    """That it was asked one time, for exactly the tools `held` names - in its
    order, which is the order the model meets them in - each with the arguments it
    fills in."""
    def assertion(_: Any) -> bool:
        asked_for = [list(asked.args[0].items())
                     for asked in repository.read_tier_tools.call_args_list]

        if asked_for != [list(held.items())]:
            raise AssertionError(
                f"Expected the read tier asked once, for {list(held.items())}, and it was "
                f"asked {len(asked_for)} time(s), for {asked_for}."
            )

        return True

    return assertion


def asks_to_list_files(costing: int = NO_TOKENS) -> Turn:
    return _a_turn_calling("list_repository_files", {}, costing)


def asks_to_search_for(query: str) -> Turn:
    return _a_turn_calling("search_repository", {"query": query})


def asks_to_read(path: str, costing: int = NO_TOKENS) -> Turn:
    return _a_turn_calling("read_repository_file", {"path": path}, costing)


def asks_to_search_by_meaning_for(description: str) -> Turn:
    return _a_turn_calling(
        "search_repository_by_meaning", {"description": description}
    )


def says_only(text: str) -> Turn:
    """One turn that is only words - nothing asked for, nothing submitted."""
    return Turn(text=text, tool_calls=[], input_tokens=NO_TOKENS, output_tokens=NO_TOKENS)


def reports_nothing_to_change(explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    return _a_turn_calling("report_nothing_to_change", {
        "explanation": explanation
    })


def submits_a_fix_touching(*paths: str,
                           summary: str = DONT_CARE_SUMMARY,
                           explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    """A fix of these files, with the test every fix brings - none at all where
    no path is given, since that is a patch with nothing in it."""
    return _a_turn_calling("submit_fix", {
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
    return _a_turn_calling("submit_fix", {
        "summary": summary,
        "explanation": explanation,
        "files": [{"path": path, "content": content},
                  {"path": SOME_TEST_PATH, "content": SOME_TEST_SOURCE}]
    })


def submits_a_fix_bringing_no_test(path: str = SOME_PATH,
                                   content: str = SOME_FIXED_SOURCE) -> Turn:
    """A fix of one file and nothing else - sound in itself, and proving
    nothing."""
    return _a_turn_calling("submit_fix", {
        "summary": DONT_CARE_SUMMARY,
        "explanation": DONT_CARE_EXPLANATION,
        "files": [{"path": path, "content": content}]
    })


def answers_it_works_on_its_own(explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    """No to the question a submission is asked: the change helps this
    incident's users with nothing outside the repository changed."""
    return _a_turn_calling("answer_question", {
        "answer": False,
        "explanation": explanation
    })


def answers_it_needs_code_outside(explanation: str = DONT_CARE_EXPLANATION) -> Turn:
    """Yes to the question a submission is asked: the change helps nobody until
    code outside the repository changes too."""
    return _a_turn_calling("answer_question", {
        "answer": True,
        "explanation": explanation
    })


def submits_a_fix_and_answers_at_once() -> Turn:
    """A submission and a "no" in the same turn - an answer sent before
    anything was asked."""
    return Turn(
        text="",
        tool_calls=[
            ToolCall(id="call-submit_fix", name="submit_fix", arguments={
                "summary": DONT_CARE_SUMMARY,
                "explanation": DONT_CARE_EXPLANATION,
                "files": [{"path": SOME_PATH, "content": SOME_FIXED_SOURCE},
                          {"path": SOME_TEST_PATH, "content": SOME_TEST_SOURCE}]
            }),
            ToolCall(id="call-answer_question", name="answer_question", arguments={
                "answer": False,
                "explanation": DONT_CARE_EXPLANATION
            })
        ],
        input_tokens=NO_TOKENS,
        output_tokens=NO_TOKENS
    )


def _all_in_one_turn(*turns: Turn) -> Turn:
    """What each of these turns called, called in one - each under an id of its own
    (`_the_call_at`), as the API gives them."""
    calls = [asked for turn in turns for asked in turn.tool_calls]

    return Turn(
        text="",
        tool_calls=[ToolCall(id=_the_call_at(position), name=asked.name,
                             arguments=asked.arguments)
                    for position, asked in enumerate(calls)],
        input_tokens=NO_TOKENS,
        output_tokens=NO_TOKENS
    )


def _the_call_at(position: int) -> str:
    """The id of the call at `position` of a turn that made several."""
    return f"call-{position}"


def _a_turn_calling(tool: str,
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


class _Model:
    """A scripted conversation: one prepared turn per time it is asked.

    A stub rather than a mock, because what a test says about it is what the
    model *did*, and a scripted sequence says that in the order the loop drives
    it. Runs out deliberately - a loop asking for more turns than a test
    prepared is a loop that did not stop when it should have, and a stub that
    repeated its last turn forever would hide that behind a hang.
    """

    def __init__(self,
                 turns: list[Turn | ModelDidNotAnswer | OutOfTime],
                 clock: _Clock | None = None,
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
                 clock: _Clock | None = None,
                 each_taking: float = 0.0) -> _Model:
    """A model answering with these turns, each taking `each_taking` seconds on
    `clock` where one is given."""
    return _Model(list(turns), clock=clock, each_taking=each_taking)


class _Clock:
    """The budget's clock, moved only by the model's turns taking their time."""

    def __init__(self) -> None:
        self.reading = 0.0

    def now(self) -> float:
        return self.reading


def a_model_that_declines() -> _Model:
    """A model whose first turn is a complete answer saying no.

    Its own builder rather than a turn, because a refusal is not a turn: the
    adapter raises it, so what a loop meets is an exception where a `Turn`
    would have been. A test scripting one as content would be checking how
    the loop reads words the model never sent in that shape.
    """
    return _Model([ModelRefused("the model declined to answer")])


def a_model_that_is_cut_short() -> _Model:
    """A model whose first turn ran out of room before it finished.

    Costed, because a turn stopped at its cap generated every token of that
    cap and was billed for all of them - and Code-Fix's cap is the largest in
    the system, so this is the most expensive way a fix can fail.
    """
    return _Model([
        AnswerTruncated(
            WHAT_A_TURN_CUT_SHORT_IS_SAID_AS,
            billed=Turn(
                text="", tool_calls=[], input_tokens=0, output_tokens=128_000
            )
        )
    ])


def _a_patch_leaving_out(*names: str) -> CodeOutsideThePatch:
    """What the read tier answers of a patch whose module leaves out `names` - or,
    with none, of one that left nothing out."""
    return CodeOutsideThePatch(uses=[], defined={}, gone={SOME_PATH: [*names]} if names else {})


class _RepositoryPorts(TypedDict):
    """The ports the loop reaches the repository through, as the fields a
    `CodeFix` is built from."""

    read_tier_tools: ReadTierTools
    list_files: FileLister
    search: SourceSearcher
    search_by_meaning: MeaningSearcher
    index_notice: IndexNotice
    code_outside: CodeOutsideReader
    contains: BranchMembership
    read_file: FileReader
    branch_head: BranchHead
    write_branch: BranchWriter
    open_pull_request: PullRequestOpener


class _Repository:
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
            list_files=self.list_files,
            search=self.search,
            search_by_meaning=self.search_by_meaning,
            index_notice=self.index_notice,
            code_outside=self.code_outside,
            contains=self.contains,
            read_file=self.read_file,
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
                 whose_code_outside_is: CodeOutsideThePatch | None = None) -> _Repository:
    """The repository as the loop sees it - indexed, and current unless said.

    `whose_index_says` empty is an index describing the commit being fixed,
    which is the ordinary state and the one that must add nothing to what the
    model is told. `containing_what_ran` is the same for the branch read: it contains
    the revision that ran unless said.

    `serving` is the read tier's tools the loop offers beside its own - none
    unless said, since which reads a deployment holds is `tools`' to decide and
    `test_tools`' to pin.
    """
    return _Repository(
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
                                                                                    gone={})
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
        repository_of=_held_in(some_repository(base_branch=base_branch)),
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


def some_repository(base_branch: str = SOME_DEPLOYED_BRANCH,
                    named_by: tuple[str, ...] = PYTEST_COLLECTS,
                    name: str = "dont-care/repository",
                    source_paths: tuple[str, ...] = ()) -> TargetRepository:
    """The repository a service is held in, as a fix reads it: the branch it is cut
    from (`a_configuration`), what its test files are named by, and which of its
    directories are the service - none named, unless a case is about them."""
    return TargetRepository(name=name,
                            deployed_branch=base_branch,
                            source_paths=source_paths,
                            suite_naming=SuiteNaming(named_by))


def _held_in(repository: TargetRepository | None) -> Mock:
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
    search: SourceSearcher
    search_by_meaning: MeaningSearcher
    index_notice: IndexNotice
    list_files: FileLister
    contains: BranchMembership
    read_file: FileReader
    code_outside: CodeOutsideReader
    branch_head: BranchHead
    write_branch: BranchWriter
    open_pull_request: PullRequestOpener
    now: Callable[[], float]
    rejected: CountsRejections


def _a_code_fix(**instead: Unpack[_Ports]) -> CodeFix:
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
    deployed: str | None
    claimed: FixClaimed
    claim: ClaimFix


class _Instead(TypedDict, total=False):
    """Any of `_AskedWith`, named by a case that asks with it instead."""

    service: str
    still_wanted: StillWanted
    leads: Leads
    done: Sequence[WhatArgusDid]
    deployed: str | None
    claimed: FixClaimed
    claim: ClaimFix


def _asked_with(**instead: Unpack[_Instead]) -> _AskedWith:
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
                       claim=_a_claim_standing_as_asked())
    built.update(instead)

    return built


def _a_claim_standing_as_asked() -> Mock:
    """Claims a fix where none was claimed before, so the one asked stands."""
    claim: Mock = create_autospec(ClaimFix, instance=True, side_effect=lambda fix: fix)

    return claim


# ---- what it logs ----

# The outcome is the Orchestrator's line. These are what went wrong on the way to
# one, said where the reason is still in hand.


@pytest.mark.unit
def test_a_fix_not_looked_for_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    # Nothing broke, and the incident goes on without a fix until somebody declares
    # the repository.
    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(repository_of=_held_in(None)).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(service=SOME_SERVICE)
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "fix not looked for, no repository for the service",
                                  values={"service": SOME_SERVICE})
        )


@pytest.mark.unit
def test_a_listing_that_could_not_be_fetched_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Said to nobody in the prompt, deliberately - so this line is the only
    # place it is said at all.
    repository = a_repository()
    repository.list_files.side_effect = ConnectionError("no route to the read tier")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.opening", logging.WARNING,
                                  "repository could not be listed",
                                  failure=ConnectionError)
        )


@pytest.mark.unit
def test_a_tool_call_that_failed_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The model reads the failure and carries on, so nothing above this sees it
    # - and a channel that fails on every call reads, from outside, as a model
    # that likes asking twice.
    repository = a_repository()
    repository.read_file.side_effect = [FileNotFoundError("no such path"), SOME_SOURCE]
    model = a_model_that(
        asks_to_read("src/io_shop/spend_sumary.py"),
        asks_to_read(SOME_PATH),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.tools", logging.WARNING,
                                  "tool call failed",
                                  values={"tool": READ_FILE_TOOL},
                                  failure=FileNotFoundError)
        )


@pytest.mark.unit
def test_a_declined_fix_is_logged_as_a_warning_with_why_it_was_declined(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The one place the reason is said: what people read of a refusal is that
    # there was one.
    some_category = "cyber"
    model = _Model([ModelRefused("dont care", category=some_category)])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "model declined to write a fix",
                                  values={"category": some_category})
        )


@pytest.mark.unit
def test_an_answer_that_cannot_be_used_is_logged_as_an_error_in_the_adapters_words(
    caplog: pytest.LogCaptureFixture
) -> None:
    some_adapters_words = "the model did not complete its turn (stop_reason=some_ending)"
    model = _Model([AnswerMalformed(some_adapters_words)])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.ERROR,
                                  "model answer could not be used",
                                  values={"failure": some_adapters_words})
        )


@pytest.mark.unit
def test_an_answer_cut_short_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    # The most expensive way a fix can fail, billed in full for nothing.
    model = a_model_that_is_cut_short()

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "answer truncated")
        )


@pytest.mark.unit
def test_a_patch_whose_content_is_not_source_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Sent back and usually corrected, so a turn paid for and thrown away shows
    # nowhere but here.
    model = a_model_that(
        submits_a_fix_whose_content_is(A_PLACEHOLDER_WHERE_SOURCE_BELONGS),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "patch is not source", values={"paths": [SOME_PATH]})
        )


@pytest.mark.unit
def test_a_patch_holding_a_placeholder_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    model = a_model_that(
        submits_a_fix_whose_content_is(A_BARE_WORD),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "patch holds a placeholder", values={"paths": [SOME_PATH]})
        )


@pytest.mark.unit
def test_a_patch_leaving_code_out_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    repository = a_repository(whose_code_outside_is=_a_patch_leaving_out(SOME_NAME_LEFT_OUT))
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "patch leaves out what its files define",
                                  values={"paths": [SOME_PATH]})
        )


@pytest.mark.unit
def test_a_patch_bringing_no_test_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Sent back and usually corrected, so a turn paid for and thrown away shows
    # nowhere but here - as a patch that is not source does.
    model = a_model_that(
        submits_a_fix_bringing_no_test(),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "patch brings no test")
        )


@pytest.mark.unit
def test_a_fix_answered_more_than_once_in_a_turn_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    model = a_model_that(
        _all_in_one_turn(submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(ANOTHER_PATH)),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "fix answered more than once in a turn")
        )


@pytest.mark.unit
def test_code_outside_a_patch_that_could_not_be_read_is_logged_and_the_submission_asked(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Checked rather than blocked on: a read tier that could not fetch the
    # source is no reason to hold back a fix, and a check skipped is one only
    # this line says was skipped.
    repository = a_repository()
    repository.code_outside.side_effect = RuntimeError("no route to host")
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                      "code outside the patch could not be read"),
                _the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                    SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_an_empty_patch_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    model = a_model_that(
        submits_a_fix_touching(), submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "patch was empty")
        )


# ---- what it counts ----

# A fix sent back is usually right the next time, so a check that sends back too
# many reads, in any one walk, as a check doing its work. Only the count tells.


@pytest.mark.unit
@pytest.mark.parametrize(("refused", "check"), [
    pytest.param(lambda: submits_a_fix_touching(), NO_PATCH, id="no-files"),
    pytest.param(lambda: submits_a_fix_whose_content_is(A_PLACEHOLDER_WHERE_SOURCE_BELONGS),
                 NOT_SOURCE, id="not-source"),
    pytest.param(lambda: submits_a_fix_whose_content_is(A_BARE_WORD), PLACEHOLDER,
                 id="a-placeholder"),
    pytest.param(lambda: submits_a_fix_bringing_no_test(), NO_TEST, id="no-test"),
    pytest.param(lambda: submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
                 SPOKEN_OF_AS_A_GROUP, id="spoken-of-as-a-group"),
    pytest.param(lambda: _all_in_one_turn(submits_a_fix_touching(SOME_PATH),
                                          reports_nothing_to_change()),
                 GIVEN_MORE_THAN_ONCE, id="given-more-than-once")
])
def test_a_fix_sent_back_is_counted_once_under_the_check_that_sent_it_back(
        refused: Callable[[], Turn], check: str) -> None:
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    model = a_model_that(refused(), submits_a_fix_touching(SOME_PATH),
                         answers_it_works_on_its_own())
    rejected = _a_count_of_rejections()

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                rejected=rejected,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_rejections_counted_were(rejected, [check]))


@pytest.mark.unit
def test_a_fix_leaving_code_out_is_counted_under_that_check() -> None:
    repository = a_repository()
    repository.code_outside.side_effect = [_a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           _a_patch_leaving_out()]
    model = a_model_that(submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
                         answers_it_works_on_its_own())
    rejected = _a_count_of_rejections()

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                rejected=rejected,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_rejections_counted_were(rejected, [CODE_LEFT_OUT]))


@pytest.mark.unit
def test_a_fix_whose_explanation_is_flagged_is_counted_once_however_many_the_flags() -> None:
    # What is counted is an answer refused, not what was found wrong in it.
    model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
                         submits_a_fix_touching(SOME_PATH, explanation=SOME_REWRITTEN_EXPLANATION),
                         answers_it_works_on_its_own())
    rejected = _a_count_of_rejections()

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge_finding([SOME_FLAGGED_CLAIM, SOME_FLAGGED_CLAIM])),
                rejected=rejected
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_rejections_counted_were(rejected, [EXPLANATION_JUDGE]))


@pytest.mark.unit
def test_a_fix_no_check_sends_back_counts_no_rejection() -> None:
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    rejected = _a_count_of_rejections()

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=model.conversations,
                rejected=rejected
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(_the_rejections_counted_were(rejected, []))


def _a_count_of_rejections() -> Mock:
    rejected: Mock = create_autospec(CountsRejections, instance=True)

    return rejected


def _the_rejections_counted_were(rejected: Mock, checks: list[str]) -> Assertion[Any]:
    """That a fix was counted refused once under each of these, in this order, and
    under nothing else."""
    def assertion(_: Any) -> bool:
        expected = [call(THE_FIX, [check]) for check in checks]

        if rejected.call_args_list != expected:
            raise AssertionError(
                f"Expected the rejections counted to be {expected}, "
                f"got {rejected.call_args_list}.")

        return True

    return assertion


# ---- the judge of an explanation ----

# The explanation is the one part of a fix nothing runs, so a second model reads
# it against what Code-Fix was handed and read before it is asked its question.


@pytest.mark.unit
def test_a_fix_whose_explanation_is_flagged_is_sent_back_to_be_submitted_again() -> None:
    # Measured on nine recorded fixes, the judge caught every slip the reviews
    # had found. It goes back as a submission spoken of as a group does, with
    # each sentence flagged and why, and the question waits for the fix sent
    # again.
    a_model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_REWRITTEN_EXPLANATION),
        answers_it_works_on_its_own()
    )
    a_judge = a_judge_finding([SOME_FLAGGED_CLAIM])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_result_said(a_model, SOME_FLAGGED_CLAIM.quote),
                _a_result_said(a_model, SOME_FLAGGED_CLAIM.why),
                _a_result_said(a_model, SUBMIT_THE_FIX_AGAIN),
                _the_conversation_said(a_model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                _judged_only(a_judge, [SOME_FLAGGED_EXPLANATION]),
                _it_explained(SOME_REWRITTEN_EXPLANATION)
            )
        )


@pytest.mark.unit
def test_the_fix_submitted_again_is_the_one_proposed() -> None:
    # Submitted again whole, so what is opened is what was sent last - a patch
    # changed beside the corrected explanation included.
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
                           submits_a_fix_whose_content_is(SOME_OTHER_FIXED_SOURCE,
                                                          explanation=SOME_REWRITTEN_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([SOME_FLAGGED_CLAIM])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_patch_written_was(a_repo, {SOME_PATH: SOME_OTHER_FIXED_SOURCE,
                                                SOME_TEST_PATH: SOME_TEST_SOURCE}),
                _it_explained(SOME_REWRITTEN_EXPLANATION)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("judged_first_by", [
    pytest.param(lambda: a_judge_finding([]), id="the-judge-flagged-nothing"),
    pytest.param(lambda: a_judge_out_of_time(), id="the-judge-ran-out-of-time")
])
def test_a_submission_after_the_one_judged_is_never_judged(
        judged_first_by: Callable[[], Any]) -> None:
    # The judge is asked once a walk, whatever came back. A submission made
    # again while its question is open may fall in the answer's stretch, which
    # no bound applies to - and a claim flagged there has no call left to be
    # answered in, so the patch already asked about would be lost to it.
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = judged_first_by()

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _a_pull_request_was_opened(a_repo),
                _it_explained(SOME_FLAGGED_EXPLANATION)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("files", "explanation"), SUBMISSIONS_THEIR_FILES_SEND_BACK)
def test_a_submission_its_files_send_back_is_never_judged(
        files: list[dict[str, str]], explanation: str) -> None:
    # The judge reads the explanation of a patch that is going to be asked
    # about, after every check that could send it back: judged first, a patch
    # the checks then refuse was a judge's call paid for nothing. What the
    # checks said is Argus's, not a read, so the record leaves it out.
    a_repo = a_repository()
    a_model = a_model_that(
        _a_turn_calling(SUBMIT_TOOL_NAME, {
            SUMMARY_FIELD: DONT_CARE_SUMMARY,
            EXPLANATION_FIELD: explanation,
            FILES_FIELD: files
        }),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
        answers_it_works_on_its_own()
    )
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _a_pull_request_was_opened(a_repo),
                *(_the_record_judged_against_lacked(a_judge, said)
                  for said in [WHAT_NO_TEST_IS, WHAT_IS_NOT_SOURCE,
                               WHAT_A_PLACEHOLDER_IS])
            )
        )


@pytest.mark.unit
def test_a_fix_whose_explanation_the_judge_flags_nothing_in_is_asked_its_question() -> None:
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _a_result_said(a_model, THE_QUESTION_A_SUBMISSION_IS_ASKED),
                _it_explained(SOME_SOUND_EXPLANATION)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("explanation", [AN_EMPTY_EXPLANATION,
                                         AN_EXPLANATION_OF_QUOTE_MARKS_AND_A_DASH_ALONE],
                         ids=["empty", "quote-marks-and-a-dash-alone"])
def test_an_explanation_with_nothing_to_quote_is_never_judged_and_the_next_with_words_is(
        explanation: str) -> None:
    # No flag on it could be kept, since its quote would be in nothing, so the
    # judge's call would be paid for nothing. Skipped without spending the one
    # judging a walk has: it goes to the first submission with words in it.
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=explanation),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _a_result_said(a_model, THE_QUESTION_A_SUBMISSION_IS_ASKED),
                _it_explained(SOME_SOUND_EXPLANATION)
            )
        )


@pytest.mark.unit
def test_a_submission_in_the_room_an_explanation_with_nothing_to_quote_was_given_is_never_judged(
) -> None:
    # The first submission with words is judged only outside a stretch: one
    # sent in the room the empty one's question gave is asked its question,
    # which the walk has no call left to answer - so the walk ends unanswered
    # whatever a judge said of it, and its call would be paid for nothing.
    one_call = 1
    repository = a_repository()
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=AN_EMPTY_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION)
    )
    a_judge = a_judge_finding([SOME_FLAGGED_CLAIM])

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=one_call),
                    conversations=model.conversations,
                    judge=a_judge_for(a_judge),
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                the_error_mentioned(NEVER_ANSWERED_FOR),
                _judged_only(a_judge, []),
                _no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_judge_out_of_time_leaves_the_fix_unjudged_and_asks_its_question() -> None:
    # The walk's time ran out under the judge, not under Code-Fix: the patch is
    # written, and a judge with no time to read it is no reason to lose it. Its
    # question gets the room every question gets once the time is gone.
    some_seconds = 1_100.0
    a_clock = _Clock()
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own(),
                           clock=a_clock)
    a_judge = a_judge_running_out(some_seconds, on=a_clock)

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=a_model.conversations,
                now=a_clock.now,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_result_said(a_model, THE_QUESTION_A_SUBMISSION_IS_ASKED),
                _a_pull_request_was_opened(a_repo),
                _it_explained(SOME_SOUND_EXPLANATION),
                _the_model_was_given(a_model, [some_seconds, None])
            )
        )


@pytest.mark.unit
def test_a_fault_in_the_judge_s_own_code_reaches_the_caller() -> None:
    # Only the judge's running out is the walk's to absorb; a judge that did
    # not answer flags nothing on its own side. Anything else is a bug, and a
    # fix proposed past it would be one nobody checked.
    some_fault = ValueError("a fault in the judge's own code")
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_raising(some_fault)

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    conversations=a_model.conversations,
                    judge=a_judge_for(a_judge),
                    **a_repo.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                the_same_error_reached_the_caller(some_fault),
                _no_branch_was_written(a_repo)
            )
        )


@pytest.mark.unit
def test_a_fix_whose_code_outside_could_not_be_read_is_still_judged() -> None:
    # The group check is skipped when the code outside cannot be fetched, as
    # it is today; the judge reads only what Code-Fix read, which is all there.
    a_repo = a_repository()
    a_repo.code_outside.side_effect = RuntimeError("no route to host")
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _a_pull_request_was_opened(a_repo)
            )
        )


@pytest.mark.unit
def test_the_judge_is_given_the_time_the_walk_has_left() -> None:
    # Its call is one of the walk's, so no call outlasts the agent it is made
    # for - the judge's no more than Code-Fix's own.
    some_seconds = 1_100.0
    a_turn_s_seconds = some_seconds / 4
    a_clock = _Clock()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own(),
                           clock=a_clock, each_taking=a_turn_s_seconds)
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=a_model.conversations,
                now=a_clock.now,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_judge_was_given(a_judge, [some_seconds - a_turn_s_seconds])
        )


@pytest.mark.unit
def test_a_fix_whose_judging_ran_past_the_time_is_still_asked_its_question() -> None:
    # The room for the answer is reckoned once the judge is done: reckoned
    # before, a submission inside the bound when it arrived and past it once
    # judged gets no room, and a written fix ends unasked.
    some_seconds = 1_100.0
    a_clock = _Clock()
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own(),
                           clock=a_clock)
    a_judge = a_judge_taking(some_seconds, on=a_clock, finding=[])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=a_model.conversations,
                now=a_clock.now,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_pull_request_was_opened(a_repo),
                _the_model_was_given(a_model, [some_seconds, None])
            )
        )


@pytest.mark.unit
def test_a_flagged_fix_whose_judging_ran_past_the_time_is_still_submitted_again() -> None:
    # The stretch for a fix sent back is reckoned once the judge is done, as
    # the answer's is: reckoned before, a submission inside the bound when it
    # arrived and past it once judged has no call to be sent again in.
    some_seconds = 1_100.0
    a_clock = _Clock()
    a_repo = a_repository()
    a_model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_REWRITTEN_EXPLANATION),
        answers_it_works_on_its_own(),
        clock=a_clock
    )
    a_judge = a_judge_taking(some_seconds, on=a_clock, finding=[SOME_FLAGGED_CLAIM])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=a_model.conversations,
                now=a_clock.now,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_pull_request_was_opened(a_repo),
                _it_explained(SOME_REWRITTEN_EXPLANATION),
                _the_model_was_given(a_model, [some_seconds, None, None])
            )
        )


@pytest.mark.unit
def test_the_judge_reads_the_opening_whole_and_all_code_fix_did_after_it() -> None:
    # Whole and in order: the investigation as Code-Fix was handed it - the
    # first message entire, what the finding rests on and the leads beside it
    # included - each file as the model was sent it, the patch, and the
    # instruction the explanation was written under. A sentence the opening
    # said, or the instruction asked for, is then read as such.
    some_evidence = f"division by zero at {SOME_PATH}:2"
    a_hypothesis_with_evidence = a_hypothesis("the monthly spend figure divides by an empty month",
                                              some_evidence)
    a_lead = _a_lead("the kuki flag was flipped at noon")
    a_model = a_model_that(asks_to_read(SOME_PATH),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                a_hypothesis_with_evidence, DONT_CARE_INCIDENT,
                **_asked_with(leads=lambda: [a_lead])
            )
        ) \
        .then(
            all_of(
                _the_record_judged_against_held_the_opening(a_judge, a_model),
                _the_record_judged_against_held(a_judge, [
                    a_hypothesis_with_evidence.summary,
                    some_evidence,
                    a_lead.text,
                    THE_LINE_ONLY_THE_READ_HOLDS,
                    THE_LINE_PATCHED,
                    SUBMIT_FIX.properties[EXPLANATION_FIELD][DESCRIPTION_KEY]
                ])
            )
        )


@pytest.mark.unit
def test_the_judge_reads_every_read_of_the_walk_in_the_order_it_was_made() -> None:
    # Every read, not only the files and not only the last turn's: where a
    # search said a name is used is as much what the explanation may rest on
    # as a file read whole, and a read two turns back is as much in the record
    # as the one just made.
    some_query = "monthly_spend"
    some_found = f"{SOME_PATH}:8: month = account.month"
    a_repo = a_repository(where=[some_found])
    a_model = a_model_that(asks_to_read(SOME_PATH),
                           asks_to_search_for(some_query),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_record_judged_against_held(a_judge, [THE_LINE_ONLY_THE_READ_HOLDS, some_query,
                                                      some_found])
        )


@pytest.mark.unit
def test_the_judge_reads_every_lead_handed_before_the_submission_once_in_order() -> None:
    # Each lead as Code-Fix was handed it - what the investigation made of it,
    # then its words - in the order handed, and each once: the opening's in the
    # opening, the rest under their heading. One that rode the submission's own
    # reply reached Code-Fix after the explanation was written, so nothing in
    # it can be what a claim rests on.
    some_reason = "the deploy history agrees"
    a_lead_at_the_opening = _a_lead("the kuki flag was flipped at noon")
    a_lead_after_the_words = _a_lead("the buki deploy went out at noon too",
                                     Weighing(standing=Standing.SUPPORTED, reason=some_reason))
    a_lead_after_the_read = _a_lead("the cache was flushed at five past")
    a_lead_after_the_submission = _a_lead("the shop's own page was slow at ten past")
    a_model = a_model_that(says_only(DONT_CARE_WHAT_IT_SAID),
                           asks_to_read(SOME_PATH),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **_asked_with(
                    leads=_a_thread_answering(
                        [a_lead_at_the_opening],
                        [a_lead_at_the_opening, a_lead_after_the_words],
                        [a_lead_at_the_opening, a_lead_after_the_words, a_lead_after_the_read],
                        [a_lead_at_the_opening, a_lead_after_the_words, a_lead_after_the_read,
                         a_lead_after_the_submission]
                    )
                )
            )
        ) \
        .then(
            all_of(
                _the_record_judged_against_held(a_judge, [
                    THE_LINE_ONLY_THE_READ_HOLDS,
                    THE_LEADS_HEADING,
                    f"- written at {to_iso(a_lead_after_the_words.written_at)} - the "
                    f"investigation found it {Standing.SUPPORTED.value}: {some_reason}\n"
                    f"{a_lead_after_the_words.text}",
                    WHAT_AN_UNWEIGHED_LEAD_IS_CALLED,
                    a_lead_after_the_read.text,
                    THE_LINE_PATCHED
                ]),
                _the_record_judged_against_held_once(a_judge, a_lead_at_the_opening.text),
                _the_record_judged_against_held_once(a_judge, a_lead_after_the_words.text),
                _the_record_judged_against_held_once(a_judge, a_lead_after_the_read.text),
                _the_record_judged_against_lacked(a_judge, fenced(a_lead_after_the_words.text)),
                _the_record_judged_against_lacked(a_judge, a_lead_after_the_submission.text)
            )
        )


@pytest.mark.unit
def test_the_judge_does_not_read_what_an_answer_nobody_asked_for_was_told() -> None:
    # Only the reads are in the record: what an answer to no question is told
    # is Argus's word, not something Code-Fix read - as the prototype measured.
    a_model = a_model_that(answers_it_works_on_its_own(),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _a_result_said(a_model, NO_QUESTION_IS_OPEN),
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _the_record_judged_against_lacked(a_judge, NO_QUESTION_IS_OPEN)
            )
        )


@pytest.mark.unit
def test_the_judge_reads_a_file_withheld_as_the_model_was_told_it() -> None:
    # What the model was sent, not what the read tier answered: a file
    # withheld for room is one the model never saw, and a claim about it is
    # one the record does not support. Under the heading of an answer, not
    # numbered as the file's lines - the notice is no line of the file.
    the_answer_s_heading = f"{READ_FILE_TOOL.upper()} ANSWER for {SOME_PATH!r}:"
    a_generous_number_of_calls = 99
    a_costly_read = 3_000
    some_room_for_what_it_is_sent = 500
    a_line_of_the_source = "total += item.price"
    a_source_larger_than_the_room = f"{a_line_of_the_source}\n" * some_room_for_what_it_is_sent
    a_repo = a_repository(whose_source_is=a_source_larger_than_the_room)
    a_model = a_model_that(asks_to_read(SOME_PATH, costing=a_costly_read),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(
                    max_tool_calls=a_generous_number_of_calls,
                    max_tokens=2 * a_costly_read + some_room_for_what_it_is_sent
                ),
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_record_judged_against_held(a_judge, [the_answer_s_heading,
                                                          THE_ANSWER_WITHHELD]),
                _the_record_judged_against_lacked(a_judge, a_line_of_the_source)
            )
        )


@pytest.mark.unit
def test_the_judge_is_built_for_this_incident_and_what_records_its_calls() -> None:
    # Its calls are this incident's spend, filed with the rest of the fix's.
    some_incident_id = "an-incident-being-fixed"
    a_recorder = create_autospec(Recorder, instance=True)
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    a_judge_for_the_incident = a_judge_for(a_judge_finding([]))

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                recorder=a_recorder,
                judge=a_judge_for_the_incident
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, some_incident_id, **_asked_with()
            )
        ) \
        .then(
            _the_judge_was_built_for(a_judge_for_the_incident, some_incident_id, a_recorder)
        )


@pytest.mark.unit
def test_a_submission_made_as_the_fix_stops_being_wanted_is_never_judged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A turn in flight comes back and is recorded; nothing after it is asked
    # for - the judge's call included, which would be paid for on a fix nobody
    # wants any more. The submission is asked its question as any other is,
    # and the walk stops before the next turn, logged as every such stop is.
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO))
        ) \
        .when(
            attempting(
                lambda: _a_code_fix(
                    conversations=a_model.conversations,
                    judge=a_judge_for(a_judge),
                    **a_repo.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **_asked_with(still_wanted=_wanted_for(asks=1))
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixStopped),
                _judged_only(a_judge, []),
                _no_branch_was_written(a_repo),
                one_record_was_logged(caplog, "codefix_agent.proposing", logging.INFO,
                                      "fix stopped, incident no longer wanted")
            )
        )


@pytest.mark.unit
def test_a_submission_its_judge_sends_back_is_logged_as_the_judge_s(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A line of its own, not the group check's: a reader of the log is told
    # which of the two sent the explanation back, as the model is.
    a_model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_REWRITTEN_EXPLANATION),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge_finding([SOME_FLAGGED_CLAIM]))
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                      "explanation sent back by its judge"),
                _nothing_was_logged_saying(
                    caplog, "explanation speaks of code outside the patch as a group")
            )
        )


@pytest.mark.unit
def test_a_submission_the_group_check_sends_back_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A model's answer asked for again, as every other submission sent back is.
    a_repo = a_repository(
        holding=[SOME_PATH, SOME_READER, SOME_CHECKER],
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={})
    )
    a_model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                  "explanation speaks of code outside the patch as a group")
        )


@pytest.mark.unit
def test_a_fix_that_ran_out_between_two_turns_is_logged_with_the_bounds_it_reached(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Which bound, because each is widened in a place of its own.
    one_call = 1
    a_model = a_model_that(asks_to_list_files())

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    **a_configuration(max_tool_calls=one_call),
                    conversations=a_model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                      "fix ran out of budget",
                                      values={"bounds": [THE_TOOL_CALL_BOUND]})
            )
        )


@pytest.mark.unit
def test_a_fix_out_of_time_inside_a_call_is_logged_with_the_bounds_it_reached(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The time, with no bound reached by the budget's own clock: the call was
    # cut, or a retry could not be waited for.
    a_model = a_model_that(OutOfTime(DONT_CARE_REASON))

    Scenario() \
        .when(
            attempting(
                lambda: _a_code_fix(
                    conversations=a_model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(FixNotAnswered),
                one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                      "fix ran out of time while the model was asked",
                                      values={"bounds": [THE_TIME_BOUND]})
            )
        )


@pytest.mark.unit
def test_a_submission_its_judge_ran_out_of_time_on_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Asked and opened unjudged, and a check skipped is one only this line
    # says was skipped.
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge_out_of_time()),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                one_record_was_logged(caplog, "codefix_agent.proposing", logging.WARNING,
                                      "explanation went unjudged, out of time"),
                _a_pull_request_was_opened(a_repo)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("a_judge_reading_nothing", "why"), [
    pytest.param(lambda: a_judge_finding(None), THE_JUDGE_DID_NOT_ANSWER, id="did-not-answer"),
    pytest.param(lambda: a_judge_out_of_time(), NO_TIME_WAS_LEFT, id="out-of-time")
])
def test_a_pull_request_whose_explanation_its_judge_never_read_says_so_and_why(
        a_judge_reading_nothing: Callable[[], Any], why: str) -> None:
    # It is opened all the same, and whoever approves it reads the explanation
    # as one that was checked unless they are told it was not.
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge_reading_nothing()),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _the_proposal_explained(a_repo, SOME_SOUND_EXPLANATION),
                _the_pull_request_said_it_was_not_checked(a_repo, why)
            )
        )


@pytest.mark.unit
def test_a_pull_request_whose_rewrite_came_past_the_budget_says_nobody_checked_it() -> None:
    # The first submission is sent back by the group check on the last call, so
    # no judge read it, and its rewrite falls where none is asked: a claim found
    # wrong there would have no call left to be corrected in.
    one_call = 1
    a_repo = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding()

    Scenario() \
        .when(
            lambda: _a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _judged_only(a_judge, []),
                _the_proposal_explained(a_repo, SOME_SOUND_EXPLANATION),
                _the_pull_request_said_it_was_not_checked(a_repo, PAST_THE_BUDGET)
            )
        )


@pytest.mark.unit
def test_a_pull_request_submitted_again_after_a_silent_judge_says_nobody_checked_it() -> None:
    # The judge is asked once a walk, so the fix sent in the first one's place
    # is not judged either, and the reason is still the first ask's.
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           submits_a_fix_touching(SOME_PATH,
                                                  explanation=SOME_REWRITTEN_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding(None)

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            all_of(
                _judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                _the_proposal_explained(a_repo, SOME_REWRITTEN_EXPLANATION),
                _the_pull_request_said_it_was_not_checked(a_repo, THE_JUDGE_DID_NOT_ANSWER)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("submitted_first", "submitted_again", "finding"), [
    pytest.param(lambda: submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
                 lambda: submits_a_fix_touching(SOME_PATH, explanation=SOME_REWRITTEN_EXPLANATION),
                 [SOME_FLAGGED_CLAIM], id="rewritten-after-its-flags"),
    pytest.param(lambda: submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
                 lambda: submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
                 [SOME_FLAGGED_CLAIM], id="sent-again-with-its-flags"),
    pytest.param(lambda: submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                 lambda: submits_a_fix_touching(SOME_PATH, explanation=SOME_REWRITTEN_EXPLANATION),
                 [], id="other-words-than-it-found-sound"),
    pytest.param(lambda: submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                 lambda: submits_a_fix_whose_content_is(ANOTHER_FIXED_SOURCE,
                                                        explanation=SOME_SOUND_EXPLANATION),
                 [], id="another-patch-under-the-words-it-found-sound")
])
def test_a_pull_request_whose_fix_was_submitted_again_after_its_check_says_so(
        submitted_first: Callable[[], Turn],
        submitted_again: Callable[[], Turn],
        finding: list[FlaggedClaim]) -> None:
    # The judge is asked once a walk, so what is published is not what it found
    # sound - and most fixes are sent back by it. Whoever approves one is told, and
    # it is judged no second time.
    a_repo = a_repository()
    a_judge = a_judge_finding(finding)
    a_model = a_model_that(submitted_first(), submitted_again(), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_pull_request_said_it_was_not_checked(a_repo, SUBMITTED_AGAIN_SINCE)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("explanations", "findings"), [
    pytest.param([SOME_SOUND_EXPLANATION], [[]], id="flagged-nothing"),
    pytest.param([SOME_SOUND_EXPLANATION, SOME_SOUND_EXPLANATION], [[]],
                 id="submitted-again-unchanged"),
    pytest.param([AN_EMPTY_EXPLANATION], [], id="nothing-to-read"),
    pytest.param([AN_EXPLANATION_OF_QUOTE_MARKS_AND_A_DASH_ALONE], [], id="no-words-to-read")
])
def test_a_pull_request_says_nothing_of_the_check_where_its_fix_was_found_sound_or_has_no_words(
        explanations: list[str], findings: list[list[FlaggedClaim]]) -> None:
    # What is published is what the judge read, and it flagged nothing in it. And
    # an explanation with no words has none left unchecked.
    a_repo = a_repository()
    a_model = a_model_that(*(submits_a_fix_touching(SOME_PATH, explanation=explanation)
                             for explanation in explanations),
                           answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: _a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge_finding(*findings)),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **_asked_with()
            )
        ) \
        .then(
            _the_pull_request_said_nothing_of_the_check(a_repo)
        )


def a_judge_finding(*finding: list[FlaggedClaim] | None) -> Any:
    """A judge of a submission's explanation, finding these claims unsupported
    in each explanation it is handed, in turn - `None`, not answering.

    Runs out past them with an error saying so, as `_Model` does: an
    explanation judged more times than a test scripted is a loop that judged
    when it should not have.
    """
    return create_autospec(ExplanationJudge, instance=True,
                           side_effect=[*finding, _judged_too_often()])


def a_judge_out_of_time() -> Any:
    """A judge whose call the walk's time ran out under."""
    return create_autospec(ExplanationJudge, instance=True,
                           side_effect=[OutOfTime(DONT_CARE_REASON), _judged_too_often()])


def a_judge_taking(seconds: float, *, on: _Clock, finding: list[FlaggedClaim]) -> Any:
    """A judge finding these claims unsupported, whose judging moves `on`
    forward by `seconds`."""
    def judging(explanation: str, *, record: str, within: float | None) -> list[FlaggedClaim]:
        on.reading += seconds

        return finding

    return create_autospec(ExplanationJudge, instance=True, side_effect=judging)


def a_judge_running_out(seconds: float, *, on: _Clock) -> Any:
    """A judge the walk's time runs out under: its judging moves `on` forward
    by `seconds`, then ends as a call past its deadline does."""
    def judging(explanation: str, *, record: str, within: float | None) -> list[FlaggedClaim]:
        on.reading += seconds

        raise OutOfTime(DONT_CARE_REASON)

    return create_autospec(ExplanationJudge, instance=True, side_effect=judging)


def a_judge_raising(fault: Exception) -> Any:
    """A judge whose own code fails with `fault`."""
    return create_autospec(ExplanationJudge, instance=True, side_effect=[fault])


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


def _judged_only(judge: Any, explanations: list[str]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        judged = [_the_explanation_judged(asked) for asked in judge.call_args_list]

        if judged != explanations:
            raise AssertionError(
                f"Expected the judge handed only {explanations}, and it was handed {judged}")

        return True

    return assertion


def _the_judge_was_given(judge: Any, withins: list[float | None]) -> Assertion[Any]:
    """How long each call to the judge was given, in order."""
    def assertion(_: Any) -> bool:
        given = [asked.kwargs.get("within") for asked in judge.call_args_list]

        if given != withins:
            raise AssertionError(
                f"Expected the judge given {withins} seconds, and it was given {given}")

        return True

    return assertion


def _the_one_record_judged_against(judge: Any) -> str:
    """The record the judge's one call was handed, or an error saying it was
    called other than once."""
    records = [asked.kwargs["record"] for asked in judge.call_args_list]

    if len(records) != 1:
        raise AssertionError(
            f"Expected one explanation judged, and the judge was asked [{len(records)}] "
            f"times, against {records}")

    return str(records[0])


def _the_record_judged_against_held(judge: Any, expected: list[str]) -> Assertion[Any]:
    """The one record the judge was handed holds each of `expected`, in that
    order - every one out of place said at once."""
    def assertion(_: Any) -> bool:
        record = _the_one_record_judged_against(judge)
        at = 0
        missing: list[str] = []

        for text in expected:
            found = record.find(text, at)

            if found < 0:
                missing.append(text)
            else:
                at = found + len(text)

        if missing:
            raise AssertionError(
                f"Expected the record judged against to hold each of {expected} in that "
                f"order, and {missing} were not found after the ones before them in "
                f"[{record}].")

        return True

    return assertion


def _the_record_judged_against_held_the_opening(judge: Any, model: _Model) -> Assertion[Any]:
    """The one record the judge was handed holds the model's first message
    whole, as it was sent."""
    def assertion(_: Any) -> bool:
        record = _the_one_record_judged_against(judge)
        opening = model.what_it_was_told_first()

        if not opening or opening not in record:
            raise AssertionError(
                f"Expected the record judged against to hold the opening [{opening}] "
                f"whole, and it was [{record}].")

        return True

    return assertion


def _the_record_judged_against_held_once(judge: Any, text: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        record = _the_one_record_judged_against(judge)
        counted = record.count(text)

        if counted != 1:
            raise AssertionError(
                f"Expected the record judged against to hold [{text}] once, and it held it "
                f"[{counted}] times, in [{record}].")

        return True

    return assertion


def _the_record_judged_against_lacked(judge: Any, unwanted: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        records = [asked.kwargs["record"] for asked in judge.call_args_list]
        holding = [index for index, record in enumerate(records) if unwanted in record]

        if holding:
            raise AssertionError(
                f"Expected no record judged against to hold [{unwanted}], and of the "
                f"[{len(records)}] judged, those at {holding} held it.")

        return True

    return assertion


def _the_judge_was_built_for(judge_for: Any, incident_id: str,
                             recorder: Recorder) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        built = [asked.args for asked in judge_for.call_args_list]

        if built != [(incident_id, recorder)]:
            raise AssertionError(
                f"Expected the judge built once, for [{incident_id}] with the recorder "
                f"[{recorder}], and it was built for {built}")

        return True

    return assertion


def _nothing_was_logged_saying(captured: pytest.LogCaptureFixture,
                               message: str) -> Assertion[Any]:
    """No record said `message`: a line kept for one event is not borrowed by
    another."""
    def assertion(_: Any) -> bool:
        said = [record for record in captured.records if record.getMessage() == message]

        if said:
            raise AssertionError(
                f"Expected nothing logged saying [{message}], and [{len(said)}] records "
                f"said it.")

        return True

    return assertion
