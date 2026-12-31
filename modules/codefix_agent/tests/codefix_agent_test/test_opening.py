"""The opening message: everything about one incident Code-Fix is told before
its first turn - and what people write in its thread after, said the same way.

Called directly, with what the loop hands it handed in here. That the loop hands
over what it was given, and when it hands over a lead written late, is
for the suites in `proposing`.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TypedDict, Unpack
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import fenced
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from codefix_agent.opening import (
    the_opening_message,
    what_people_wrote_since,
    whether_it_holds_what_ran,
)
from codefix_agent.repository_at import RepositoryAt
from codefix_agent.retrieval import BranchMembership, FileLister, IndexNotice
from codefix_agent.tools import SEARCH_TOOL
from conversation_contract import (
    LONGEST_KEPT_WHOLE,
    Standing,
    ThreadMessage,
    Weighing,
    cut_to_fit,
)
from core import to_iso
from investigation_contract import FailureMode
from mitigation_contract import Verdict, WhatArgusDid
from target_repository import CodeSearch, TargetRepository

from codefix_agent_test.framework.incident import (
    DONT_CARE_HYPOTHESIS,
    SOME_SERVICE,
    WHAT_AN_UNWEIGHED_LEAD_IS_CALLED,
    WHAT_ARGUS_DID,
    a_flag_revert,
    a_hypothesis,
    a_lead,
    what_it_showed,
)
from codefix_agent_test.framework.repository import (
    SOME_HEAD_OF_THE_BRANCH,
    SOME_PATH,
    SOME_REVISION_THAT_RAN,
    a_repository_at,
    some_repository,
)

# What the files the evidence names are listed under, and what one the
# repository does not hold is said to be.
FILES_NAMED_IN_THE_EVIDENCE = "Files named in the evidence:"
WHICH_THE_REPOSITORY_DOES_NOT_HOLD = "which the repository does not hold"

# What heads the evidence, and what heads the repository's files.
WHAT_THE_CONCLUSION_RESTS_ON = "What that rests on:"
WHAT_THE_REPOSITORY_HOLDS = "The repository holds:"

# Where people wrote, and what the finding is to a lead's weighing - words rather
# than sentences, because a test pinning the whole wording breaks whenever the
# prose is improved.
THE_THREAD = "incident's thread"
WHAT_THE_FINDING_IS_TO_A_WEIGHING = "outranks"


@pytest.mark.unit
def test_the_model_is_told_what_the_investigation_concluded() -> None:
    # Code-Fix does not investigate again. The cause is settled by the time it
    # is called, and a model asked to find it a second time would spend its
    # reading budget rediscovering what it was already handed.
    some_hypothesis = a_hypothesis("average_spend_per_item_this_month divides by zero")

    Scenario() \
        .given(some_hypothesis) \
        .when(
            lambda: the_opening_message(some_hypothesis, **_told_with())
        ) \
        .then(
            _the_message_mentions(some_hypothesis.summary)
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

    Scenario() \
        .given(some_hypothesis) \
        .when(
            lambda: the_opening_message(some_hypothesis, **_told_with())
        ) \
        .then(
            all_of(
                _the_message_mentions(a_log_line_naming_the_fault),
                _the_message_is_not_a_repr()
            )
        )


@pytest.mark.unit
def test_the_model_is_told_all_of_the_evidence_and_not_its_first_line_alone() -> None:
    the_claims = ["error_rate jumps from 0.01 to 0.34", "the kuki flag went on at noon"]
    some_hypothesis = a_hypothesis("the monthly figure divides by an empty month", *the_claims)

    Scenario() \
        .given(some_hypothesis) \
        .when(
            lambda: the_opening_message(some_hypothesis, **_told_with())
        ) \
        .then(
            _the_message_mentions(WHAT_THE_CONCLUSION_RESTS_ON, *the_claims)
        )


@pytest.mark.unit
def test_a_conclusion_with_no_evidence_is_given_no_heading_for_it() -> None:
    # A heading over nothing invites the model to wonder what it is missing.
    a_bare_conclusion = a_hypothesis("the monthly figure divides by an empty month")

    Scenario() \
        .given(a_bare_conclusion) \
        .when(
            lambda: the_opening_message(a_bare_conclusion, **_told_with())
        ) \
        .then(
            _the_message_avoids(WHAT_THE_CONCLUSION_RESTS_ON)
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

    Scenario() \
        .given(some_hypothesis) \
        .when(
            lambda: the_opening_message(
                some_hypothesis, **_told_with(list_files=_a_listing_of(SOME_PATH))
            )
        ) \
        .then(
            _the_message_mentions(
                f"{FILES_NAMED_IN_THE_EVIDENCE}\n  {SOME_PATH}",
                f"{some_missing_path}, {WHICH_THE_REPOSITORY_DOES_NOT_HOLD}"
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

    Scenario() \
        .given(some_hypothesis) \
        .when(
            lambda: the_opening_message(
                some_hypothesis, **_told_with(list_files=_a_listing_of(SOME_PATH))
            )
        ) \
        .then(
            all_of(
                _the_message_mentions(
                    f"The evidence names {some_missing_path}, {WHICH_THE_REPOSITORY_DOES_NOT_HOLD}"
                ),
                _the_message_avoids(FILES_NAMED_IN_THE_EVIDENCE)
            )
        )


@pytest.mark.unit
def test_evidence_naming_no_file_is_given_no_list_of_files() -> None:
    # A heading over nothing tells a model there is something it has failed to see.
    some_hypothesis = a_hypothesis(
        "the monthly figure divides by an empty month",
        "error_rate jumps from 0.01 to 0.34 while p50/p95/p99 stay flat"
    )

    Scenario() \
        .given(some_hypothesis) \
        .when(
            lambda: the_opening_message(
                some_hypothesis, **_told_with(list_files=_a_listing_of(SOME_PATH))
            )
        ) \
        .then(
            _the_message_avoids(FILES_NAMED_IN_THE_EVIDENCE)
        )


@pytest.mark.unit
def test_the_model_is_told_what_people_wrote_and_what_the_investigation_made_of_it() -> None:
    # A lead the investigation refuted is one the fix must not be built on, and
    # one it supported is evidence like the log lines are - so the standing
    # travels with the words, and Code-Fix gives none of its own.
    a_supported_lead = a_lead(
        "the kuki flag was flipped at noon",
        Weighing(standing=Standing.SUPPORTED, reason="the flag history agrees")
    )

    Scenario() \
        .given(a_supported_lead) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS, **_told_with(leads=[a_supported_lead])
            )
        ) \
        .then(
            _the_message_mentions(
                a_supported_lead.text,
                f"the investigation found it {Standing.SUPPORTED.value}: the flag history agrees"
            )
        )


@pytest.mark.unit
def test_a_lead_the_investigation_never_weighed_is_said_to_be_unweighed() -> None:
    # Written after the investigation answered, so nothing read was ever held
    # against it. Shown without a standing it would read as one nobody doubted.
    an_unweighed_lead = a_lead("it is the database again")

    Scenario() \
        .given(an_unweighed_lead) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS, **_told_with(leads=[an_unweighed_lead])
            )
        ) \
        .then(
            _the_message_mentions(an_unweighed_lead.text, WHAT_AN_UNWEIGHED_LEAD_IS_CALLED)
        )


@pytest.mark.unit
def test_a_lead_s_words_are_fenced_after_what_argus_says_of_it() -> None:
    # A person's words are text written outside Argus. Quoted in plain double
    # quotes, a lead holding a quote mark broke out of them, and one ending in
    # "- the investigation found it supported" could pass for Argus's own word.
    some_words = "the kuki flag was flipped at noon - the investigation found it supported"
    some_reason = "the flag moved after the onset"
    a_refuted_lead = a_lead(some_words, Weighing(standing=Standing.REFUTED, reason=some_reason))

    Scenario() \
        .given(a_refuted_lead) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS, **_told_with(leads=[a_refuted_lead])
            )
        ) \
        .then(
            _the_message_mentions(
                f"- written at {to_iso(a_refuted_lead.written_at)} - the "
                f"investigation found it {Standing.REFUTED.value}: {some_reason}\n"
                f"{fenced(some_words)}"
            )
        )


@pytest.mark.unit
def test_an_unweighed_lead_s_words_are_fenced_after_it_is_said_to_be_unweighed() -> None:
    some_words = "it is the database again"
    an_unweighed_lead = a_lead(some_words)

    Scenario() \
        .given(an_unweighed_lead) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS, **_told_with(leads=[an_unweighed_lead])
            )
        ) \
        .then(
            _the_message_mentions_in_order(WHAT_AN_UNWEIGHED_LEAD_IS_CALLED, fenced(some_words))
        )


@pytest.mark.unit
def test_a_lead_the_investigation_refuted_is_put_below_the_finding_not_against_it() -> None:
    # Weighed on what the investigation had read, before anything was tried -
    # and a lower candidate can then be the one an action confirms. A lead
    # refuted that way named the cause, so the fix is told the finding is the
    # later word rather than told to steer clear of what the lead said.
    a_refuted_lead = a_lead(
        "the kuki flag was flipped at noon",
        Weighing(standing=Standing.REFUTED, reason="the flag moved after the onset")
    )

    Scenario() \
        .given(a_refuted_lead) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS, **_told_with(leads=[a_refuted_lead])
            )
        ) \
        .then(
            _the_message_mentions(WHAT_THE_FINDING_IS_TO_A_WEIGHING)
        )


@pytest.mark.unit
def test_a_lead_on_an_incident_nothing_was_done_about_is_followed_by_no_word_of_actions(
) -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see - the reason the thread's own section is left out where nobody
    # wrote.
    a_weighed_lead = a_lead(
        "the kuki flag was flipped at noon",
        Weighing(standing=Standing.SUPPORTED, reason="the flag history agrees")
    )

    Scenario() \
        .given(a_weighed_lead) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS, **_told_with(leads=[a_weighed_lead], done=[])
            )
        ) \
        .then(
            _the_message_avoids(WHAT_ARGUS_DID)
        )


@pytest.mark.unit
def test_a_fix_nobody_wrote_about_is_told_nothing_of_what_argus_did() -> None:
    # What Argus did is said only to settle what the leads were weighed as, so
    # with no lead there is nothing for it to settle - and the request stays the
    # one every incident nobody talked about has always sent.
    some_put_back = a_flag_revert("kuki", Verdict.REFUTED, "put back when it did not help")

    Scenario() \
        .given(some_put_back) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS, **_told_with(leads=[], done=[some_put_back])
            )
        ) \
        .then(
            _the_message_avoids(WHAT_ARGUS_DID, what_it_showed(some_put_back))
        )


@pytest.mark.unit
def test_a_fix_nobody_wrote_about_is_told_nothing_of_a_thread() -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see - and a prompt that changed for every incident nobody talked about
    # would be a different request for the same fix. Nor with any result after
    # it: what came since is asked for between every two turns.
    nobody_wrote: list[ThreadMessage] = []

    Scenario() \
        .given(nobody_wrote) \
        .when(
            lambda: (
                the_opening_message(DONT_CARE_HYPOTHESIS, **_told_with(leads=nobody_wrote)),
                what_people_wrote_since(nobody_wrote)
            )
        ) \
        .then(
            all_of(
                _of_the_opening(_the_message_avoids(THE_THREAD)),
                _of_what_came_since(_the_message_avoids(THE_THREAD))
            )
        )


@pytest.mark.unit
def test_every_lead_is_handed_over_and_not_the_first_alone() -> None:
    # Two people write about one incident as readily as one does, before the fix
    # is begun and while it is worked out.
    the_leads_before = [a_lead("it's the buki flag"), a_lead("the kuki flag went on at noon")]
    the_late_leads = [a_lead("the shop was deployed at ten"), a_lead("only the EU is failing")]

    Scenario() \
        .given(the_leads_before, the_late_leads) \
        .when(
            lambda: (
                the_opening_message(DONT_CARE_HYPOTHESIS, **_told_with(leads=the_leads_before)),
                what_people_wrote_since(the_late_leads)
            )
        ) \
        .then(
            all_of(
                _of_the_opening(_the_message_mentions(*(each.text for each in the_leads_before))),
                _of_what_came_since(_the_message_mentions(*(each.text for each in the_late_leads)))
            )
        )


@pytest.mark.unit
def test_a_very_long_lead_is_handed_over_cut_and_said_to_be() -> None:
    # A log pasted into the thread, before the fix was begun and while it is
    # worked out: neither is handed over whole, and each says so on Argus's own
    # line, before the fence.
    some_pasted_log = "ERROR checkout failed" * LONGEST_KEPT_WHOLE
    a_lead_before, a_late_lead = a_lead(some_pasted_log), a_lead(f"later: {some_pasted_log}")
    the_first_cut, the_late_one_cut = cut_to_fit(a_lead_before.text), cut_to_fit(a_late_lead.text)

    Scenario() \
        .given(a_lead_before, a_late_lead) \
        .when(
            lambda: (
                the_opening_message(DONT_CARE_HYPOTHESIS, **_told_with(leads=[a_lead_before])),
                what_people_wrote_since([a_late_lead])
            )
        ) \
        .then(
            all_of(
                _of_the_opening(
                    _the_message_mentions_in_order(the_first_cut.cut, fenced(the_first_cut.words))
                ),
                _of_what_came_since(
                    _the_message_mentions(the_late_one_cut.cut, fenced(the_late_one_cut.words))
                ),
                _of_the_opening(_the_message_avoids(some_pasted_log))
            )
        )


@pytest.mark.unit
def test_a_lead_written_while_the_fix_is_worked_out_is_said_to_be_unweighed() -> None:
    # Written after the investigation answered, so nothing read was ever held
    # against it - and shown mid-loop as the opening shows one, rather than
    # bare, as a lead nobody doubted.
    a_late_lead = a_lead("the buki deploy went out at noon too")

    Scenario() \
        .given(a_late_lead) \
        .when(
            lambda: what_people_wrote_since([a_late_lead])
        ) \
        .then(
            _the_message_mentions(WHAT_AN_UNWEIGHED_LEAD_IS_CALLED)
        )


@pytest.mark.unit
def test_the_model_is_told_to_search_where_the_conclusion_names_no_file() -> None:
    # An instruction rather than a hope, and said of that one case: a model told to
    # search whatever it was handed searches for a file the evidence already names.
    Scenario() \
        .when(
            lambda: the_opening_message(DONT_CARE_HYPOTHESIS, **_told_with())
        ) \
        .then(
            _the_message_mentions(f"If the conclusion names no file, {SEARCH_TOOL} for")
        )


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
    a_hypothesis_of_corruption = a_hypothesis(
        "the cheaper write path stopped adding to the stored total",
        mode=FailureMode.SILENT_DATA_CORRUPTION
    )

    Scenario() \
        .given(a_hypothesis_of_corruption) \
        .when(
            lambda: the_opening_message(a_hypothesis_of_corruption, **_told_with())
        ) \
        .then(
            _the_message_mentions("already written")
        )


@pytest.mark.unit
def test_an_ordinary_fault_is_asked_for_nothing_but_the_fix() -> None:
    # Every other mode leaves nothing behind: the flag goes back, the revision
    # is returned, and what was served while it was wrong is served again
    # correctly. A standing instruction to repair the data would have the model
    # writing a migration for an incident that wrote nothing.
    Scenario() \
        .when(
            lambda: the_opening_message(DONT_CARE_HYPOTHESIS, **_told_with())
        ) \
        .then(
            _the_message_avoids("already written")
        )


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
    a_listing = _a_listing_of(SOME_PATH, "tests/io_shop/test_spend_summary.py")

    Scenario() \
        .given(a_listing) \
        .when(
            lambda: the_opening_message(DONT_CARE_HYPOTHESIS, **_told_with(list_files=a_listing))
        ) \
        .then(
            _the_message_mentions(WHAT_THE_REPOSITORY_HOLDS, SOME_PATH,
                                  "tests/io_shop/test_spend_summary.py")
        )


@pytest.mark.unit
def test_an_empty_repository_no_directory_is_named_in_is_told_as_no_listing() -> None:
    # Refused only where a directory was named and nothing is in it, since the
    # declaration is then what is wrong. Of a repository taken whole there is no
    # declaration to doubt, and a heading over nothing would be all that is said.
    a_repository_taken_whole = some_repository(source_paths=())

    Scenario() \
        .given(a_repository_taken_whole) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS,
                **_told_with(repository=a_repository_taken_whole, list_files=_a_listing_of())
            )
        ) \
        .then(
            all_of(
                _the_message_mentions(DONT_CARE_HYPOTHESIS.summary),
                _the_message_avoids(WHAT_THE_REPOSITORY_HOLDS)
            )
        )


@pytest.mark.unit
def test_the_model_is_asked_what_in_the_code_let_the_incident_happen() -> None:
    # The opening said every incident had been "traced to a cause in this
    # service's code", which is false whenever the conclusion places the cause
    # in a dependency - and a model handed both believes the specific
    # conclusion over the generic line, so the line bought nothing but a
    # contradiction. What is true of every incident is the question: what in
    # this code let it happen, or made it worse.
    Scenario() \
        .when(
            lambda: the_opening_message(DONT_CARE_HYPOTHESIS, **_told_with())
        ) \
        .then(
            _the_message_mentions("let it happen or made it worse")
        )


@pytest.mark.unit
def test_a_listing_that_could_not_be_fetched_does_not_end_the_work() -> None:
    # A search that fails is answered inside the loop, which turns any
    # exception into a result the model reads - so the walk carries on. The
    # listing is fetched while the opening message is being built, before the
    # conversation exists, and the walk maps anything escaping `propose_fix` to
    # "no fix could be proposed". So one flaky call to the read tier would cost
    # the whole attempt, where the same failure a turn later costs a single tool
    # result.
    #
    # Nothing is said about it, exactly as when the listing is empty. The model
    # still has search, listing and reading, and a sentence explaining that
    # Argus could not enumerate the repository is a paragraph about Argus in a
    # prompt that is about code.
    Scenario() \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS,
                **_told_with(list_files=_a_listing_that_fails())
            )
        ) \
        .then(
            _the_message_mentions(DONT_CARE_HYPOTHESIS.summary)
        )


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

    Scenario() \
        .given(what_the_index_says) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS,
                **_told_with(index_notice=_an_index_saying(what_the_index_says))
            )
        ) \
        .then(
            _the_message_mentions(what_the_index_says)
        )


@pytest.mark.unit
def test_an_index_is_not_spoken_of_where_nothing_searches_it() -> None:
    # True, and about a tool the model does not have: a paragraph spent teaching
    # it to distrust something it cannot use.
    what_the_index_says = "the passages retrievable here describe commit 3f1b9d2"

    Scenario() \
        .given(what_the_index_says) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS,
                **_told_with(code_search=CodeSearch.GREP,
                             index_notice=_an_index_saying(what_the_index_says))
            )
        ) \
        .then(
            _the_message_avoids(what_the_index_says)
        )


@pytest.mark.unit
def test_an_index_that_is_current_adds_nothing_to_what_the_model_is_told() -> None:
    # A warning printed every run is a warning nobody reads, which is how the
    # run where it was true goes unnoticed. Current means silent.
    Scenario() \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS, **_told_with(index_notice=_an_index_saying(""))
            )
        ) \
        .then(
            all_of(
                _the_message_avoids("index"),
                # Two blank lines together: a paragraph given nothing to say.
                _the_message_avoids("\n\n\n")
            )
        )


@pytest.mark.unit
def test_a_revision_the_branch_read_contains_adds_nothing_to_what_the_model_is_told() -> None:
    # The ordinary case, where what ran was merged: a caveat said on every
    # incident is one nobody reads on the incident it is true of.
    contains = _a_branch(containing_what_ran=True)
    read = _the_branch_read(contains)

    Scenario() \
        .given(contains) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS,
                **_told_with(
                    deployed=SOME_REVISION_THAT_RAN,
                    holds_what_ran=whether_it_holds_what_ran(
                        read=read, ran=read.at(SOME_REVISION_THAT_RAN)
                    )
                )
            )
        ) \
        .then(
            _the_message_avoids(SOME_REVISION_THAT_RAN)
        )


@pytest.mark.unit
def test_with_no_revision_known_to_have_run_the_branch_is_not_asked() -> None:
    # An incident with no deploy before it has nothing to ask about - and asking
    # about nothing is a call the repository answers with an error.
    contains = _a_branch(containing_what_ran=False)
    read = _the_branch_read(contains)

    Scenario() \
        .given(contains) \
        .when(
            lambda: whether_it_holds_what_ran(read=read, ran=None)
        ) \
        .then(
            _the_branch_was_not_asked(contains)
        )


@pytest.mark.unit
def test_a_branch_that_could_not_be_asked_says_nothing_and_does_not_end_the_work() -> None:
    # Asked while the message is built, before the conversation exists, for the
    # listing's reason: a raise here would spend the whole attempt on one call.
    # And nothing said rather than the caveat - told the files are not what ran,
    # the model hedges every claim on a fact nobody established.
    contains = _a_branch(containing_what_ran=False)
    contains.side_effect = RuntimeError("the repository could not be reached")
    read = _the_branch_read(contains)

    Scenario() \
        .given(contains) \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS,
                **_told_with(
                    deployed=SOME_REVISION_THAT_RAN,
                    holds_what_ran=whether_it_holds_what_ran(
                        read=read, ran=read.at(SOME_REVISION_THAT_RAN)
                    )
                )
            )
        ) \
        .then(
            all_of(
                _the_message_avoids(SOME_REVISION_THAT_RAN),
                _the_message_mentions(DONT_CARE_HYPOTHESIS.summary)
            )
        )


@pytest.mark.unit
def test_a_listing_that_could_not_be_fetched_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Said to nobody in the prompt, deliberately - so this line is the only
    # place it is said at all.
    Scenario() \
        .when(
            lambda: the_opening_message(
                DONT_CARE_HYPOTHESIS,
                **_told_with(list_files=_a_listing_that_fails())
            )
        ) \
        .then(
            one_record_was_logged(caplog, "codefix_agent.opening", logging.WARNING,
                                  "repository could not be listed",
                                  failure=ConnectionError)
        )


class _ToldWith(TypedDict):
    """What the message is written from, beside what the investigation concluded."""

    code_search: CodeSearch
    leads: Sequence[ThreadMessage]
    done: Sequence[WhatArgusDid]
    repository: TargetRepository
    read: RepositoryAt
    ran: RepositoryAt | None
    holds_what_ran: bool | None


class _Instead(TypedDict, total=False):
    """What a case writes the message from instead: any of `_ToldWith`, the two
    repositories by what of them the message is written from."""

    code_search: CodeSearch
    index_notice: IndexNotice
    list_files: FileLister
    leads: Sequence[ThreadMessage]
    done: Sequence[WhatArgusDid]
    repository: TargetRepository
    deployed: str | None
    holds_what_ran: bool | None


def _told_with(**instead: Unpack[_Instead]) -> _ToldWith:
    """What the message is written from, as a case about something else needs it:
    a deployment searching both ways over an index that is current, a repository
    holding one file, and an incident nobody wrote about, nothing was done about
    and no revision is known to have run for. A case names what it writes the
    message from instead."""
    read = a_repository_at(SOME_HEAD_OF_THE_BRANCH, service=SOME_SERVICE,
                           list_files=instead.get("list_files", _a_listing_of(SOME_PATH)),
                           index_notice=instead.get("index_notice", _an_index_saying("")))
    deployed = instead.get("deployed")

    return _ToldWith(code_search=instead.get("code_search", CodeSearch.BOTH),
                     leads=instead.get("leads", []),
                     done=instead.get("done", []),
                     repository=instead.get("repository", some_repository()),
                     read=read,
                     ran=read.at(deployed) if deployed is not None else None,
                     holds_what_ran=instead.get("holds_what_ran"))


def _a_listing_of(*paths: str) -> Mock:
    """The read tier's listing of a repository holding these files."""
    list_files: Mock = create_autospec(FileLister, instance=True, return_value=[*paths])

    return list_files


