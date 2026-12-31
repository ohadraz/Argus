"""Who a flag is given to by one of the provider's strategies, in words.

A strategy says what share of users it lets through and what it holds them to. What is
said of it is read by people and by a model, so each shape has a sentence of its own, and
the values it is held to are counted and never said: they are user ids and addresses.

Whether two of them let the same users through is not read off the words, which leave
those values out: two that differ in nothing else are said in the same ones.
"""

from __future__ import annotations

from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from flag_provider.audience import (
    EVERYBODY,
    NO_SUCH_RULE,
    NOBODY,
    NOT_RECORDED,
    Segment,
    Who,
    in_words,
    let_through_by,
    moves_nobody,
)

GRADUAL_ROLLOUT = "flexibleRollout"
A_COUNTRY = "country"
SOME_VALUE = "some-secret-value"
ANOTHER_VALUE = "another-secret-value"
SOME_SEGMENT = 3
ANOTHER_SEGMENT = 7


def _a_strategy(name: str = GRADUAL_ROLLOUT, **of: Any) -> dict[str, Any]:
    """A strategy as the provider writes one, to everybody unless `of` says otherwise."""
    return {
        "id": "dont-care-id",
        "name": name,
        "title": "dont-care-title",
        "parameters": {"rollout": "100", "stickiness": "default", "groupId": "dont-care-group"},
        "constraints": [],
        "segments": [],
        "disabled": False,
        **of
    }


def _a_share_of(percent: str, **others: str) -> dict[str, str]:
    return {"rollout": percent, "stickiness": "default", "groupId": "dont-care-group", **others}


def _where(operator: str, *values: str, **of: Any) -> dict[str, Any]:
    return {"contextName": A_COUNTRY, "operator": operator, "values": list(values), **of}


@pytest.mark.unit
@pytest.mark.parametrize(("strategy", "said"), [
    pytest.param(_a_strategy(), "everybody", id="everybody"),
    pytest.param(_a_strategy(name="default", parameters={}), "everybody", id="the-default-one"),
    pytest.param(_a_strategy(parameters=_a_share_of("5")), "5% of users", id="a-share"),
    pytest.param(_a_strategy(parameters=_a_share_of("0")), "nobody", id="a-share-of-none"),
    pytest.param(_a_strategy(parameters=_a_share_of("100", stickiness="userId")),
                 "everybody with a userId", id="all-who-have-what-it-is-dealt-by"),
    pytest.param(_a_strategy(name="gradualRolloutUserId", parameters={"percentage": "20"}),
                 "20% of users", id="an-older-share"),
    pytest.param(_a_strategy(disabled=True), "nobody", id="disabled"),
    pytest.param(_a_strategy(segments=[SOME_SEGMENT]), "everybody in segment 3", id="a-segment"),
    pytest.param(_a_strategy(segments=[ANOTHER_SEGMENT, SOME_SEGMENT]),
                 "everybody in segment 3 and segment 7", id="two-segments"),
    pytest.param(_a_strategy(constraints=[_where("IN", SOME_VALUE, ANOTHER_VALUE)]),
                 "everybody where country is one of 2 values", id="one-of-several-values"),
    pytest.param(_a_strategy(constraints=[_where("NOT_IN", SOME_VALUE)]),
                 "everybody where country is not a given value", id="not-a-value"),
    pytest.param(_a_strategy(constraints=[_where("IN", SOME_VALUE, inverted=True)]),
                 "everybody where country is not a given value", id="turned-round"),
    pytest.param(_a_strategy(constraints=[_where("NUM_GT", value=SOME_VALUE)]),
                 "everybody where country is above a given value", id="a-bound"),
    pytest.param(_a_strategy(constraints=[_where("SOME_NEW_OPERATOR", SOME_VALUE)]),
                 "everybody where country is held to a given value", id="an-operator-not-known"),
    pytest.param(_a_strategy(parameters=_a_share_of("5"), segments=[SOME_SEGMENT],
                             constraints=[_where("IN", SOME_VALUE), _where("STR_ENDS_WITH",
                                                                          ANOTHER_VALUE)]),
                 "5% of users in segment 3 where country is a given value and "
                 "country ends with a given value", id="all-of-them"),
    pytest.param(_a_strategy(name="userWithId",
                             parameters={"userIds": f"{SOME_VALUE}, {ANOTHER_VALUE}"}),
                 "2 named users", id="named-users"),
    pytest.param(_a_strategy(name="userWithId", parameters={"userIds": SOME_VALUE}),
                 "1 named user", id="one-named-user"),
    pytest.param(_a_strategy(name="some-strategy-of-theirs", parameters={"kuki": SOME_VALUE}),
                 "whoever the strategy some-strategy-of-theirs lets through", id="one-of-their-own")
])
def test_a_strategy_is_said_by_whom_it_lets_through(strategy: dict[str, Any], said: str) -> None:
    Scenario() \
        .given(strategy) \
        .when(lambda: let_through_by(strategy).words) \
        .then(all_of(the_answer_was(said), _it_quotes_no_value()))


