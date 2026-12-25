"""Which model answers an agent, and how hard it is asked to think.

Three fields and one rule between them, but the rule is the whole reason this
is a type rather than three loose arguments: an effort that does not exist
must fail when the configuration is read, at startup, and not on the first
call of the first incident - by which point an agent has been assembled, a
walk has been claimed, and the thing that fails is an investigation somebody
was waiting on.

The defaults matter as much as the validation. An agent naming its model and
nothing else gets the effort and the room every agent got when there was one
answer for all of them, so adding the choice cannot quietly change what an
unconfigured deployment does. The model itself has no default: it is a name in
one provider's catalogue, and the provider's adapter says which one answers a
caller with no opinion.

And one thing is read off a policy rather than set on it: the short name its
brief goes by in a receipt and on a span, where the brief itself is too long to
be kept once per call.
"""

from __future__ import annotations

import pytest
from agent_runtime import DEFAULT_EFFORT, DEFAULT_MAX_OUTPUT_TOKENS, ModelPolicy, Reasoning
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from pydantic import ValidationError

# Argus's five, written out here rather than read off `Reasoning`. That is the
# whole point of the acceptance case below: a level the scale has lost is a
# level no deployment can select, and a list derived from `Reasoning` would lose
# it in the same breath and report nothing. As text, because text is how a
# level arrives - out of an environment, as words nobody type-checked.
EVERY_LEVEL_A_DEPLOYMENT_MAY_NAME = ("low", "medium", "high", "higher", "highest")

# Whichever model a policy is for, where the case is about something else.
DONT_CARE_MODEL = "dont-care-model"
SOME_BRIEF = "You are the first responder."


@pytest.mark.unit
def test_an_effort_nobody_implements_is_refused() -> None:
    # The reason this is an enum and not a string. An effort nobody
    # implements is a request no provider can take, and the useful moment to
    # find that out is when the configuration is read rather than partway
    # through the first incident of the day.
    #
    # Validated from a mapping rather than constructed, because a mapping is
    # how such a value actually arrives - out of an environment, as text
    # nobody type-checked. Writing it as a constructor call would be asking
    # the type system to overlook the one mistake only the runtime can catch.
    Scenario() \
        .given(
            an_effort_nobody_implements := "exhaustive"
        ) \
        .when(
            attempting(
                lambda: ModelPolicy.model_validate({"model": DONT_CARE_MODEL,
                                                    "effort": an_effort_nobody_implements})
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("effort")
            )
        )


@pytest.mark.unit
def test_a_brief_goes_by_its_words_and_by_nothing_else_of_the_policy() -> None:
    # Read months apart, two receipts naming one brief alike is the claim that
    # both models were told the same thing, whichever models they were.
    Scenario() \
        .given(
            some_policy := ModelPolicy(model="some-model", effort=Reasoning.LOW,
                                       brief=SOME_BRIEF),
            another_policy_under_it := ModelPolicy(model="another-model",
                                                   effort=Reasoning.HIGHEST, brief=SOME_BRIEF)
        ) \
        .when(
            lambda: some_policy.brief_digest
        ) \
        .then(
            the_answer_was(another_policy_under_it.brief_digest)
        )


@pytest.mark.unit
def test_a_brief_edited_by_one_character_goes_by_another_name() -> None:
    Scenario() \
        .given(
            some_policy := ModelPolicy(model=DONT_CARE_MODEL, brief=SOME_BRIEF),
            the_edited_one := ModelPolicy(model=DONT_CARE_MODEL, brief=f"{SOME_BRIEF} ")
        ) \
        .when(
            lambda: the_edited_one.brief_digest
        ) \
        .then(
            _it_is_a_name_other_than(some_policy.brief_digest)
        )


