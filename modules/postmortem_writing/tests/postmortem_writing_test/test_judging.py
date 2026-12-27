"""The grounding judge as the postmortem has it: its brief, made for the one
field judged for where a sentence sits, and its policy.

The brief's general rules are `grounded_writing`'s, and its suite says each.
"""

from __future__ import annotations

import pytest
from agent_runtime import ModelPolicy, Reasoning
from argus_testkit import Assertion, Scenario, the_answer_was
from postmortem_writing.answer import WENT_WRONG_FIELD
from postmortem_writing.judging import JUDGE_BRIEF, judge_policy
from postmortem_writing.submission import WENT_WRONG_DESCRIPTION


@pytest.mark.unit
def test_the_judge_is_told_its_second_job_is_what_went_wrong_excludes() -> None:
    # Handed went_wrong's exclusions as one paragraph more and nothing else,
    # the judge flagged a factor said again under went_wrong in 2 draws of 5:
    # its opening named one job, and the ask said a lesson's verdict is not
    # judged. Named as a job, it flagged it in every draw.
    Scenario() \
        .when(
            lambda: JUDGE_BRIEF
        ) \
        .then(
            _says(f"and each {WENT_WRONG_FIELD} item that its field excludes")
        )


@pytest.mark.unit
def test_the_judge_holds_what_went_wrong_to_the_field_s_own_description() -> None:
    # The writer and the judge read one text, so neither can be told a rule
    # the other was not.
    Scenario() \
        .when(
            lambda: JUDGE_BRIEF
        ) \
        .then(
            _says(f"\"{WENT_WRONG_DESCRIPTION}\"")
        )


@pytest.mark.unit
def test_the_judge_is_asked_once_under_its_own_brief_one_call_a_turn() -> None:
    # What a claim must have to be supported, and what is not judged at all,
    # is the same for every answer, so it is the judge's standing brief; its
    # one answer is a call. Asked once, so the record in its message is not
    # written to a cache that nothing reads back.
    some_model = "some-model"
    some_effort = Reasoning.MEDIUM

    Scenario() \
        .when(
            lambda: judge_policy(some_model, some_effort)
        ) \
        .then(
            the_answer_was(ModelPolicy(model=some_model, effort=some_effort, brief=JUDGE_BRIEF,
                                       one_tool_call_per_turn=True, asked_once=True))
        )


def _says(expected: str) -> Assertion[str]:
    def assertion(brief: str) -> bool:
        if expected not in " ".join(brief.split()):
            raise AssertionError(f"Expected the judge's brief to say [{expected}], and it "
                                 f"said [{brief}].")

        return True

    return assertion
