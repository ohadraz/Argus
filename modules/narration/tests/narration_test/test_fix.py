"""What is said of Code-Fix's work, as its lines read.

Asked through `build_narration`: what a context answers is not yet a line. The
minute, the address, the aside and what a read rules out are laid beside it
elsewhere, and are the subjects of `test_laying_out` and `test_ruling_out`.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, all_of
from fix_contract import FixOutcome
from narration.narrating import build_narration

from narration_test.framework.assertions import (
    the_lines_are_credited_to,
    the_only_line_marks,
    the_only_line_mentions,
    the_only_line_reads,
)
from narration_test.framework.builders import a_fix_attempt, a_pull_request
from narration_test.framework.values import CODE_FIX_AGENT, SOME_BRANCH, SOME_PR_URL


@pytest.mark.unit
def test_a_proposed_fix_is_said_as_the_place_it_can_be_read() -> None:
    # Argus's last act on a bug is to hand the work to somebody, so the line is
    # the address. The URL is the marked word because it is the only part a
    # reader does anything with - everything else on the line explains why they
    # are being sent there.
    a_proposal = a_fix_attempt(FixOutcome.PROPOSED, pull_request=a_pull_request())

    Scenario() \
        .given(a_proposal) \
        .when(lambda: build_narration([a_proposal])) \
        .then(all_of(the_only_line_marks(SOME_PR_URL),
                     the_only_line_mentions("draft"),
                     the_lines_are_credited_to([CODE_FIX_AGENT])))


@pytest.mark.unit
def test_a_model_that_declined_is_not_read_as_a_repository_that_refused() -> None:
    # Two very different afternoons reached the same line. "Could not propose
    # a fix" is what a reader sees when the repository refuses - so a model
    # that simply said no sent somebody hunting for an outage that never
    # happened. Nothing is broken here and no wider budget helps: the same
    # question over the same code is declined again.
    some_detail = "the model declined to write one"
    a_declined_fix = a_fix_attempt(FixOutcome.DECLINED, detail=some_detail)

    Scenario() \
        .given(a_declined_fix) \
        .when(lambda: build_narration([a_declined_fix])) \
        .then(the_only_line_mentions("declined"))


@pytest.mark.unit
def test_a_model_that_declined_for_no_reason_given_says_nothing_after_it() -> None:
    # A refusal comes with no words, so the attempt carries no reason - and a
    # line that went on to one anyway would end on a dash with nothing after it.
    no_reason_given = ""
    a_declined_fix = a_fix_attempt(FixOutcome.DECLINED, detail=no_reason_given)

    Scenario() \
        .given(a_declined_fix) \
        .when(lambda: build_narration([a_declined_fix])) \
        .then(the_only_line_reads("The model declined to propose a fix"))


@pytest.mark.unit
def test_a_fix_that_stopped_says_which_bound_stopped_it() -> None:
    # It said "ran out of turns" while turns were the only way to run out.
    # There are three now, they are widened in three different places, and a
    # reader told the wrong one widens a budget that was never the problem -
    # an answer too large to write arrives here too, and no number of extra
    # turns makes a file fit.
    ran_out_of_tokens = "tokens"
    a_fix_that_stopped = a_fix_attempt(
        FixOutcome.NOT_ANSWERED,
        detail=f"the agent read until it ran out of {ran_out_of_tokens}"
    )

    Scenario() \
        .given(a_fix_that_stopped) \
        .when(lambda: build_narration([a_fix_that_stopped])) \
        .then(the_only_line_mentions(ran_out_of_tokens))


@pytest.mark.unit
def test_a_fix_that_was_not_warranted_reads_as_a_verdict_on_the_code() -> None:
    # The true answer for every incident a flag caused, and a useful one: the
    # code was read and there was nothing in it to change. A line that merely
    # said "no pull request" would describe the absence rather than the finding.
    a_fix_not_warranted = a_fix_attempt(FixOutcome.NOT_WARRANTED)

    Scenario() \
        .given(a_fix_not_warranted) \
        .when(lambda: build_narration([a_fix_not_warranted])) \
        .then(all_of(the_only_line_mentions("no code-level fix"),
                     the_lines_are_credited_to([CODE_FIX_AGENT])))


@pytest.mark.unit
def test_a_fix_that_needs_code_outside_reads_as_written_and_not_kept() -> None:
    # Neither a proposal nor a verdict. The model wrote a fix and said it helps
    # nobody until code outside the repository changes too - so a reader told
    # "no code-level fix" would close the question the fix answers.
    a_fix_not_opened = a_fix_attempt(FixOutcome.NOT_OPENED)

    Scenario() \
        .given(a_fix_not_opened) \
        .when(lambda: build_narration([a_fix_not_opened])) \
        .then(all_of(the_only_line_mentions("kept none of it"),
                     the_lines_are_credited_to([CODE_FIX_AGENT])))


@pytest.mark.unit
def test_a_fix_nobody_looked_for_says_which_service_has_no_repository() -> None:
    # Nothing was read and nothing refused, so it reads as neither a verdict on the
    # code nor an outage. The service is the marked word, because it is what
    # somebody has to declare a repository for.
    some_service = "payments-api"
    a_fix_not_looked_for = a_fix_attempt(FixOutcome.NO_REPOSITORY, detail=some_service)

    Scenario() \
        .given(a_fix_not_looked_for) \
        .when(lambda: build_narration([a_fix_not_looked_for])) \
        .then(all_of(the_only_line_reads("Did not look for a code fix - Argus was given no "
                                         f"repository for {some_service}"),
                     the_only_line_marks(some_service),
                     the_lines_are_credited_to([CODE_FIX_AGENT])))


@pytest.mark.unit
def test_a_fix_that_could_not_be_proposed_says_what_stopped_it() -> None:
    # The one outcome somebody can act on before asking again, so the reason is
    # the line rather than a detail behind it. This is the case that cost a
    # session: a repository that refused reached the timeline looking exactly
    # like a model that had read the code and found it clean.
    what_stopped_it = f"could not create branch [{SOME_BRANCH}]: 403 Forbidden"

    a_refusal = a_fix_attempt(FixOutcome.NOT_POSSIBLE, detail=what_stopped_it)

    Scenario() \
        .given(a_refusal) \
        .when(lambda: build_narration([a_refusal])) \
        .then(all_of(the_only_line_mentions(what_stopped_it),
                     the_lines_are_credited_to([CODE_FIX_AGENT])))