@pytest.mark.unit
def test_an_agent_with_no_brief_names_none() -> None:
    # A digest of no words would read as a brief nobody can find.
    Scenario() \
        .given(
            a_policy_with_no_brief := ModelPolicy(model=DONT_CARE_MODEL)
        ) \
        .when(
            lambda: a_policy_with_no_brief.brief_digest
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_vendors_own_spelling_of_a_level_is_refused() -> None:
    # The scale is Argus's, so a deployment written against one vendor's words
    # fails when it loads rather than reaching that vendor by accident - or,
    # worse, being read as some other level by a provider that spells it
    # differently.
    Scenario() \
        .given(
            a_vendors_own_word := "xhigh"
        ) \
        .when(
            attempting(
                lambda: ModelPolicy.model_validate({"model": DONT_CARE_MODEL,
                                                    "effort": a_vendors_own_word})
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("effort")
            )
        )


@pytest.mark.unit
def test_a_policy_naming_only_its_model_asks_what_every_agent_used_to_ask() -> None:
    # Per-agent policy arrived after a single shared answer, and it must not
    # have moved the answer on its way in: a deployment that names only each
    # agent's model is asked as every agent used to be.
    some_model = "some-model"

    Scenario() \
        .given(
            what_every_agent_used_to_share := (
                some_model, DEFAULT_EFFORT, DEFAULT_MAX_OUTPUT_TOKENS
            )
        ) \
        .when(
            lambda: ModelPolicy(model=some_model)
        ) \
        .then(
            _it_asks_for(*what_every_agent_used_to_share)
        )


@pytest.mark.unit
def test_a_policy_naming_no_model_is_refused() -> None:
    # A model is a name in one provider's catalogue, so a default here would be
    # a vendor's name in a runtime that names none - and an agent nobody gave a
    # model would be answered by whichever one that was.
    Scenario() \
        .given(
            a_policy_naming_only_an_effort := {"effort": "high"}
        ) \
        .when(
            attempting(lambda: ModelPolicy.model_validate(a_policy_naming_only_an_effort))
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("model")
            )
        )


@pytest.mark.unit
def test_every_level_a_deployment_may_name_is_accepted() -> None:
    # The other side of the rejection above, and the one that would fail
    # silently: a scale missing a level is a level no deployment can select,
    # and nothing would say so except a configuration that refused to load.
    Scenario() \
        .given(
            EVERY_LEVEL_A_DEPLOYMENT_MAY_NAME
        ) \
        .when(
            lambda: [
                ModelPolicy.model_validate({"model": DONT_CARE_MODEL, "effort": named}).effort
                for named in EVERY_LEVEL_A_DEPLOYMENT_MAY_NAME
            ]
        ) \
        .then(
            _all_of_them_came_back(EVERY_LEVEL_A_DEPLOYMENT_MAY_NAME)
        )


def _it_asks_for(model: str,
                 effort: Reasoning,
                 max_output_tokens: int) -> Assertion[ModelPolicy]:
    """The three answers a policy naming only its model gives, checked together.

    Together rather than one at a time, because the claim is about the whole
    posture towards a deployment that named only the model: a field that quietly
    acquired a new default would slip past a run of assertions that stopped at
    the first one to fail, and the field that moved is the one nobody would
    then be looking at.
    """
    def assertion(asked_of: ModelPolicy) -> bool:
        wanted = {
            "model": model, "effort": effort, "max_output_tokens": max_output_tokens
        }
        moved = {
            field: (expected, getattr(asked_of, field))
            for field, expected in wanted.items()
            if getattr(asked_of, field) != expected
        }
        if moved:
            raise AssertionError(
                f"Expected a policy naming only its model to be unchanged, and {moved} "
                f"differed (expected, got)."
            )

        return True

    return assertion


def _it_is_a_name_other_than(another: str | None) -> Assertion[str | None]:
    def assertion(digest: str | None) -> bool:
        if not digest or digest == another:
            raise AssertionError(f"Expected a name other than [{another}], got [{digest}].")

        return True

    return assertion


def _all_of_them_came_back(expected: tuple[str, ...]) -> Assertion[list[Reasoning]]:
    """That every level named was accepted, and came back as it was named.

    Came back rather than merely did not raise: a field that accepted a level
    and stored something else would satisfy "no error" and be wrong in the way
    that matters, since what is read afterwards is the stored value.
    """
    def assertion(accepted: list[Reasoning]) -> bool:
        if [str(level) for level in accepted] != list(expected):
            raise AssertionError(
                f"Expected every level a deployment may name to come back as named, "
                f"named {list(expected)} and got {[str(level) for level in accepted]}."
            )

        return True

    return assertion