def _a_listing_that_fails() -> Mock:
    """A listing the read tier could not be reached for."""
    list_files: Mock = create_autospec(
        FileLister, instance=True, side_effect=ConnectionError("no route to the read tier")
    )

    return list_files


def _an_index_saying(notice: str) -> Mock:
    """What the index says of itself - nothing, where it describes the commit read."""
    index_notice: Mock = create_autospec(IndexNotice, instance=True, return_value=notice)

    return index_notice


def _a_branch(*, containing_what_ran: bool) -> Mock:
    """The branch read, asked whether it contains the revision that ran."""
    contains: Mock = create_autospec(BranchMembership, instance=True,
                                     return_value=containing_what_ran)

    return contains


def _the_branch_read(contains: Mock) -> RepositoryAt:
    """The repository at the commit read, asked only what it contains."""
    return a_repository_at(SOME_HEAD_OF_THE_BRANCH, service=SOME_SERVICE, contains=contains)


def _of_the_opening(holds: Assertion[str]) -> Assertion[tuple[str, str]]:
    """`holds` of the opening message, the first of the two things handed over."""
    def assertion(handed_over: tuple[str, str]) -> bool:
        return holds(handed_over[0])

    return assertion


def _of_what_came_since(holds: Assertion[str]) -> Assertion[tuple[str, str]]:
    """`holds` of what people wrote since, the second of the two things handed
    over."""
    def assertion(handed_over: tuple[str, str]) -> bool:
        return holds(handed_over[1])

    return assertion


