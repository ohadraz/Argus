"""What Code-Fix is asked, and the one shape its answer may take.

The answer is a patch - whole files, not a diff - so the reading of it is where
this agent is most easily fooled. A diff that half-applies produces a file that
is subtly not what anyone wrote; a file entry missing its content produces one
that is empty and valid. Both reach a branch looking like work.

So the leniency here is deliberate, the way the postmortem's is: a malformed
entry costs that entry and nothing else. Refusing the whole submission would
throw away three correct files over a fourth, and an agent that proposed nothing
is indistinguishable, downstream, from one that was never asked.
"""

from __future__ import annotations

import json

import pytest
from agent_runtime import RETRIEVED_TAG, ToolDefinition, fenced
from argus_testkit.assertions import Assertion, all_of, the_answer_was
from argus_testkit.scenario import Scenario
from codefix_agent.prompting import (
    ANSWER_QUESTION,
    EXPLANATION_FIELD,
    FILES_FIELD,
    REPORT_NOTHING_TO_CHANGE,
    REPORT_TOOL_NAME,
    SUBMIT_FIX,
    SUMMARY_FIELD,
    ProposedFile,
    SubmittedFix,
    the_paths_whose_content_is_a_placeholder,
    the_paths_whose_content_is_not_source,
)

SOME_PATH = "src/io_shop/spend_summary.py"
SOME_TEST_PATH = "tests/io_shop/test_spend_summary.py"
SOME_CONTENT = "def average_spend_per_item_this_month(account):\n    return 0\n"
# A file read as data rather than run, so a tag in it is not judged as Python.
SOME_CONFIGURATION_PATH = "deploy/values-production.yaml"
# The tag a model closed around a file, named for the field it wrote it into.
A_CLOSING_CONTENT_TAG = "</content>"
# The lines a read's fence opens and closes on.
THE_FENCE_OPENS = f"<{RETRIEVED_TAG}>"
THE_FENCE_CLOSES = f"</{RETRIEVED_TAG}>"


@pytest.mark.unit
def test_a_submitted_fix_is_read_by_attribute() -> None:
    some_summary = "guard the monthly divisor"
    some_explanation = "The month's purchase list is empty for most shoppers."

    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": some_summary,
                "explanation": some_explanation,
                "files": [{"path": SOME_PATH, "content": SOME_CONTENT}]
            })
        ) \
        .then(
            all_of(
                _the_summary_is(some_summary),
                _the_explanation_is(some_explanation),
                _the_patch_is({SOME_PATH: SOME_CONTENT})
            )
        )


@pytest.mark.unit
def test_a_fix_may_touch_more_than_one_file() -> None:
    # A real fix brings its regression test with it (spec §7.4), which is a
    # second file at minimum. A reader that took only the first would propose
    # the fix without the thing proving it works.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": [
                    {"path": SOME_PATH, "content": SOME_CONTENT},
                    {"path": "tests/io_shop/test_new.py", "content": "assert True"}
                ]
            })
        ) \
        .then(
            all_of(
                _the_patch_is({
                    SOME_PATH: SOME_CONTENT,
                    "tests/io_shop/test_new.py": "assert True"
                })
            )
        )


@pytest.mark.unit
def test_a_prose_field_that_arrived_as_a_number_is_written_out() -> None:
    # A figure where a sentence was asked for is still an answer. Dropping it
    # would record as unwritten something the model wrote.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": 41, "files": []
            })
        ) \
        .then(
            all_of(
                _the_summary_is("41")
            )
        )


@pytest.mark.unit
def test_a_prose_field_that_arrived_structural_is_read_as_unanswered() -> None:
    # A dict stringified into a summary reaches a human as the words
    # "{'a': 1}", which reads as an answer and is not one.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": {"unexpected": "shape"}, "files": []
            })
        ) \
        .then(
            all_of(
                _the_summary_is(None)
            )
        )


