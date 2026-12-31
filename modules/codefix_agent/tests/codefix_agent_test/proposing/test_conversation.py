"""The conversation a fix is written in: the model reads as much of the repository as it needs
and submits a patch, is asked about it, has it judged, and runs out.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping
from typing import Any, Final
from unittest.mock import Mock, call, create_autospec

import pytest
from agent_runtime import (
    AnswerMalformed,
    AnswerTruncated,
    Ask,
    CountsRejections,
    FlaggedClaim,
    ModelRefused,
    OutOfTime,
    ToolCall,
    ToolDefinition,
    ToolResults,
    Turn,
    fenced,
)
from argus_testkit.assertions import Assertion, all_of, the_same_error_reached_the_caller
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting, calling
from codefix_agent.judging import ExplanationJudge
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
from codefix_agent.tools import PATH_ARGUMENT, READ_FILE_TOOL, READ_TIER_HELD
from conversation_contract import Leads, Standing, ThreadMessage, Weighing
from core import to_iso
from fix_contract import CodeOutsideThePatch, Declined, FixAnswer, NotAnswered, ProposedFix, Stopped
from target_repository import CodeSearch

from codefix_agent_test.framework.incident import (
    DONT_CARE_HYPOTHESIS,
    DONT_CARE_INCIDENT,
    WHAT_AN_UNWEIGHED_LEAD_IS_CALLED,
    a_hypothesis,
    a_lead,
)
from codefix_agent_test.framework.proposing import (
    A_BARE_WORD,
    A_PLACEHOLDER_WHERE_SOURCE_BELONGS,
    AN_EMPTY_EXPLANATION,
    AN_EXPLANATION_OF_QUOTE_MARKS_AND_A_DASH_ALONE,
    ANOTHER_FIXED_SOURCE,
    ANOTHER_NAME_LEFT_OUT,
    DONT_CARE_EXPLANATION,
    DONT_CARE_REASON,
    DONT_CARE_SUMMARY,
    NO_TOKENS,
    ROOM_TO_SPARE_IN_SECONDS,
    SOME_CHECKER,
    SOME_FIXED_SOURCE,
    SOME_FLAGGED_CLAIM,
    SOME_FLAGGED_EXPLANATION,
    SOME_GROUP,
    SOME_NAME_LEFT_OUT,
    SOME_READER,
    SOME_REWRITTEN_EXPLANATION,
    SOME_SOUND_EXPLANATION,
    SOME_SOURCE,
    SOME_TEST_PATH,
    SOME_TEST_SOURCE,
    SOME_USE,
    SOME_WHY_IT_IS_UNSUPPORTED,
    SPOKEN_OF_TOGETHER,
    THE_QUESTION_A_SUBMISSION_IS_ASKED,
    WHAT_A_PLACEHOLDER_IS,
    WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS,
    WHAT_IS_NOT_SOURCE,
    WHAT_LEAVING_CODE_OUT_IS,
    WHAT_NO_TEST_IS,
    Clock,
    Model,
    Repository,
    a_code_fix,
    a_configuration,
    a_judge_finding,
    a_judge_for,
    a_judge_out_of_time,
    a_model_that,
    a_patch_leaving_out,
    a_pull_request_was_opened,
    a_repository,
    a_result_said,
    a_turn_calling,
    answers_it_needs_code_outside,
    answers_it_works_on_its_own,
    asked_with,
    asks_to_list_files,
    asks_to_read,
    asks_to_search_by_meaning_for,
    asks_to_search_for,
    it_came_back_needing_code_outside,
    it_explained,
    judged_only,
    no_branch_was_written,
    nothing_was_proposed,
    reports_nothing_to_change,
    submits_a_fix_bringing_no_test,
    submits_a_fix_touching,
    submits_a_fix_whose_content_is,
    the_answer_says,
    the_answer_was,
    the_conversation_said,
    the_head_was_read_of,
    the_model_was_told,
    the_patch_written_was,
    wanted_for,
)
from codefix_agent_test.framework.repository import (
    SOME_HEAD_OF_THE_BRANCH,
    SOME_PATH,
    SOME_REVISION_THAT_RAN,
    WHAT_RAN,
)

# Where each part of the proposal logs from.
THE_CONVERSATION = "codefix_agent.proposing.conversation"
THE_JUDGING = "codefix_agent.proposing.judged_once"

# Another file a fix might touch.
ANOTHER_PATH = "src/io_shop/spend_page.py"

# How a fix that ran out says so, restated from what a reader is told: which
# bound, and whether a submission was waiting on its answer.
RAN_OUT_OF_TIME_BEFORE_SUBMITTING = (
    "the agent read until it ran out of time without submitting a fix"
)
NEVER_ANSWERED_FOR = "never said whether it needs code outside the repository"
# How each bound is named to a reader, in the log as in the failure.
THE_TOOL_CALL_BOUND = "tool calls"
THE_TIME_BOUND = "time"

# The words the warning has to carry, not the sentence it carries them in -
# a test pinning the whole wording breaks whenever the prose is improved,
# and what matters is that the model was told which turn it is on.
THE_LAST_CALL_WARNING = "last call"

# What a result too large for the room the run has left is answered with -
# words rather than the sentence, for the reason the warning above pins words.
THE_ANSWER_WITHHELD = "too large to send"

# What an answer nobody asked for is told, and a call sent beside the submission whose
# question is still open - words rather than sentences, for the reason the warning above
# pins words.
NO_QUESTION_IS_OPEN = "no question is open"
NOT_RUN_UNTIL_ANSWERED = "answer the question first"

# What a call sent beside a submission sent back is told - words rather than
# sentences, for the reason the warning above pins words.
NOT_RUN_UNTIL_SUBMITTED_AGAIN = "submit again first"

# How the adapter says a turn that ran out of room, in its own words - which
# are the vendor's stop reason and nothing a reader of the incident can use.
WHAT_A_TURN_CUT_SHORT_IS_SAID_AS = "the model did not complete its turn (stop_reason=max_tokens)"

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

# What each call that ends the fix is told in a turn that ended it more than once.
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
def test_a_lead_written_while_the_fix_is_worked_out_rides_on_the_next_result() -> None:
    # A person writes while the model reads, and what they wrote reaches it
    # between two turns - never inside one, and never left for a fix there may
    # never be another of.
    a_late_lead = a_lead("the buki deploy went out at noon too")
    model = a_model_that(
        asks_to_list_files(), submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(leads=_leads_arriving_after(1, [a_late_lead]))
            )
        ) \
        .then(
            all_of(
                _the_opening_did_not_say(model, a_late_lead.text),
                a_result_said(model, a_late_lead.text),
                # Said as the opening says one, not handed on bare.
                a_result_said(model, WHAT_AN_UNWEIGHED_LEAD_IS_CALLED)
            )
        )


@pytest.mark.unit
def test_a_lead_is_shown_once_however_often_the_thread_is_asked() -> None:
    # The thread is asked before every turn and answers with every lead it
    # holds. Shown each time, one lead would read as somebody saying it again
    # and again.
    some_lead = a_lead("the kuki flag was flipped at noon")
    model = a_model_that(
        asks_to_list_files(),
        asks_to_read(SOME_PATH),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with(leads=lambda: [some_lead])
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
    a_late_lead = a_lead("the buki deploy went out at noon too")
    model = a_model_that(
        says_only("some thinking aloud"),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(leads=_leads_arriving_after(1, [a_late_lead]))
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, "src/io_shop/spend_summary.py"),
                the_model_was_told(model, "README.md")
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(the_model_was_told(model, where_the_flag_is))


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
            lambda: a_code_fix(
                **a_configuration(base_branch=the_deployed_branch),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_head_was_read_of(repository, the_deployed_branch),
                _the_search_was_made_at(repository, SOME_HEAD_OF_THE_BRANCH)
            )
        )


def _the_search_was_made_at(repository: Repository,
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(the_model_was_told(model, the_passage))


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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(the_model_was_told(model, "reads like that"))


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
            lambda: a_code_fix(
                **a_configuration(base_branch=the_deployed_branch),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_head_was_read_of(repository, the_deployed_branch),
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, "no route to the store"),
                a_pull_request_was_opened(repository)
            )
        )


def _the_meaning_search_was_made_at(repository: Repository,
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


def _the_model_was_not_told(model: Model, said: str) -> Assertion[Any]:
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, SOME_SOURCE)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(deployed=WHAT_RAN)
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, SOME_SOURCE),
                the_model_was_told(model, SOME_REVISION_THAT_RAN)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_pull_request_was_opened(repository)
            )
        )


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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_result_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED),
                a_pull_request_was_opened(repository),
                _it_came_back_needing_no_code_outside()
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, NO_QUESTION_IS_OPEN),
                no_branch_was_written(repository)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, NO_QUESTION_IS_OPEN),
                no_branch_was_written(repository),
                it_came_back_needing_code_outside()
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                nothing_was_proposed(),
                no_branch_was_written(repository),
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=2),
                the_patch_written_was(repository, {SOME_PATH: some_second_source,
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(a_pull_request_was_opened(repository))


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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_each_turn_is_given_the_time_the_budget_has_left() -> None:
    # Between turns alone, one call could outlast the whole bound.
    some_seconds = 1_100.0
    model = a_model_that(reports_nothing_to_change())

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=model.conversations,
                now=Clock().now
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(_the_model_was_given(model, [some_seconds]))


@pytest.mark.unit
def test_a_fix_submitted_as_the_time_runs_out_is_asked_about_with_no_bound() -> None:
    # The question's call is granted past every bound, so the budget's time,
    # already spent, is no bound on it - and a deadline behind it would end a
    # submitted fix unasked.
    some_seconds = 1_100.0
    clock = Clock()
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own(),
                         clock=clock, each_taking=some_seconds)

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=model.conversations,
                now=clock.now,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_pull_request_was_opened(repository),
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
    clock = Clock()
    repository = a_repository()
    model = a_model_that(OutOfTime(DONT_CARE_REASON), clock=clock, each_taking=each_taking)

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=model.conversations,
                now=clock.now,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                the_answer_says(RAN_OUT_OF_TIME_BEFORE_SUBMITTING),
                no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_out_of_time_while_its_question_is_open_was_never_answered_for() -> None:
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH), OutOfTime(DONT_CARE_REASON))

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                the_answer_says(NEVER_ANSWERED_FOR),
                no_branch_was_written(repository)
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                no_branch_was_written(repository)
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                **a_configuration(retrieval=retrieval),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=2),
                a_pull_request_was_opened(repository)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, NOT_RUN_UNTIL_ANSWERED),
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=three_calls),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                _the_model_was_not_told(model, THE_LAST_CALL_WARNING),
                a_pull_request_was_opened(repository)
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=3),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                no_branch_was_written(repository)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(still_wanted=wanted_for(asks=1))
            )
        ) \
        .then(
            all_of(
                the_answer_was(Stopped),
                no_branch_was_written(repository)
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
                lambda: a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **asked_with(still_wanted=wanted_for(asks=1))
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_CONVERSATION, logging.INFO,
                                  "fix stopped, incident no longer wanted")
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            the_answer_was(Declined)
        )


@pytest.mark.unit
def test_a_declined_fix_carries_none_of_the_adapters_words() -> None:
    # A refusal comes with no words of the model's, only the adapter's stop
    # reason - and that reached the walk, Slack and the postmortem as
    # "(stop_reason=refusal)".
    some_adapters_words = "the model did not complete its turn (stop_reason=refusal)"
    model = Model([ModelRefused(some_adapters_words)])

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(all_of(
            the_answer_was(Declined),
            _the_answer_does_not_say(some_adapters_words)
        ))


@pytest.mark.unit
def test_an_answer_that_cannot_be_used_is_a_fix_that_did_not_finish() -> None:
    # Not a verdict on the code, which nobody finished reading, and not the
    # adapter's words, which reach the walk, Slack and the postmortem.
    some_adapters_words = "the model did not complete its turn (stop_reason=some_ending)"
    model = Model([AnswerMalformed(some_adapters_words)])

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(all_of(
            the_answer_was(NotAnswered),
            the_answer_says("could not be used"),
            _the_answer_does_not_say(some_adapters_words)
        ))


@pytest.mark.unit
def test_an_answer_cut_short_carries_none_of_the_adapters_words() -> None:
    # The bound that ran out is the one thing to say, and the adapter's stop
    # reason after it said that again in the vendor's vocabulary.
    model = a_model_that_is_cut_short()

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(all_of(
            the_answer_was(NotAnswered),
            the_answer_says("the fix did not fit in the room the model had to write it"),
            _the_answer_does_not_say(WHAT_A_TURN_CUT_SHORT_IS_SAID_AS)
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            the_answer_was(NotAnswered)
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
            lambda: a_code_fix(
                **a_configuration(
                    max_tool_calls=a_generous_number_of_calls,
                    max_tokens=some_token_bound
                ),
                conversations=model.conversations
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            the_answer_was(NotAnswered)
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
                lambda: a_code_fix(
                    **a_configuration(max_tool_calls=two_calls),
                    conversations=model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
                )
            )
        ) \
        .then(
            the_model_was_told(model, THE_LAST_CALL_WARNING)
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
                lambda: a_code_fix(
                    **a_configuration(
                        max_tool_calls=a_generous_number_of_calls,
                        max_tokens=barely_two_reads
                    ),
                    conversations=model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
                )
            )
        ) \
        .then(
            the_model_was_told(model, THE_LAST_CALL_WARNING)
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
    model = Model([asks_to_read(SOME_PATH, costing=a_costly_read),
                   ModelRefused(dont_care_refusal)])

    Scenario() \
        .when(
            attempting(
                lambda: a_code_fix(
                    **a_configuration(
                        max_tool_calls=a_generous_number_of_calls,
                        max_tokens=2 * a_costly_read + some_room_for_what_it_is_sent
                    ),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
                )
            )
        ) \
        .then(
            all_of(
                a_result_said(model, THE_ANSWER_WITHHELD),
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
    model = Model([submits_a_fix_bringing_no_test().model_copy(
                        update={"input_tokens": a_costly_turn}),
                   ModelRefused(dont_care_refusal)])

    Scenario() \
        .when(
            attempting(
                lambda: a_code_fix(
                    **a_configuration(
                        max_tool_calls=a_generous_number_of_calls,
                        max_tokens=2 * a_costly_turn
                    ),
                    conversations=model.conversations
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
                )
            )
        ) \
        .then(
            all_of(
                a_result_said(model, WHAT_NO_TEST_IS),
                _the_model_was_not_told(model, THE_ANSWER_WITHHELD)
            )
        )


@pytest.mark.unit
def test_a_submission_sent_back_for_its_files_may_still_be_sent_back_for_its_words() -> None:
    # One check spends nothing of another's: the first says nothing of the
    # explanation, so the rewrite's is read as a first one's is.
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    repository.code_outside.side_effect = [a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           a_patch_leaving_out(), a_patch_leaving_out()]
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_conversation_said(model, WHAT_LEAVING_CODE_OUT_IS, times=1),
                the_conversation_said(model, SPOKEN_OF_TOGETHER, times=1),
                a_pull_request_was_opened(repository)
            )
        )


@pytest.mark.unit
def test_a_submission_leaving_code_out_on_the_last_call_is_still_rewritten_and_asked() -> None:
    # The rewrite is part of the submission, as it is for the checks on its words.
    one_call = 1
    repository = a_repository()
    repository.code_outside.side_effect = [a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           a_patch_leaving_out()]
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(a_pull_request_was_opened(repository))


@pytest.mark.unit
def test_a_model_leaving_something_new_out_past_its_last_call_opens_nothing() -> None:
    # The room for a rewrite is given once. Given each time, a model that never
    # sends the whole file is never stopped; and what it left out is not opened
    # on its running out.
    one_call = 1
    repository = a_repository()
    repository.code_outside.side_effect = [a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           a_patch_leaving_out(ANOTHER_NAME_LEFT_OUT)]
    model = a_model_that(submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH))

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                the_answer_says(WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS),
                no_branch_was_written(repository)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_conversation_said(model, told, times=1),
                the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                judged_only(a_judge, judged),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
            lambda: a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_conversation_said(model, SPOKEN_OF_TOGETHER, times=1),
                the_conversation_said(model, SOME_WHY_IT_IS_UNSUPPORTED, times=1),
                the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                judged_only(a_judge, [SOME_FLAGGED_EXPLANATION]),
                it_explained(last)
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=two_calls),
                conversations=model.conversations,
                judge=a_judge_for(a_judge_finding([SOME_FLAGGED_CLAIM])),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_pull_request_was_opened(repository),
                it_explained(SOME_REWRITTEN_EXPLANATION)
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                judge=a_judge_for(a_judge_finding(*findings)),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_conversation_said(model, told, times=1),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
            lambda: a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                _every_call_was_answered(model),
                the_model_was_told(model, NOT_RUN_UNTIL_SUBMITTED_AGAIN),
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                _every_call_was_answered(model),
                _the_call_was_first_answered(model, _the_call_at(0), failed=True,
                                             said=WHAT_ANSWERED_MORE_THAN_ONCE_IS),
                _the_call_was_first_answered(model, _the_call_at(1), failed=True,
                                             said=WHAT_ANSWERED_MORE_THAN_ONCE_IS),
                the_patch_written_was(repository, {SOME_PATH: ANOTHER_FIXED_SOURCE,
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(a_pull_request_was_opened(repository))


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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                the_answer_says(WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS),
                no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_walk_past_its_last_call_is_given_one_for_each_thing_it_is_sent_back_for() -> None:
    # Three different mistakes, each made once: counted as one, the second would
    # end the walk and lose a fix the third rewrite had right.
    one_call = 1
    repository = a_repository(holding=[SOME_PATH, SOME_READER, SOME_CHECKER])
    repository.code_outside.side_effect = [a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           a_patch_leaving_out(), a_patch_leaving_out()]
    model = a_model_that(
        _all_in_one_turn(submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(ANOTHER_PATH)),
        submits_a_fix_touching(SOME_PATH),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_REWRITTEN_EXPLANATION),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_pull_request_was_opened(repository),
                it_explained(SOME_REWRITTEN_EXPLANATION)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                _every_call_was_answered(model),
                _the_call_was_first_answered(model, _the_call_at(0), failed=True,
                                             said=THE_QUESTION_A_SUBMISSION_IS_ASKED),
                a_pull_request_was_opened(repository)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(a_pull_request_was_opened(repository))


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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                no_branch_was_written(repository)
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                the_answer_says(NEVER_ANSWERED_FOR),
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                no_branch_was_written(repository)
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
        a_turn_calling(SUBMIT_TOOL_NAME, {
            SUMMARY_FIELD: DONT_CARE_SUMMARY,
            EXPLANATION_FIELD: explanation,
            FILES_FIELD: files
        }),
        asks_to_read(SOME_PATH)
    )

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=two_calls),
                conversations=model.conversations,
                judge=a_judge_for(a_judge_finding(*findings)),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                the_answer_says(WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS)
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=three_calls),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_the_model_is_told_nothing_of_a_file_that_was_not_compared() -> None:
    # Nothing it could send again would change it: the file is not Python however it is
    # sent, and an answer spent on it is one less for the fix.
    a_configuration = "deploy/scrape.yaml"
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[], defined={}, gone={},
                                                  unread=[a_configuration])
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            _the_model_was_never_told(model, a_configuration)
        )


def _the_model_was_never_told(model: Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if said in model.everything_it_was_told():
            raise AssertionError(
                f"Expected the model never to have been told [{said!r}]; it was."
            )

        return True

    return assertion


def _the_opening_did_not_say(model: Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if said in model.what_it_was_told_first():
            raise AssertionError(
                f"Expected the opening message not to say [{said!r}] - it was "
                f"written after the conversation began - and it did."
            )

        return True

    return assertion


def _the_conversation_said_once(model: Model, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        times = model.what_the_last_request_said().count(said)

        if times != 1:
            raise AssertionError(
                f"Expected the conversation to say [{said!r}] once, and it said "
                f"it {times} times."
            )

        return True

    return assertion


def _nothing_put_to_it_was_empty(model: Model) -> Assertion[Any]:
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


def _the_answer_does_not_say(unwanted: str) -> Assertion[FixAnswer]:
    def assertion(answer: FixAnswer) -> bool:
        if unwanted in repr(answer):
            raise AssertionError(
                f"Expected the answer to say nothing of [{unwanted}], got [{answer!r}].")

        return True

    return assertion


def _the_model_was_given(model: Model, withins: list[float | None]) -> Assertion[Any]:
    """How long each call to the model was given, in order."""
    def assertion(_: Any) -> bool:
        if model.given != withins:
            raise AssertionError(f"Expected the turns given {withins} seconds, got "
                                 f"{model.given}.")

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


def _nothing_was_read(repository: Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if repository.read_file.call_args_list:
            raise AssertionError(
                f"Expected no file read, got {repository.read_file.call_args_list}."
            )

        return True

    return assertion


def _the_call_was_first_answered(model: Model, call_id: str, *, failed: bool,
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


def _every_call_was_answered(model: Model) -> Assertion[Any]:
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


def _every_turn_was_offered_the_same_tools(model: Model) -> Assertion[Any]:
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


def _every_turn_was_offered(model: Model, tool: str) -> Assertion[Any]:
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


def _the_read_tier_was_asked_once_for(repository: Repository,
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


def says_only(text: str) -> Turn:
    """One turn that is only words - nothing asked for, nothing submitted."""
    return Turn(text=text, tool_calls=[], input_tokens=NO_TOKENS, output_tokens=NO_TOKENS)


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


def a_model_that_declines() -> Model:
    """A model whose first turn is a complete answer saying no.

    Its own builder rather than a turn, because a refusal is not a turn: the
    adapter raises it, so what a loop meets is an exception where a `Turn`
    would have been. A test scripting one as content would be checking how
    the loop reads words the model never sent in that shape.
    """
    return Model([ModelRefused("the model declined to answer")])


def a_model_that_is_cut_short() -> Model:
    """A model whose first turn ran out of room before it finished.

    Costed, because a turn stopped at its cap generated every token of that
    cap and was billed for all of them - and Code-Fix's cap is the largest in
    the system, so this is the most expensive way a fix can fail.
    """
    return Model([
        AnswerTruncated(
            WHAT_A_TURN_CUT_SHORT_IS_SAID_AS,
            billed=Turn(
                text="", tool_calls=[], input_tokens=0, output_tokens=128_000
            )
        )
    ])


# ---- what it logs ----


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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
    model = Model([ModelRefused("dont care", category=some_category)])

    Scenario() \
        .when(
            attempting(
                lambda: a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_CONVERSATION, logging.WARNING,
                                  "model declined to write a fix",
                                  values={"category": some_category})
        )


@pytest.mark.unit
def test_an_answer_that_cannot_be_used_is_logged_as_an_error_in_the_adapters_words(
    caplog: pytest.LogCaptureFixture
) -> None:
    some_adapters_words = "the model did not complete its turn (stop_reason=some_ending)"
    model = Model([AnswerMalformed(some_adapters_words)])

    Scenario() \
        .when(
            attempting(
                lambda: a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_CONVERSATION, logging.ERROR,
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
                lambda: a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_CONVERSATION, logging.WARNING,
                                  "answer truncated")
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_CONVERSATION, logging.WARNING,
                                  "fix answered more than once in a turn")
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
            lambda: a_code_fix(
                conversations=model.conversations,
                rejected=rejected,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(_the_rejections_counted_were(rejected, [check]))


@pytest.mark.unit
def test_a_fix_leaving_code_out_is_counted_under_that_check() -> None:
    repository = a_repository()
    repository.code_outside.side_effect = [a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           a_patch_leaving_out()]
    model = a_model_that(submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
                         answers_it_works_on_its_own())
    rejected = _a_count_of_rejections()

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=model.conversations,
                rejected=rejected,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=model.conversations,
                judge=a_judge_for(a_judge_finding([SOME_FLAGGED_CLAIM, SOME_FLAGGED_CLAIM])),
                rejected=rejected
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(_the_rejections_counted_were(rejected, [EXPLANATION_JUDGE]))


@pytest.mark.unit
def test_a_fix_no_check_sends_back_counts_no_rejection() -> None:
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    rejected = _a_count_of_rejections()

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=model.conversations,
                rejected=rejected
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_result_said(a_model, SOME_FLAGGED_CLAIM.quote),
                a_result_said(a_model, SOME_FLAGGED_CLAIM.why),
                a_result_said(a_model, SUBMIT_THE_FIX_AGAIN),
                the_conversation_said(a_model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                judged_only(a_judge, [SOME_FLAGGED_EXPLANATION]),
                it_explained(SOME_REWRITTEN_EXPLANATION)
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_patch_written_was(a_repo, {SOME_PATH: SOME_OTHER_FIXED_SOURCE,
                                               SOME_TEST_PATH: SOME_TEST_SOURCE}),
                it_explained(SOME_REWRITTEN_EXPLANATION)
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                a_pull_request_was_opened(a_repo),
                it_explained(SOME_FLAGGED_EXPLANATION)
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
        a_turn_calling(SUBMIT_TOOL_NAME, {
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                a_pull_request_was_opened(a_repo),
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                a_result_said(a_model, THE_QUESTION_A_SUBMISSION_IS_ASKED),
                it_explained(SOME_SOUND_EXPLANATION)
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                a_result_said(a_model, THE_QUESTION_A_SUBMISSION_IS_ASKED),
                it_explained(SOME_SOUND_EXPLANATION)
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=model.conversations,
                judge=a_judge_for(a_judge),
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                the_answer_says(NEVER_ANSWERED_FOR),
                judged_only(a_judge, []),
                no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_judge_out_of_time_leaves_the_fix_unjudged_and_asks_its_question() -> None:
    # The walk's time ran out under the judge, not under Code-Fix: the patch is
    # written, and a judge with no time to read it is no reason to lose it. Its
    # question gets the room every question gets once the time is gone.
    some_seconds = 1_100.0
    a_clock = Clock()
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own(),
                           clock=a_clock)
    a_judge = a_judge_running_out(some_seconds, on=a_clock)

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=a_model.conversations,
                now=a_clock.now,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_result_said(a_model, THE_QUESTION_A_SUBMISSION_IS_ASKED),
                a_pull_request_was_opened(a_repo),
                it_explained(SOME_SOUND_EXPLANATION),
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
                lambda: a_code_fix(
                    conversations=a_model.conversations,
                    judge=a_judge_for(a_judge),
                    **a_repo.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
                )
            )
        ) \
        .then(
            all_of(
                the_same_error_reached_the_caller(some_fault),
                no_branch_was_written(a_repo)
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                a_pull_request_was_opened(a_repo)
            )
        )


@pytest.mark.unit
def test_the_judge_is_given_the_time_the_walk_has_left() -> None:
    # Its call is one of the walk's, so no call outlasts the agent it is made
    # for - the judge's no more than Code-Fix's own.
    some_seconds = 1_100.0
    a_turn_s_seconds = some_seconds / 4
    a_clock = Clock()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own(),
                           clock=a_clock, each_taking=a_turn_s_seconds)
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=a_model.conversations,
                now=a_clock.now,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
    a_clock = Clock()
    a_repo = a_repository()
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own(),
                           clock=a_clock)
    a_judge = a_judge_taking(some_seconds, on=a_clock, finding=[])

    Scenario() \
        .when(
            lambda: a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=a_model.conversations,
                now=a_clock.now,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_pull_request_was_opened(a_repo),
                _the_model_was_given(a_model, [some_seconds, None])
            )
        )


@pytest.mark.unit
def test_a_flagged_fix_whose_judging_ran_past_the_time_is_still_submitted_again() -> None:
    # The stretch for a fix sent back is reckoned once the judge is done, as
    # the answer's is: reckoned before, a submission inside the bound when it
    # arrived and past it once judged has no call to be sent again in.
    some_seconds = 1_100.0
    a_clock = Clock()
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
            lambda: a_code_fix(
                **a_configuration(max_seconds=some_seconds),
                conversations=a_model.conversations,
                now=a_clock.now,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_pull_request_was_opened(a_repo),
                it_explained(SOME_REWRITTEN_EXPLANATION),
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
    some_lead = a_lead("the kuki flag was flipped at noon")
    a_model = a_model_that(asks_to_read(SOME_PATH),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                a_hypothesis_with_evidence, DONT_CARE_INCIDENT,
                **asked_with(leads=lambda: [some_lead])
            )
        ) \
        .then(
            all_of(
                _the_record_judged_against_held_the_opening(a_judge, a_model),
                _the_record_judged_against_held(a_judge, [
                    a_hypothesis_with_evidence.summary,
                    some_evidence,
                    some_lead.text,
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
    a_lead_at_the_opening = a_lead("the kuki flag was flipped at noon")
    a_lead_after_the_words = a_lead("the buki deploy went out at noon too",
                                    Weighing(standing=Standing.SUPPORTED, reason=some_reason))
    a_lead_after_the_read = a_lead("the cache was flushed at five past")
    a_lead_after_the_submission = a_lead("the shop's own page was slow at ten past")
    a_model = a_model_that(says_only(DONT_CARE_WHAT_IT_SAID),
                           asks_to_read(SOME_PATH),
                           submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
                           answers_it_works_on_its_own())
    a_judge = a_judge_finding([])

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge)
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_result_said(a_model, NO_QUESTION_IS_OPEN),
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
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
            lambda: a_code_fix(
                **a_configuration(
                    max_tool_calls=a_generous_number_of_calls,
                    max_tokens=2 * a_costly_read + some_room_for_what_it_is_sent
                ),
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(still_wanted=wanted_for(asks=1))
            )
        ) \
        .then(
            all_of(
                the_answer_was(Stopped),
                judged_only(a_judge, []),
                no_branch_was_written(a_repo),
                one_record_was_logged(caplog, THE_CONVERSATION, logging.INFO,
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge_finding([SOME_FLAGGED_CLAIM]))
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                one_record_was_logged(caplog, THE_CONVERSATION, logging.WARNING,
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
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={}, unread=[])
    )
    a_model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
        submits_a_fix_touching(SOME_PATH),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=a_model.conversations,
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_CONVERSATION, logging.WARNING,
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=a_model.conversations
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                one_record_was_logged(caplog, THE_CONVERSATION, logging.WARNING,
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
            lambda: a_code_fix(
                conversations=a_model.conversations
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotAnswered),
                one_record_was_logged(caplog, THE_CONVERSATION, logging.WARNING,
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge_out_of_time()),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                one_record_was_logged(caplog, THE_JUDGING, logging.WARNING,
                                      "explanation went unjudged, out of time"),
                a_pull_request_was_opened(a_repo)
            )
        )


def a_judge_taking(seconds: float, *, on: Clock, finding: list[FlaggedClaim]) -> Any:
    """A judge finding these claims unsupported, whose judging moves `on`
    forward by `seconds`."""
    def judging(explanation: str, *, record: str, within: float | None) -> list[FlaggedClaim]:
        on.reading += seconds

        return finding

    return create_autospec(ExplanationJudge, instance=True, side_effect=judging)


def a_judge_running_out(seconds: float, *, on: Clock) -> Any:
    """A judge the walk's time runs out under: its judging moves `on` forward
    by `seconds`, then ends as a call past its deadline does."""
    def judging(explanation: str, *, record: str, within: float | None) -> list[FlaggedClaim]:
        on.reading += seconds

        raise OutOfTime(DONT_CARE_REASON)

    return create_autospec(ExplanationJudge, instance=True, side_effect=judging)


def a_judge_raising(fault: Exception) -> Any:
    """A judge whose own code fails with `fault`."""
    return create_autospec(ExplanationJudge, instance=True, side_effect=[fault])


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


def _the_record_judged_against_held_the_opening(judge: Any, model: Model) -> Assertion[Any]:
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
