"""What keeps a patch from being proposed as it was submitted, and what the model is told of
each.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest
from argus_testkit.assertions import Assertion, all_of
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario
from fix_contract import CodeOutsideThePatch, NotAnswered

from codefix_agent_test.framework.incident import DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT
from codefix_agent_test.framework.proposing import (
    A_BARE_WORD,
    A_PLACEHOLDER_WHERE_SOURCE_BELONGS,
    ANOTHER_NAME_LEFT_OUT,
    DONT_CARE_EXPLANATION,
    DONT_CARE_SUMMARY,
    SOME_CHECKER,
    SOME_FIXED_SOURCE,
    SOME_FLAGGED_EXPLANATION,
    SOME_GROUP,
    SOME_NAME_LEFT_OUT,
    SOME_READER,
    SOME_SOUND_EXPLANATION,
    SOME_TEST_PATH,
    SOME_TEST_SOURCE,
    SOME_USE,
    SPOKEN_OF_TOGETHER,
    THE_QUESTION_A_SUBMISSION_IS_ASKED,
    WHAT_A_PLACEHOLDER_IS,
    WHAT_A_WALK_ENDING_ON_A_SENT_BACK_SAYS,
    WHAT_IS_NOT_SOURCE,
    WHAT_LEAVING_CODE_OUT_IS,
    WHAT_NO_TEST_IS,
    Repository,
    a_code_fix,
    a_configuration,
    a_judge_finding,
    a_judge_for,
    a_model_that,
    a_patch_leaving_out,
    a_pull_request_was_opened,
    a_repository,
    a_result_said,
    a_turn_calling,
    answers_it_works_on_its_own,
    asked_with,
    held_in,
    judged_only,
    no_branch_was_written,
    submits_a_fix_bringing_no_test,
    submits_a_fix_touching,
    submits_a_fix_whose_content_is,
    the_answer_says,
    the_answer_was,
    the_branch_written_mentions,
    the_conversation_said,
    the_line_saying,
    the_model_was_told,
    the_patch_written_was,
)
from codefix_agent_test.framework.repository import (
    SOME_HEAD_OF_THE_BRANCH,
    SOME_PATH,
    some_repository,
)

# Where each part of the proposal logs from.
THE_CONVERSATION = "codefix_agent.proposing.conversation"
THE_FITNESS = "codefix_agent.proposing.fitness"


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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=2),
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, WHAT_IS_NOT_SOURCE),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, WHAT_NO_TEST_IS),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=two_calls),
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
        a_turn_calling("submit_fix", {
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
        a_turn_calling("submit_fix", {
            "summary": DONT_CARE_SUMMARY,
            "explanation": DONT_CARE_EXPLANATION,
            "files": [{"path": SOME_PATH, "content": SOME_FIXED_SOURCE},
                      {"path": some_check_path, "content": SOME_TEST_SOURCE}]
        }),
        answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(
                repository_of=held_in(some_repository(named_by=(the_suite_s_pattern,))),
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, f"in a file named {the_suite_s_pattern}:"),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(the_patch_written_was(repository, {path: some_configuration}))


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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                the_model_was_told(model, WHAT_NO_TEST_IS),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                   SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_patch_changing_configuration_and_code_still_brings_a_test() -> None:
    # Configuration beside code is a code fix: the code is what the test is for.
    some_values_file = "deploy/values-production.yaml"
    model = a_model_that(
        a_turn_calling("submit_fix", {
            "summary": DONT_CARE_SUMMARY,
            "explanation": DONT_CARE_EXPLANATION,
            "files": [{"path": some_values_file, "content": "replicas: 6\n"},
                      {"path": SOME_PATH, "content": SOME_FIXED_SOURCE}]
        }),
        submits_a_fix_touching(SOME_PATH), answers_it_works_on_its_own()
    )

    Scenario() \
        .when(
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(the_model_was_told(model, WHAT_NO_TEST_IS))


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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                a_result_said(model, f"{SOME_PATH} {WHAT_A_PLACEHOLDER_IS}"),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
    repository.code_outside.side_effect = [a_patch_leaving_out(SOME_NAME_LEFT_OUT),
                                           a_patch_leaving_out()]
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_FLAGGED_EXPLANATION),
        submits_a_fix_touching(SOME_PATH, explanation=SOME_SOUND_EXPLANATION),
        answers_it_works_on_its_own()
    )
    a_judge = a_judge_finding([])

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
                a_result_said(model, WHAT_LEAVING_CODE_OUT_IS),
                a_result_said(model, f"{SOME_PATH}: {SOME_NAME_LEFT_OUT}"),
                the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                judged_only(a_judge, [SOME_SOUND_EXPLANATION]),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                   SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_removal_that_was_meant_is_proposed_the_second_time() -> None:
    # A fix may take a function away, and nothing in the patch says which of the
    # two it was. So it is asked once, by sending it back, and believed.
    repository = a_repository(whose_code_outside_is=a_patch_leaving_out(SOME_NAME_LEFT_OUT))
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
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
                the_conversation_said(model, WHAT_LEAVING_CODE_OUT_IS, times=1),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
        a_patch_leaving_out(SOME_NAME_LEFT_OUT),
        a_patch_leaving_out(SOME_NAME_LEFT_OUT, ANOTHER_NAME_LEFT_OUT),
        a_patch_leaving_out(SOME_NAME_LEFT_OUT)
    ]
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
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
                the_conversation_said(model, f"{SOME_PATH}: {SOME_NAME_LEFT_OUT}\n", times=1),
                the_conversation_said(model, f"{SOME_PATH}: {ANOTHER_NAME_LEFT_OUT}\n", times=1),
                the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                a_pull_request_was_opened(repository)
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
        whose_code_outside_is=CodeOutsideThePatch(uses=[SOME_USE], defined={}, gone={}, unread=[])
    )
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH, explanation=SOME_GROUP),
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
                a_result_said(model, SPOKEN_OF_TOGETHER),
                a_result_said(model, SOME_GROUP),
                a_result_said(model, the_line_saying(SOME_USE)),
                the_conversation_said(model, THE_QUESTION_A_SUBMISSION_IS_ASKED, times=1),
                _the_code_outside_was_read_for(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                            SOME_TEST_PATH: SOME_TEST_SOURCE},
                                               SOME_HEAD_OF_THE_BRANCH),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
                                                   SOME_TEST_PATH: SOME_TEST_SOURCE})
            )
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
            lambda: a_code_fix(
                **a_configuration(max_tool_calls=2),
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(the_patch_written_was(repository, {some_values_file: some_yaml,
                                                 SOME_TEST_PATH: SOME_TEST_SOURCE}))


@pytest.mark.unit
def test_a_submission_with_no_files_is_sent_back_rather_than_read_as_a_verdict() -> None:
    # The schema forbids an empty patch, and only a provider that holds the
    # model to `minItems` keeps one from arriving here. That is a model that
    # meant to attach a patch, not one reaching a verdict: the verdict has a
    # tool of its own, and a model that wanted it would have called that.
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(the_branch_written_mentions(repository, DONT_CARE_INCIDENT))


def _the_code_outside_was_read_for(repository: Repository,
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


# ---- what it logs ----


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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_FITNESS, logging.WARNING,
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_FITNESS, logging.WARNING,
                                  "patch holds a placeholder", values={"paths": [SOME_PATH]})
        )


@pytest.mark.unit
def test_a_patch_leaving_code_out_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    repository = a_repository(whose_code_outside_is=a_patch_leaving_out(SOME_NAME_LEFT_OUT))
    model = a_model_that(
        submits_a_fix_touching(SOME_PATH), submits_a_fix_touching(SOME_PATH),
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
            one_record_was_logged(caplog, THE_CONVERSATION, logging.WARNING,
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_FITNESS, logging.WARNING,
                                  "patch brings no test")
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
            lambda: a_code_fix(
                conversations=model.conversations,
                **repository.ports()
            ).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            all_of(
                one_record_was_logged(caplog, THE_FITNESS, logging.WARNING,
                                      "code outside the patch could not be read"),
                the_patch_written_was(repository, {SOME_PATH: SOME_FIXED_SOURCE,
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
            lambda: a_code_fix(conversations=model.conversations).propose_fix(
                DONT_CARE_HYPOTHESIS, DONT_CARE_INCIDENT, **asked_with()
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_FITNESS, logging.WARNING,
                                  "patch was empty")
        )