@pytest.mark.unit
def test_a_file_with_no_path_is_dropped_and_the_rest_survive() -> None:
    # THE ONE THAT COSTS ONLY ITSELF. Refusing the whole submission over one
    # malformed entry would throw away a correct patch, and the incident would
    # record that no fix was found when one very nearly was.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": [
                    {"content": "content with nowhere to go"},
                    {"path": SOME_PATH, "content": SOME_CONTENT}
                ]
            })
        ) \
        .then(
            all_of(
                _the_patch_is({SOME_PATH: SOME_CONTENT})
            )
        )


@pytest.mark.unit
def test_a_file_whose_content_is_not_text_is_dropped() -> None:
    # An entry with a path and no readable content would write an empty file
    # over a working module - a patch that deletes the thing it was fixing.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": [
                    {"path": "src/io_shop/accounts.py", "content": {"not": "text"}},
                    {"path": SOME_PATH, "content": SOME_CONTENT}
                ]
            })
        ) \
        .then(
            all_of(
                _the_patch_is({SOME_PATH: SOME_CONTENT})
            )
        )


@pytest.mark.unit
def test_files_that_did_not_arrive_as_a_list_are_read_as_no_patch() -> None:
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care", "files": "src/io_shop/spend_summary.py"
            })
        ) \
        .then(
            all_of(
                _the_patch_is({})
            )
        )


@pytest.mark.unit
def test_files_that_arrived_as_json_text_are_read_as_the_patch_they_are() -> None:
    # Measured on a real walk rather than imagined. Asked to rewrite one large
    # file, the model sent `files` as a *string* holding the array's JSON - 72KB
    # of it - where the schema asks for the array itself. Dropped as "not a
    # list", that fix reached a human as "there is nothing here to change", and
    # the incident recorded the verdict with nothing anywhere to say it was the
    # shape of the answer rather than the state of the code.
    #
    # Read rather than dropped, for the reason a number where a sentence was
    # asked for is written out: the answer arrived and is recoverable, and only
    # its wrapping is wrong. A string that is not JSON at all is still no patch -
    # the test above says so, and must keep saying it.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": json.dumps([{"path": SOME_PATH, "content": SOME_CONTENT}])
            })
        ) \
        .then(
            all_of(
                _the_patch_is({SOME_PATH: SOME_CONTENT})
            )
        )


@pytest.mark.unit
def test_a_fix_that_proposed_no_files_is_read_rather_than_refused() -> None:
    # "I looked and found nothing to change" is a real answer and a different
    # one from "the submission was malformed". Whoever reads this has to be able
    # to tell them apart, so an empty patch parses.
    some_summary = "the fault is in the flag's rollout, not in the code"

    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": some_summary, "files": []
            })
        ) \
        .then(
            all_of(
                _the_summary_is(some_summary),
                _the_patch_is({})
            )
        )


@pytest.mark.unit
def test_a_submission_naming_the_same_file_twice_keeps_the_later_one() -> None:
    # A model that revised itself mid-answer. Keeping the first would write the
    # version it changed its mind about; refusing both would lose a fix over a
    # duplication that has an obvious reading.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": [
                    {"path": SOME_PATH, "content": "the first attempt"},
                    {"path": SOME_PATH, "content": SOME_CONTENT}
                ]
            })
        ) \
        .then(
            all_of(
                _the_patch_is({SOME_PATH: SOME_CONTENT})
            )
        )


@pytest.mark.unit
def test_the_submit_tool_will_not_accept_a_patch_with_no_files() -> None:
    # The schema refuses it rather than the loop reading it back: strict mode
    # constrains sampling, so a patch with nothing in it cannot be sent at all.
    # `minItems` is one of the few numeric constraints strict mode honours, and
    # only for 0 and 1 - which is exactly the bound wanted here.
    Scenario() \
        .when(lambda: SUBMIT_FIX) \
        .then(
            all_of(
                _the_schema_requires(FILES_FIELD),
                _the_schema_asks_for_at_least_one(FILES_FIELD)
            )
        )