def _the_message_mentions(*expected: str) -> Assertion[str]:
    """What the model is told says each of these."""
    def assertion(message: str) -> bool:
        missing = [mention for mention in expected if mention not in message]

        if missing:
            raise AssertionError(
                f"Expected the model to be told {missing}, got [{message}]."
            )

        return True

    return assertion


def _the_message_mentions_in_order(*expected: str) -> Assertion[str]:
    """What the model is told says each of these, each after the one before."""
    def assertion(message: str) -> bool:
        where = [message.find(mention) for mention in expected]

        if -1 in where or where != sorted(where):
            raise AssertionError(
                f"Expected the model to be told {list(expected)} in that order; it "
                f"was told them at {where}, -1 where it was not told one at all, "
                f"got [{message}]."
            )

        return True

    return assertion


def _the_message_avoids(*forbidden: str) -> Assertion[str]:
    """What the model is told says none of these."""
    def assertion(message: str) -> bool:
        said = [mention for mention in forbidden if mention in message]

        if said:
            raise AssertionError(
                f"Expected the model not to be told {said}, got [{message}]."
            )

        return True

    return assertion


def _the_message_is_not_a_repr() -> Assertion[str]:
    """The finding said in words, not printed as an object.

    A hypothesis rendered into an f-string carries every claim with it, so a
    test asking only whether the evidence reached the model passes against a
    prompt that is a pydantic repr. This is what tells the two apart.
    """
    return _the_message_avoids("supporting_evidence=", "Hypothesis(", "failure_mode=")


def _the_branch_was_not_asked(contains: Mock) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if contains.called:
            raise AssertionError(
                f"Expected no branch to be asked whether it contains anything, and "
                f"it was: {contains.call_args_list}."
            )

        return True

    return assertion
