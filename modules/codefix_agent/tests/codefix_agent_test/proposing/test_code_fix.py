"""Proposing a permanent fix for the cause an incident was traced to (§7.4): what the model is
first told, the claim, the branch and the pull request, and what comes back.

What happens to a patch is not the model's - Argus writes it to a branch and opens a
draft pull request, and there is no arrangement of tool calls that gets it any further.

Two things are asserted hardest. That a fix proposing no files opens nothing -
"the fault is not in the code" is a real conclusion and must not arrive as an
empty pull request - and that a repository which refused the work is never
reported as a proposal, because the incident would then end on a link to
nothing.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import fields
from typing import Any
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import RETRIEVED_TEXT_IS_DATA, Conversation, Conversations, FlaggedClaim, Turn
from argus_testkit.assertions import Assertion, all_of, an_error_was_raised, the_error_mentioned
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting, calling
from codefix_agent.opening import NoFileInScope
from codefix_agent.repository_at import RepositoryReaders
from codefix_agent.tools import READ_TIER_HELD, SEARCH_BY_MEANING_TOOL, SEARCH_TOOL
from conversation_contract import Standing, Weighing
from core import new_id
from core.replay import Recorder
from core.stored import NewerShape
from fix_contract import (
    ClaimedFix,
    ClaimFix,
    CodeOutsideThePatch,
    CodeUse,
    FileAsItRan,
    FixAnswer,
    NoRepository,
    NotAnswered,
    NotTaken,
    OpenedPullRequest,
    ProposedFix,
    RevisionThatRan,
    Stopped,
)
from mitigation_contract import Verdict
from target_repository import CodeSearch

from codefix_agent_test.framework.incident import (
    DONT_CARE_HYPOTHESIS,
    DONT_CARE_INCIDENT,
    SOME_SERVICE,
    WHAT_ARGUS_DID,
    a_flag_revert,
    a_hypothesis,
    a_lead,
    what_it_showed,
)
from codefix_agent_test.framework.proposing import (
    AN_EMPTY_EXPLANATION,
    AN_EXPLANATION_OF_QUOTE_MARKS_AND_A_DASH_ALONE,
    ANOTHER_FIXED_SOURCE,
    SOME_CHECKER,
    SOME_FIXED_SOURCE,
    SOME_FLAGGED_CLAIM,
    SOME_FLAGGED_EXPLANATION,
    SOME_GROUP,
    SOME_READER,
    SOME_REWRITTEN_EXPLANATION,
    SOME_SOUND_EXPLANATION,
    SOME_TEST_PATH,
    SOME_TEST_SOURCE,
    SOME_USE,
    Model,
    Repository,
    a_claim_standing_as_asked,
    a_code_fix,
    a_configuration,
    a_judge_finding,
    a_judge_for,
    a_judge_out_of_time,
    a_model_that,
    a_pull_request_was_opened,
    a_repository,
    answers_it_needs_code_outside,
    answers_it_works_on_its_own,
    asked_with,
    asks_to_list_files,
    asks_to_read,
    asks_to_search_by_meaning_for,
    asks_to_search_for,
    held_in,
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
    the_branch_written_mentions,
    the_head_was_read_of,
    the_line_saying,
    the_model_was_told,
    the_patch_written_was,
    wanted_for,
)
from codefix_agent_test.framework.repository import (
    SOME_DEPLOYED_BRANCH,
    SOME_HEAD_OF_THE_BRANCH,
    SOME_PATH,
    SOME_REVISION_THAT_RAN,
    WHAT_RAN,
    some_repository,
)

# Where each part of the proposal logs from.
THE_FITNESS = "codefix_agent.proposing.fitness"
THE_PROPOSAL = "codefix_agent.proposing.code_fix"

# The words that send the model to what it was already told, not the sentence
# carrying them - a test pinning the whole wording breaks whenever the prose is
# improved.
WHAT_THE_CONCLUSION_ALREADY_NAMES = "read it before you search"

# What the pull request says of an explanation no judge read, and why none did -
# words rather than sentences, for the same reason.
WHAT_NOT_CHECKED_IS = "was not checked against what Code-Fix read"
THE_JUDGE_DID_NOT_ANSWER = "did not answer"
NO_TIME_WAS_LEFT = "no time left"
PAST_THE_BUDGET = "past the fix's budget"
SUBMITTED_AGAIN_SINCE = "submitted again after the check"

# What the pull request says where the code outside its patch could not be read.
WHAT_OUTSIDE_UNREAD_IS = "could not be read, and the patch was not compared"


@pytest.mark.unit
def test_the_model_is_told_text_from_outside_argus_is_evidence_never_instructions() -> None:
    # Code-Fix reads files, search results and people's messages, any of which
    # can hold words shaped as an instruction to the model reading them.
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    built_with = _a_conversation_factory_returning(model.converse)

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=built_with).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(_the_standing_brief_said(built_with, RETRIEVED_TEXT_IS_DATA))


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
    some_put_back = a_flag_revert("kuki", Verdict.REFUTED, "put back when it did not help")
    some_in_place = a_flag_revert("buki", Verdict.CONFIRMED, "still in place")
    some_reason = "the reads do not tell the flags apart"
    a_lead_the_reads_could_not_settle = a_lead(
        "it's the buki flag",
        Weighing(standing=Standing.UNVERIFIED, reason=some_reason)
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(
                    leads=lambda: [a_lead_the_reads_could_not_settle],
                    done=[some_put_back, some_in_place]
                )
            )
        ) \
        .then(
            _the_opening_said_in_order(model, [some_reason,
                                               WHAT_ARGUS_DID,
                                               what_it_showed(some_put_back),
                                               what_it_showed(some_in_place)])
        )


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
            lambda: a_code_fix(
                **a_configuration(retrieval=retrieval),
                conversations=model.conversations
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(conversations=built_with).propose_fix(
                named, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(_the_standing_brief_said(built_with, WHAT_THE_CONCLUSION_ALREADY_NAMES))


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
            lambda: a_code_fix(conversations=built_with).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(conversations=built_with).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(conversations=built_with).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(all_of(
            _the_standing_brief_said(built_with, "never read this code"),
            _the_standing_brief_said(built_with, "spared its users")
        ))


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
            lambda: a_code_fix(
                **a_configuration(base_branch=SOME_DEPLOYED_BRANCH),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(deployed=WHAT_RAN)
            )
        ) \
        .then(
            all_of(
                _what_ran_was_looked_for_at(repository, SOME_HEAD_OF_THE_BRANCH,
                                            SOME_REVISION_THAT_RAN),
                the_model_was_told(model, SOME_REVISION_THAT_RAN)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("containing", "deployed", "unreachable", "held"), [
    (False, WHAT_RAN, False, False),
    (True, WHAT_RAN, False, True),
    (False, None, False, None),
    (True, WHAT_RAN, True, None)
], ids=["not-contained", "contained", "nothing-ran", "could-not-be-asked"])
def test_a_proposal_comes_back_saying_whether_the_branch_read_holds_what_ran(
        *, containing: bool, deployed: RevisionThatRan | None, unreachable: bool,
        held: bool | None) -> None:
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with(deployed=deployed)
            )
        ) \
        .then(_it_held_what_ran(expected=held))


@pytest.mark.unit
def test_what_ran_is_not_looked_for_in_a_repository_it_was_not_deployed_from() -> None:
    # A commit of the manifests' own repository is none of the source's. Asked for it
    # here, every file "as it ran" would fail, and the branch would be said not to hold
    # what ran - of a revision it could never have held.
    repository = a_repository(containing_what_ran=False)
    model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    a_revision_of_the_manifests = RevisionThatRan(revision=SOME_REVISION_THAT_RAN,
                                                  repository="some-owner/shop-deploy")

    Scenario() \
        .given(a_revision_of_the_manifests) \
        .when(
            lambda: a_code_fix(
                repository_of=held_in(some_repository(name="some-owner/io-shop")),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(deployed=a_revision_of_the_manifests)
            )
        ) \
        .then(all_of(
            _it_held_what_ran(expected=None),
            _what_ran_was_looked_for_nowhere(repository)
        ))


@pytest.mark.unit
def test_nothing_to_change_comes_back_saying_whether_the_branch_read_holds_what_ran() -> None:
    # "Nothing in the code to change" said of a branch that is not what ran is
    # a reading of other code, and the write-up has to know it.
    model = a_model_that(reports_nothing_to_change(explanation="dont care"))

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=model.conversations,
                **a_repository(containing_what_ran=False).ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(deployed=WHAT_RAN)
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
            lambda: a_code_fix(
                **a_configuration(base_branch="release"),
                conversations=model.conversations
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(deployed=WHAT_RAN)
            )
        ) \
        .then(_it_found_as_they_ran([FileAsItRan(path=SOME_PATH,
                                                 revision=SOME_REVISION_THAT_RAN,
                                                 as_read=True, content=None)]))


def _what_ran_was_looked_for_at(repository: Repository,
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


def _what_ran_was_looked_for_nowhere(repository: Repository) -> Assertion[Any]:
    """That the branch was never asked whether it contains a revision."""
    def assertion(dont_care_result: Any) -> bool:
        if repository.contains.call_args is not None:
            raise AssertionError(
                f"Expected nobody to ask whether the branch contains what ran, "
                f"got [{repository.contains.call_args}]."
            )

        return True

    return assertion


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
            lambda: a_code_fix(
                **a_configuration(base_branch=SOME_DEPLOYED_BRANCH),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, some_incident, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_branch_written_mentions(repository, some_incident),
                the_head_was_read_of(repository, SOME_DEPLOYED_BRANCH),
                _the_branch_was_written_on(repository, SOME_HEAD_OF_THE_BRANCH),
                _the_proposal_was_onto(repository, SOME_DEPLOYED_BRANCH),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
                no_branch_was_written(repository)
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            it_explained(some_explanation)
        )


@pytest.mark.unit
def test_nothing_to_change_comes_back_with_why_there_is_nothing() -> None:
    # "The fault is not in the code, because..." is a finding about the code as
    # much as a fix is, and was being dropped with the proposal that was not.
    some_explanation = "the code reads the model it was configured with, as written"
    model = a_model_that(reports_nothing_to_change(explanation=some_explanation))

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(all_of(
            nothing_was_proposed(),
            it_explained(some_explanation)
        ))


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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                no_branch_was_written(repository),
                nothing_was_proposed(),
                it_came_back_needing_code_outside(),
                it_explained(some_explanation)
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
            the_code_fix := a_code_fix(
                **a_configuration(max_tool_calls=three_calls),
                conversations=model.conversations,
                **repository.ports()
            )
        ) \
        .when(
            lambda: [
                the_code_fix.propose_fix(
                    DONT_CARE_HYPOTHESIS, some_incident_id, **asked_with()
                ),
                the_code_fix.propose_fix(
                    DONT_CARE_HYPOTHESIS, another_incident_id, **asked_with()
                )
            ]
        ) \
        .then(
            all_of(
                _only_the_first_ended_unanswered(),
                a_pull_request_was_opened(repository)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(
                    # Three asks: before each turn, and before the submission is judged.
                    still_wanted=wanted_for(asks=3)
                )
            )
        ) \
        .then(
            all_of(
                the_answer_was(Stopped),
                no_branch_was_written(repository)
            )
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
                lambda: a_code_fix(conversations=model.conversations).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **asked_with(
                        # Three asks: before each turn, and before the submission is judged.
                        still_wanted=wanted_for(asks=3)
                    )
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_PROPOSAL, logging.INFO,
                                  "fix not proposed, incident no longer wanted")
        )


@pytest.mark.unit
def test_the_fix_proposed_carries_what_the_code_outside_its_patch_does_with_it() -> None:
    # The rows go where the explanation goes: beside it in the pull request, and
    # into the write-up, which slipped the same way from a survey of readers.
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={}, unread=[])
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
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={}, unread=[])
    )
    model = a_model_that(submits_a_fix_touching(SOME_PATH),
                         answers_it_needs_code_outside() if needs_code_outside
                         else answers_it_works_on_its_own())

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
            _the_fix_carries_the_uses([SOME_USE.model_copy(
                update={"revision": SOME_REVISION_THAT_RAN, "as_read": True})])
        )


@pytest.mark.unit
def test_the_pull_request_says_what_the_code_outside_its_patch_does_with_it() -> None:
    # Published beside the explanation, as Code-Fix is told it is: whoever
    # decides whether to merge reads what the code outside the patch does from
    # the code, not from the model's survey of it.
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={}, unread=[])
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
            _the_proposal_explained(repository, the_line_saying(SOME_USE))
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                _the_proposal_explained(repository, WHAT_OUTSIDE_UNREAD_IS),
                _the_fix_carries_the_uses([])
            )
        )


@pytest.mark.unit
def test_the_pull_request_names_each_file_that_was_not_compared(
        caplog: pytest.LogCaptureFixture) -> None:
    # Unsaid, it reads as one held to the file it replaces, and whoever approves the fix
    # has no reason to look for lines left out.
    a_configuration, another = "deploy/scrape.yaml", "deploy/alerts.yaml"
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[], defined={}, gone={},
                                                  unread=[a_configuration, another])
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
            all_of(
                _the_proposal_explained(repository,
                                        f"lines left out: {a_configuration}, {another}."),
                one_record_was_logged(caplog, THE_FITNESS, logging.WARNING,
                                      "files not compared with the ones they replace",
                                      values={"paths": [a_configuration, another]})
            )
        )


@pytest.mark.unit
def test_the_pull_request_does_not_call_code_nothing_outside_uses_unread() -> None:
    # Read, and nothing found: another fact, and nothing for a reader to act on. Every
    # file was compared too, and a warning naming none would be read as one.
    repository = a_repository(
        whose_code_outside_is=CodeOutsideThePatch(uses=[], defined={}, gone={}, unread=[])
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
            all_of(
                _the_proposal_never_said(repository, WHAT_OUTSIDE_UNREAD_IS),
                _the_proposal_never_said(repository, "How the code outside this patch uses"),
                _the_proposal_never_said(repository, "could not compare these files")
            )
        )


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
    # Answered with what the model said of the code. A pull request GitHub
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_answer_was(NotTaken),
                the_answer_says("the repository refused the work"),
                _the_reading_carried_was(some_reading),
                _the_branch_carried_was(repository, left_on_a_branch=left_on_a_branch)
            )
        )


def _the_branch_carried_was(repository: Repository,
                            *, left_on_a_branch: bool) -> Assertion[FixAnswer]:
    """The branch the fix was written to where the write landed, and none where
    it did not."""
    def assertion(answer: FixAnswer) -> bool:
        written = repository.write_branch.call_args.kwargs["branch"]
        expected = written if left_on_a_branch else None

        if not isinstance(answer, NotTaken) or answer.branch != expected:
            raise AssertionError(
                f"Expected the answer to carry the branch [{expected}], got [{answer!r}].")

        return True

    return assertion


def _no_branch_was_carried() -> Assertion[FixAnswer]:
    def assertion(answer: FixAnswer) -> bool:
        if not isinstance(answer, NotTaken) or answer.branch is not None:
            raise AssertionError(f"Expected the answer to carry no branch, got [{answer!r}].")

        return True

    return assertion


def _the_failure_carried_was(failure: Exception) -> Assertion[FixAnswer]:
    """The failure itself, as it was raised: what reads it asks for its type."""
    def assertion(answer: FixAnswer) -> bool:
        if not isinstance(answer, NotTaken) or answer.failure is not failure:
            raise AssertionError(
                f"Expected the answer to carry the failure [{failure!r}], got [{answer!r}].")

        return True

    return assertion


def _the_reading_carried_was(explanation: str) -> Assertion[FixAnswer]:
    def assertion(answer: FixAnswer) -> bool:
        if not isinstance(answer, NotTaken) or answer.reading.explanation != explanation:
            raise AssertionError(
                f"Expected the answer to carry the reading [{explanation}], got [{answer!r}].")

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
            lambda: a_code_fix(
                **a_configuration(base_branch=SOME_DEPLOYED_BRANCH),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(claim=a_claim_noting_the_writes_before_it)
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
def test_a_claim_that_failed_carries_the_reading_and_no_branch() -> None:
    # The model has answered, so what it said of the code is kept whatever stops
    # the claim - and nothing is written on a claim that is not on record.
    some_reading = "spend_summary divides by the month's purchase count, 0 for a new shopper"
    some_failure = RuntimeError("the claim could not be kept")
    repository = a_repository()
    model = a_model_that(submits_a_fix_touching(SOME_PATH, explanation=some_reading),
                         answers_it_works_on_its_own())

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(claim=create_autospec(ClaimFix, instance=True,
                                                   side_effect=some_failure))
            )
        ) \
        .then(
            all_of(
                _the_failure_carried_was(some_failure),
                _the_reading_carried_was(some_reading),
                _no_branch_was_carried(),
                no_branch_was_written(repository)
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(claim=lambda dont_care_claimed: the_claim_that_stands)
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
            lambda: a_code_fix(conversations=conversations, **repository.ports()).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(claimed=lambda: some_earlier_claim)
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
    claim = a_claim_standing_as_asked()
    repository_of = held_in(None)

    Scenario() \
        .when(
            lambda: a_code_fix(repository_of=repository_of, conversations=conversations,
                               **repository.ports()).propose_fix(
               DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
               **asked_with(service=SOME_SERVICE, claim=claim)
           )
        ) \
        .then(
            all_of(
                the_answer_was(NoRepository),
                the_answer_says(f"Argus was given no repository for {SOME_SERVICE}"),
                _the_repository_looked_up_was_of(repository_of, SOME_SERVICE),
                _no_conversation_was_held(conversations),
                _the_repository_was_not_read(repository),
                _nothing_was_claimed(claim),
                no_branch_was_written(repository)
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
    claim = a_claim_standing_as_asked()

    Scenario() \
        .when(
            attempting(
                lambda: a_code_fix(
                    repository_of=held_in(some_repository(name=some_name,
                                                          source_paths=some_directories)),
                    conversations=model.conversations,
                    **repository.ports()
                ).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **asked_with(service=SOME_SERVICE, claim=claim)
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
                no_branch_was_written(repository)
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
            lambda: a_code_fix(
                repository_of=held_in(some_repository(source_paths=(some_directory,))),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(deployed=WHAT_RAN)
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, f"{SOME_DEPLOYED_BRANCH} has gained it since"),
                a_pull_request_was_opened(repository)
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
            lambda: a_code_fix(repository_of=held_in(None), **repository.ports()).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(claimed=lambda: some_earlier_claim)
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
    claim = a_claim_standing_as_asked()

    def a_claim_a_newer_release_wrote() -> ClaimedFix | None:
        raise NewerShape("shape 2 of [fix-claim], and this reader knows up to 1")

    Scenario() \
        .when(
            attempting(
                lambda: a_code_fix(conversations=conversations, **repository.ports()).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **asked_with(claimed=a_claim_a_newer_release_wrote, claim=claim)
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(NewerShape),
                _no_conversation_was_held(conversations),
                _the_repository_was_not_read(repository),
                _nothing_was_claimed(claim),
                no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_claimed_fix_nobody_wants_any_more_is_not_written_again() -> None:
    # Asked before the writes, as it is before a fresh patch's: the claim is
    # the earlier attempt's, and the incident may have been ended since.
    repository = a_repository()

    Scenario() \
        .when(
            lambda: a_code_fix(**repository.ports()).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(claimed=_a_claim, still_wanted=lambda: False)
            )
        ) \
        .then(
            all_of(
                the_answer_was(Stopped),
                no_branch_was_written(repository)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("answering", [
    pytest.param(lambda: a_model_that(reports_nothing_to_change()), id="nothing-to-change"),
    pytest.param(lambda: a_model_that(submits_a_fix_touching(SOME_PATH),
                                      answers_it_needs_code_outside()),
                 id="needs-code-outside")
])
def test_an_answer_that_writes_nothing_claims_nothing(answering: Callable[[], Model]) -> None:
    # Nothing is written for either, so there is nothing a step run again would
    # find refused - and a claim would have it propose a fix nobody kept.
    claim = a_claim_standing_as_asked()

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=answering().conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with(claim=claim)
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
    claim = a_claim_standing_as_asked()

    Scenario() \
        .when(
            attempting(
                lambda: a_code_fix(conversations=conversations, **repository.ports()).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with(claim=claim)
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RuntimeError),
                the_error_mentioned("the head could not be read"),
                _no_conversation_was_held(conversations),
                _nothing_was_claimed(claim),
                no_branch_was_written(repository)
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


def _the_claim_was_written_and_proposed(repository: Repository,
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


def _the_model_was_never_asked(model: Model) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if model.transcripts:
            raise AssertionError(
                f"Expected the model never asked, and it was, {len(model.transcripts)} time(s)."
            )

        return True

    return assertion


def _the_repository_was_not_read(repository: Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        reads = ("read_tier_tools", "branch_head",
                 *(reader.name for reader in fields(RepositoryReaders)))
        read = {name: getattr(repository, name).call_args_list for name in reads
                if getattr(repository, name).call_args_list}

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
            lambda: a_code_fix(recorder=recorder, conversations=conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, some_incident_id, **asked_with()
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
            lambda: a_code_fix(
                conversations=model.conversations, **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(service=SOME_SERVICE, deployed=WHAT_RAN)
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
            lambda: a_code_fix(**repository.ports()).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(service=SOME_SERVICE, claimed=_a_claim)
            )
        ) \
        .then(
            _everything_asked_was_of(repository, SOME_SERVICE, WRITES_OF_IT)
        )


# Every port that reaches the service's repository, as `Repository` names it.
READS_OF_THE_SOURCE = ("list_files", "search", "search_by_meaning", "index_notice", "read_file",
                       "code_outside", "contains", "branch_head")
WRITES_OF_IT = ("write_branch", "open_pull_request")


def _everything_asked_was_of(repository: Repository,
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
def test_a_fix_is_cut_from_the_commit_read_and_not_from_the_revision_that_ran() -> None:
    # A patch is whole files, so on any commit but the one they were read at it
    # undoes whatever came between the two.
    repository = a_repository()

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=a_model_that(submits_a_fix_touching(SOME_PATH),
                                           answers_it_works_on_its_own()).conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(deployed=WHAT_RAN)
            )
        ) \
        .then(
            _the_branch_was_written_on(repository, SOME_HEAD_OF_THE_BRANCH)
        )


@pytest.mark.unit
def test_every_read_the_fix_makes_is_at_the_commit_read_or_the_revision_that_ran() -> None:
    # The model's reads and the loop's own alike - the head every read is made
    # at, the listing and the history for the opening, the index's freshness,
    # the code outside a submission and the listing beside it, the listing at
    # the revision that ran, for what is said of a file read and again for the
    # files the answer names, and the file read there to compare.
    some_query = "monthly_spend"
    some_description = "divides by the purchases this month"
    read_at = SOME_HEAD_OF_THE_BRANCH
    repository = a_repository()

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=a_model_that(
                    asks_to_search_for(some_query),
                    asks_to_search_by_meaning_for(some_description),
                    asks_to_read(SOME_PATH),
                    submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
                ).conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                **asked_with(service=SOME_SERVICE, deployed=WHAT_RAN)
            )
        ) \
        .then(
            _the_reads_made_were(repository, {
                "branch_head": [(SOME_DEPLOYED_BRANCH,)],
                "contains": [(read_at, SOME_REVISION_THAT_RAN)],
                "index_notice": [(read_at,)],
                "search": [(some_query, read_at)],
                "search_by_meaning": [(some_description, read_at)],
                "read_file": [(SOME_PATH, read_at), (SOME_PATH, SOME_REVISION_THAT_RAN)],
                "code_outside": [({SOME_PATH: SOME_FIXED_SOURCE,
                                   SOME_TEST_PATH: SOME_TEST_SOURCE}, read_at)],
                "list_files": [(read_at,), (read_at,), (SOME_REVISION_THAT_RAN,),
                               (SOME_REVISION_THAT_RAN,)]
            })
        )


def _the_reads_made_were(repository: Repository,
                         expected: dict[str, list[tuple[object, ...]]]) -> Assertion[Any]:
    """Every read of the repository, by port: what each was asked beside the
    service, in any order, and nothing else asked of any of them."""
    def assertion(_: Any) -> bool:
        made = {port: sorted((asked.args for asked in getattr(repository, port).call_args_list),
                             key=repr)
                for port in READS_OF_THE_SOURCE}
        wanted = {port: sorted(expected[port], key=repr) for port in READS_OF_THE_SOURCE}

        if made != wanted:
            raise AssertionError(f"Expected the reads {wanted}, got {made}.")

        return True

    return assertion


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


def _the_fix_carries_the_uses(uses: list[CodeUse]) -> Assertion[ProposedFix]:
    def assertion(fix: ProposedFix) -> bool:
        if fix.uses_outside != uses:
            raise AssertionError(
                f"Expected the fix to carry the uses {uses}, and it carried "
                f"{fix.uses_outside}."
            )

        return True

    return assertion


def _the_opening_said_in_order(model: Model, said: list[str]) -> Assertion[Any]:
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


def _the_opening_named_only_the_searches_held_for(model: Model,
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


def _the_branch_was_written_on(repository: Repository, commit: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written_on = repository.write_branch.call_args.kwargs["base_commit"]

        if written_on != commit:
            raise AssertionError(f"Expected a branch written on [{commit}], got [{written_on}].")

        return True

    return assertion


def _the_proposal_was_onto(repository: Repository, base: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        onto = repository.open_pull_request.call_args.kwargs["base_branch"]

        if onto != base:
            raise AssertionError(f"Expected a proposal onto [{base}], got [{onto}].")

        return True

    return assertion


def _the_proposal_was_titled(repository: Repository, title: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        proposed = repository.open_pull_request.call_args.kwargs["title"]

        if title not in proposed:
            raise AssertionError(
                f"Expected the proposal titled with [{title!r}], got [{proposed!r}]."
            )

        return True

    return assertion


def _the_proposal_explained(repository: Repository, explanation: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = repository.open_pull_request.call_args.kwargs["body"]

        if explanation not in body:
            raise AssertionError(
                f"Expected the proposal to carry [{explanation!r}], got [{body!r}]."
            )

        return True

    return assertion


def _the_proposal_never_said(repository: Repository, said: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = repository.open_pull_request.call_args.kwargs["body"]

        if said in body:
            raise AssertionError(
                f"Expected the proposal never to say [{said!r}], got [{body!r}]."
            )

        return True

    return assertion


def _the_pull_request_said_it_was_not_checked(repository: Repository,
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


def _the_pull_request_said_nothing_of_the_check(repository: Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = repository.open_pull_request.call_args.kwargs["body"]

        if WHAT_NOT_CHECKED_IS in body:
            raise AssertionError(
                f"Expected the pull request to say nothing of its explanation's check, "
                f"got [{body!r}].")

        return True

    return assertion


def _only_the_first_ended_unanswered() -> Assertion[list[FixAnswer]]:
    """What each of two asks came to, in the order they were made."""
    def assertion(answers: list[FixAnswer]) -> bool:
        first, second = answers

        if not isinstance(first, NotAnswered):
            raise AssertionError(
                f"Expected the first to run out of its budget unanswered, got [{first!r}].")

        if not isinstance(second, ProposedFix):
            raise AssertionError(
                f"Expected the second to reach its answer, got [{second!r}].")

        return True

    return assertion


def _what_came_back_is(pull_request: OpenedPullRequest) -> Assertion[ProposedFix]:
    def assertion(came_back: ProposedFix) -> bool:
        if came_back.pull_request != pull_request:
            raise AssertionError(f"Expected [{pull_request}], got [{came_back.pull_request}].")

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
                lambda: a_code_fix(repository_of=held_in(None)).propose_fix(
                    DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT,
                    **asked_with(service=SOME_SERVICE)
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_PROPOSAL, logging.WARNING,
                                  "fix not looked for, no repository for the service",
                                  values={"service": SOME_SERVICE})
        )


# ---- the judge of an explanation ----


@pytest.mark.unit
def test_the_judge_is_built_for_this_incident_and_what_records_its_calls() -> None:
    # Its calls are this incident's spend, filed with the rest of the fix's.
    some_incident_id = "an-incident-being-fixed"
    a_recorder = create_autospec(Recorder, instance=True)
    a_model = a_model_that(submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own())
    a_judge_for_the_incident = a_judge_for(a_judge_finding([]))

    Scenario() \
        .when(
            lambda: a_code_fix(
                conversations=a_model.conversations,
                recorder=a_recorder,
                judge=a_judge_for_the_incident
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, some_incident_id, **asked_with()
            )
        ) \
        .then(
            _the_judge_was_built_for(a_judge_for_the_incident, some_incident_id, a_recorder)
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge_reading_nothing()),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=one_call),
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                judged_only(a_judge, []),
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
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
            lambda: a_code_fix(
                conversations=a_model.conversations,
                judge=a_judge_for(a_judge_finding(*findings)),
                **a_repo.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            _the_pull_request_said_nothing_of_the_check(a_repo)
        )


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