@pytest.mark.unit
def test_nothing_to_change_is_its_own_tool_and_carries_its_reasoning() -> None:
    # A verdict and a proposal are two answers, so they are two calls. One tool
    # answering both made an empty patch ambiguous between them, and no reading
    # of the prose separates the two - an explanation accompanies either.
    #
    # The explanation is required though nothing downstream reads it: being
    # asked for one is what makes submitting this a conclusion rather than a way
    # out of a hard read.
    Scenario() \
        .when(lambda: REPORT_NOTHING_TO_CHANGE) \
        .then(
            all_of(
                _the_tool_is_called(REPORT_TOOL_NAME),
                _the_schema_requires(EXPLANATION_FIELD)
            )
        )


@pytest.mark.unit
def test_a_fix_is_submitted_with_an_explanation_of_what_it_found() -> None:
    # Left optional, a recorded walk submitted its patch without one, and the
    # postmortem - which reads the mechanism from it - wrote that nothing
    # showed why the new model scored lower, beside a patch that fixed exactly
    # that.
    Scenario() \
        .when(lambda: SUBMIT_FIX) \
        .then(_the_schema_requires(EXPLANATION_FIELD))


@pytest.mark.unit
def test_a_file_wrapped_in_a_stray_closing_tag_is_read_without_it() -> None:
    # A real answer, on a whole recorded walk: every file in the patch ended
    # with a literal `</content>`, so each one was syntactically invalid Python
    # that would have been written to the branch and reviewed by somebody. The
    # field is named `content`, and the model closed a tag it never opened.
    #
    # Repaired rather than refused, for the reason `_the_array_inside` is: the
    # wrapping was wrong and the answer was not, and a patch dropped here
    # reaches a human as "there was nothing to change".
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": [{"path": SOME_PATH, "content": SOME_CONTENT + "</content>"}]
            })
        ) \
        .then(_the_patch_is({SOME_PATH: SOME_CONTENT}))


@pytest.mark.unit
@pytest.mark.parametrize("copied", [
    fenced(SOME_CONTENT.rstrip("\n")),
    fenced(SOME_CONTENT.rstrip("\n")) + "\n",
    fenced(SOME_CONTENT.rstrip("\n")) + A_CLOSING_CONTENT_TAG
], ids=["the-fence", "the-fence-and-a-line-break", "the-fence-and-a-closing-content-tag"])
def test_a_file_copied_with_the_fence_its_read_came_in_is_read_without_it(copied: str) -> None:
    # A file is read to the model fenced, and a model that writes `</content>`
    # after a file writes tags that were never the file's. The fence copied
    # whole would be written to the branch as the file's first and last lines.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": [{"path": SOME_PATH, "content": copied}]
            })
        ) \
        .then(_the_patch_is({SOME_PATH: SOME_CONTENT}))


@pytest.mark.unit
@pytest.mark.parametrize("own", [
    f"{THE_FENCE_OPENS}\n{SOME_CONTENT}",
    f"{SOME_CONTENT}{THE_FENCE_CLOSES}\n",
    f"# {THE_FENCE_OPENS}\n{SOME_CONTENT}# {THE_FENCE_CLOSES}\n",
    f"{SOME_CONTENT}x = \"{THE_FENCE_OPENS}\"\ny = \"{THE_FENCE_CLOSES}\"\n"
], ids=["opened-and-never-closed", "closed-and-never-opened", "not-a-line-alone",
        "inside-the-file"])
def test_a_tag_that_is_not_the_whole_fence_is_the_file_s_own(own: str) -> None:
    # Only a first line that is the opening tag alone and a last line that is
    # the closing tag alone are the fence a read came in; any other is the
    # file's, and is written as it is.
    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": [{"path": SOME_CONFIGURATION_PATH, "content": own}]
            })
        ) \
        .then(_the_patch_is({SOME_CONFIGURATION_PATH: own}))