@pytest.mark.unit
@pytest.mark.parametrize("strategy", [
    pytest.param(_a_strategy(parameters={}), id="no-share"),
    pytest.param(_a_strategy(name="gradualRolloutUserId", parameters={}), id="an-older-one"),
    pytest.param(_a_strategy(name="gradualRolloutRandom", parameters=None), id="no-parameters"),
    pytest.param(_a_strategy(parameters=_a_share_of("")), id="an-empty-share"),
    pytest.param(_a_strategy(parameters={"rollout": None}), id="a-share-of-null"),
    pytest.param(_a_strategy(parameters=_a_share_of("many")), id="a-share-that-is-no-number"),
    pytest.param(_a_strategy(parameters=_a_share_of("NaN")), id="a-share-named-no-number"),
    pytest.param(_a_strategy(name="userWithId", parameters={}), id="no-list-of-users"),
    pytest.param(_a_strategy(name="userWithId", parameters={"userIds": " , "}), id="an-empty-list")
])
def test_a_rule_that_says_no_share_and_no_users_lets_nobody_through(
    strategy: dict[str, Any]
) -> None:
    # As the provider itself decides it: whoever is above no number at all is nobody.
    Scenario() \
        .given(strategy) \
        .when(lambda: let_through_by(strategy)) \
        .then(the_answer_was(NOBODY))


@pytest.mark.unit
def test_a_condition_the_provider_did_not_say_whole_is_refused_rather_than_guessed() -> None:
    Scenario() \
        .given(saying_no_operator := _a_strategy(constraints=[{"contextName": A_COUNTRY}])) \
        .when(attempting(lambda: let_through_by(saying_no_operator))) \
        .then(an_error_was_raised(KeyError))


@pytest.mark.unit
@pytest.mark.parametrize(("constraints", "said"), [
    pytest.param([_where("IN", SOME_VALUE)], "everybody in segment 3 (1 value)", id="one"),
    pytest.param([_where("IN", SOME_VALUE, ANOTHER_VALUE), _where("NUM_GT", value="18")],
                 "everybody in segment 3 (3 values)", id="several-conditions")
])
def test_a_segment_looked_into_is_said_with_how_many_values_it_holds(
    constraints: list[dict[str, Any]], said: str
) -> None:
    Scenario() \
        .given(segment := Segment(id=SOME_SEGMENT, constraints=constraints)) \
        .when(lambda: let_through_by(_a_strategy(segments=[SOME_SEGMENT]), segment).words) \
        .then(the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("before", "after"), [
    pytest.param(_a_strategy(title="some title"), _a_strategy(title="another title", sortOrder=2),
                 id="a-title-and-an-order"),
    pytest.param(_a_strategy(parameters=_a_share_of("5")),
                 _a_strategy(parameters={**_a_share_of("5"), "rollout": 5}), id="a-number-as-text"),
    pytest.param(_a_strategy(constraints=[_where("IN", SOME_VALUE, ANOTHER_VALUE)]),
                 _a_strategy(constraints=[_where("IN", ANOTHER_VALUE, SOME_VALUE, inverted=False)]),
                 id="the-same-values-in-another-order"),
    pytest.param(_a_strategy(disabled=True, segments=[SOME_SEGMENT]), _a_strategy(disabled=True),
                 id="disabled-either-way")
])
def test_two_that_let_the_same_users_through_move_nobody(before: dict[str, Any],
                                                        after: dict[str, Any]) -> None:
    Scenario() \
        .given(before, after) \
        .when(lambda: moves_nobody(let_through_by(before), let_through_by(after))) \
        .then(_it_is(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize(("before", "after", "said"), [
    pytest.param(let_through_by(_a_strategy(parameters=_a_share_of("5"))),
                 let_through_by(_a_strategy()), ("5% of users", "everybody"), id="a-share"),
    # The words leave the values out, so what tells the two apart is said.
    pytest.param(let_through_by(_a_strategy(constraints=[_where("IN", SOME_VALUE)])),
                 let_through_by(_a_strategy(constraints=[_where("IN", ANOTHER_VALUE)])),
                 ("everybody where country is a given value",
                  "everybody where country is a given value with other values"), id="a-value"),
    pytest.param(let_through_by(_a_strategy(parameters=_a_share_of("5"))),
                 let_through_by(_a_strategy(parameters=_a_share_of("5", groupId="another-group"))),
                 ("5% of users", "5% of users with other values"), id="another-draw-of-the-share"),
    pytest.param(NO_SUCH_RULE, let_through_by(_a_strategy(parameters=_a_share_of("50"))),
                 ("no such rule", "50% of users"), id="added"),
    pytest.param(NOT_RECORDED, EVERYBODY, ("not recorded", "everybody"), id="not-recorded")
])
def test_two_that_do_not_are_said_apart(before: Who, after: Who, said: tuple[str, str]) -> None:
    Scenario() \
        .given(before, after) \
        .when(lambda: (moves_nobody(before, after), in_words(before, after))) \
        .then(the_answer_was((False, said)))


@pytest.mark.unit
def test_a_rule_that_lets_nobody_through_is_as_good_as_none() -> None:
    Scenario() \
        .given(NO_SUCH_RULE, NOBODY) \
        .when(lambda: moves_nobody(NO_SUCH_RULE, NOBODY)) \
        .then(_it_is(expected=True))


@pytest.mark.unit
def test_what_was_not_recorded_twice_is_not_said_to_move_nobody() -> None:
    Scenario() \
        .given(NOT_RECORDED) \
        .when(lambda: moves_nobody(NOT_RECORDED, NOT_RECORDED)) \
        .then(_it_is(expected=False))


def _it_is(*, expected: bool) -> Assertion[bool]:
    def assertion(answer: object) -> bool:
        if answer is not expected:
            raise AssertionError(f"Expected the answer [{expected}], got [{answer}].")

        return True

    return assertion


def _it_quotes_no_value() -> Assertion[str]:
    def assertion(said: str) -> bool:
        quoted = [value for value in (SOME_VALUE, ANOTHER_VALUE) if value in said]

        if quoted:
            raise AssertionError(f"Expected no value a strategy is held to said, got [{said}].")

        return True

    return assertion