@pytest.mark.unit
def test_the_patch_field_says_a_test_for_slowness_has_to_bound_something() -> None:
    # A whole recorded walk turned on this. The fix was a real one - a quadratic
    # repeated-minimum scan replaced by one ordering - and the test it brought
    # asserted the figure the function returns. That assertion is just as true of
    # the slow implementation; it only takes longer. So the test passed against
    # the unfixed service and demonstrated nothing about the fault.
    #
    # It is the one class of fault a correctness assertion cannot show, and the
    # model cannot be expected to notice on its own: it is asked for a test that
    # fails first, and its test does fail to *prove* anything while passing.
    Scenario() \
        .when(lambda: SUBMIT_FIX) \
        .then(
            all_of(
                _the_description_of(FILES_FIELD, mentions="bound"),
                _the_description_of(FILES_FIELD, mentions="how long")
            )
        )


@pytest.mark.unit
def test_the_explanation_says_what_the_test_is_written_to_show_never_that_it_failed() -> None:
    # Nothing runs a test or a fix Code-Fix writes. Asked for a test that "has
    # to fail against the code as it stands", an explanation said "Against the
    # current code those tests fail" and "This makes v2 safe to turn back on" -
    # an instruction mirrored back as an outcome, and a postmortem repeated
    # both as fact. So the request is worded as one about the writing, and the
    # explanation is told what it may claim.
    Scenario() \
        .when(lambda: SUBMIT_FIX) \
        .then(
            all_of(
                _the_description_of(FILES_FIELD,
                                    mentions="so that it would fail against the code"),
                _the_description_of(EXPLANATION_FIELD,
                                    mentions="never that the test fails or that the fix works")
            )
        )


@pytest.mark.unit
def test_the_explanation_says_what_a_file_says_only_of_that_file() -> None:
    # An explanation said "the comments in both files say nothing checks that the
    # two names agree", where one file said it and the other said nothing of the
    # kind. A postmortem then repeated it three times as a reading of the source.
    # What a comment says is nothing a check can verify afterwards, so the
    # explanation is told to tie each such claim to the one file it comes from.
    Scenario() \
        .when(lambda: SUBMIT_FIX) \
        .then(
            _the_description_of(EXPLANATION_FIELD,
                                mentions="only of the file that says it, naming it by its path")
        )


@pytest.mark.unit
@pytest.mark.parametrize("asked", [
    "Say what each piece of code does only as its own lines do it, with the conditions they "
    "do it under - no wider than the code you read, and nothing of code you did not read.",
    "Say of several pieces at once only what each one's own lines do."
], ids=["each-piece", "several-at-once"])
def test_the_explanation_says_what_code_does_no_wider_than_its_lines(asked: str) -> None:
    # Refuting a docstring, an explanation said "nothing in main does that" of
    # files it had not read, and listed the check comparing a stored total with
    # the purchases among the readers that "read the stored figure as if it were
    # true" - having read that comparison in full.
    Scenario() \
        .when(lambda: SUBMIT_FIX) \
        .then(
            _the_description_of(EXPLANATION_FIELD, mentions=asked)
        )


@pytest.mark.unit
def test_the_explanation_leaves_what_the_incident_did_to_the_investigation() -> None:
    # An explanation said "Turning on monthly-spend-feature sent about half of
    # evaluations down this path (97 on / 103 off)": one minute's split of a
    # flag's evaluations, the one figure it was handed, given as how far the
    # flag reached - though every evaluation after that minute was on. Write-ups
    # took it up in the root cause. Code-Fix reads code, not telemetry, so what
    # the incident did is left to the investigation that measured it.
    Scenario() \
        .when(lambda: SUBMIT_FIX) \
        .then(
            _the_description_of(EXPLANATION_FIELD,
                                mentions="what the incident did - how many requests or "
                                         "evaluations it reached, and how far a rate moved - "
                                         "is the investigation's to say, not yours to restate")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "prose"), [
    (SUBMIT_FIX, {SUMMARY_FIELD, EXPLANATION_FIELD}),
    (REPORT_NOTHING_TO_CHANGE, {EXPLANATION_FIELD}),
    (ANSWER_QUESTION, {EXPLANATION_FIELD})
], ids=["submit", "nothing-to-change", "answer"])
def test_only_what_a_person_reads_is_prose(tool: ToolDefinition, prose: set[str]) -> None:
    # Prose is where a character the model escaped is written out. The files
    # are not prose, and so never are: each is written to the branch exactly
    # as it arrived, and a string literal naming a character written out as
    # the character is a file the model did not write, with nothing to show it.
    Scenario() \
        .when(lambda: tool) \
        .then(_it_calls_prose(prose))


def _it_calls_prose(prose: set[str]) -> Assertion[ToolDefinition]:
    def assertion(offered: ToolDefinition) -> bool:
        if offered.prose != prose:
            raise AssertionError(
                f"Expected {offered.name} to call {sorted(prose)} prose, "
                f"got {sorted(offered.prose)}."
            )

        return True

    return assertion


def _the_description_of(field: str, mentions: str) -> Assertion[ToolDefinition]:
    def assertion(offered: ToolDefinition) -> bool:
        said = offered.properties[field]["description"]

        if mentions not in said:
            raise AssertionError(
                f"Expected [{field!r}]'s description to mention [{mentions!r}], "
                f"got [{said!r}]."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_file_that_is_only_a_placeholder_word_is_kept_to_be_sent_back() -> None:
    # A real answer: `PLACEHOLDER`, eleven characters, offered as the whole new
    # contents of an 11KB module - beside an explanation that correctly named the
    # fault and the fix. Written out, it replaces the module with one word.
    # Dropped here, the rest of the patch was proposed without the file the fix
    # is in, and nothing said so. So the reading keeps it, and the loop says
    # which file it was.
    a_module = "src/io_shop/pricing_service.py"

    Scenario() \
        .when(
            lambda: SubmittedFix.model_validate({
                "summary": "dont care",
                "files": [
                    {"path": a_module, "content": "PLACEHOLDER"},
                    {"path": SOME_PATH, "content": SOME_CONTENT}
                ]
            })
        ) \
        .then(_the_patch_is({a_module: "PLACEHOLDER", SOME_PATH: SOME_CONTENT}))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "content"), [
    (SOME_PATH, "PLACEHOLDER"),
    (SOME_PATH, "TODO\n"),
    (SOME_PATH, "...\n"),
    (SOME_PATH, '"""What a shopper has spent."""\n\n...\n'),
    (SOME_CONFIGURATION_PATH, "PLACEHOLDER\n")
], ids=["a-word", "another-word", "an-ellipsis", "a-docstring-and-an-ellipsis",
        "a-word-that-is-not-python"])
def test_a_file_whose_content_stands_in_for_it_is_named(path: str, content: str) -> None:
    # A module somebody wrote always does something: an import, a definition, an
    # assignment. One that is nothing but bare expressions is the model leaving
    # the work out, and every one of these parses as Python.
    Scenario() \
        .when(
            lambda: the_paths_whose_content_is_a_placeholder([
                ProposedFile(path=path, content=content),
                ProposedFile(path=SOME_TEST_PATH, content=SOME_CONTENT)
            ])
        ) \
        .then(the_answer_was([path]))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "content"), [
    (SOME_PATH, SOME_CONTENT),
    ("src/io_shop/__init__.py", '"""The shop\'s pricing, as the account page asks for it."""\n'),
    ("src/io_shop/__init__.py", ""),
    (SOME_PATH, "# ... rest of the file is unchanged ...\n"),
    (SOME_PATH, "(see above)"),
    ("requirements.txt", "flask\nnumpy>=2\n")
], ids=["a-module", "a-docstring-alone", "nothing", "comments-alone", "not-source",
        "a-list-of-requirements"])
def test_a_file_that_may_be_what_was_meant_is_not_called_a_placeholder(
        path: str, content: str) -> None:
    # A package's own file is often a docstring and nothing else, or nothing at
    # all. Where one of these does stand in for a module, the file it replaces
    # is what says so; and what does not parse is judged as not source.
    Scenario() \
        .when(
            lambda: the_paths_whose_content_is_a_placeholder(
                [ProposedFile(path=path, content=content)]
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("content", [
    "(see above)", f"total = {'-' * 10_000}1\n"
], ids=["prose", "nested-too-deep"])
def test_a_file_that_is_not_the_language_its_name_says_is_named(content: str) -> None:
    # Whatever the parser raises: one let through ended the walk.
    Scenario() \
        .when(
            lambda: the_paths_whose_content_is_not_source([
                ProposedFile(path=SOME_PATH, content=content),
                ProposedFile(path=SOME_TEST_PATH, content=SOME_CONTENT)
            ])
        ) \
        .then(the_answer_was([SOME_PATH]))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "content"), [
    (SOME_PATH, f"\ufeff{SOME_CONTENT}"),
    (SOME_CONFIGURATION_PATH, "metrics: {port: 9090\n")
], ids=["python-under-a-byte-order-mark", "in-no-language"])
def test_a_file_nobody_can_call_wrong_is_not_said_to_be_no_source(path: str,
                                                                  content: str) -> None:
    # A file that opens with a byte-order mark is valid Python, and sending it back
    # would lose a right fix. A values file is not judged: no parser here reads one.
    Scenario() \
        .when(
            lambda: the_paths_whose_content_is_not_source(
                [ProposedFile(path=path, content=content)]
            )
        ) \
        .then(the_answer_was([]))


def _the_tool_is_called(name: str) -> Assertion[ToolDefinition]:
    def assertion(offered: ToolDefinition) -> bool:
        if offered.name != name:
            raise AssertionError(
                f"Expected the tool to be called [{name!r}], got "
                f"[{offered.name!r}]."
            )

        return True

    return assertion


def _the_schema_requires(field: str) -> Assertion[ToolDefinition]:
    def assertion(offered: ToolDefinition) -> bool:
        required = offered.required

        if field not in required:
            raise AssertionError(
                f"Expected [{field!r}] to be required, got [{required!r}]."
            )

        return True

    return assertion


def _the_schema_asks_for_at_least_one(field: str) -> Assertion[ToolDefinition]:
    def assertion(offered: ToolDefinition) -> bool:
        asked = offered.properties[field].get("minItems")

        if asked != 1:
            raise AssertionError(
                f"Expected [{field!r}] to ask for at least one item, got "
                f"minItems [{asked!r}]."
            )

        return True

    return assertion


def _the_summary_is(summary: str | None) -> Assertion[SubmittedFix]:
    def assertion(submitted: SubmittedFix) -> bool:
        if submitted.summary != summary:
            raise AssertionError(
                f"Expected the summary [{summary!r}], got [{submitted.summary!r}]."
            )

        return True

    return assertion


def _the_explanation_is(explanation: str | None) -> Assertion[SubmittedFix]:
    def assertion(submitted: SubmittedFix) -> bool:
        if submitted.explanation != explanation:
            raise AssertionError(
                f"Expected the explanation [{explanation!r}], "
                f"got [{submitted.explanation!r}]."
            )

        return True

    return assertion


def _the_patch_is(patch: dict[str, str]) -> Assertion[SubmittedFix]:
    """The patch as the mapping the write tier takes - path to whole content.

    Asserted as one value rather than field by field: what matters is the whole
    of what would be written, and a per-file assertion passes happily while a
    fourth file nobody expected rides along.
    """
    def assertion(submitted: SubmittedFix) -> bool:
        proposed = submitted.patch()

        if proposed != patch:
            raise AssertionError(f"Expected the patch {patch}, got {proposed}.")

        return True

    return assertion
