"""One question put to a model until it gives a usable answer, or a set number
of times.

The intent reader asks two such questions - what a person meant, and the answer
to what they asked - and each was its own copy of the same loop: ask, read the
one tool the answer comes in, and ask the same thing again where the answer
could not be used. What counts as usable is the caller's, so it is handed in.
What a failure to answer is, and when to stop - after so many asks, or so long - is
said once here.

The same question each time, word for word: a retry that changed the asking
would be a different question, and a recorded answer replayed against it would
no longer be the answer to what was asked.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import pytest
from agent_runtime import (
    AnswerTruncated,
    Ask,
    LLMClient,
    ModelDidNotAnswer,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    ToolCall,
    ToolDefinition,
    Transcript,
    Turn,
    TurnPaused,
    ask_until_answered,
    the_call,
)
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    attempting,
    one_record_was_logged,
    the_answer_was,
    the_same_error_reached_the_caller,
    these_were_collected,
)

SOME_FIELD = "answer"
SOME_TOOL = ToolDefinition(name="submit_answer", description="Submit your answer.",
                           properties={SOME_FIELD: {"type": "string"}}, required=[SOME_FIELD])
SOME_QUESTION: Transcript = [Ask(text="What did the person mean?")]
SOME_ATTEMPTS = 2
# How many seconds every ask may take together.
SOME_LIMIT = 60.0
SOME_ANSWER = "resolve"
SOME_OTHER_ANSWER = "question"
# What a model that did not answer said of it, and the provider's word for why.
SOME_WORDS = "the model declined: cyber"
SOME_CATEGORY = "cyber"
# An answer the model holds for an ask beyond the attempts, which it must never
# be given the chance to send.
AN_ANSWER_NEVER_ASKED_FOR = "asked once too often"


@pytest.mark.unit
def test_the_first_usable_answer_is_the_answer_and_nothing_more_is_asked() -> None:
    # A model asked again would be a model that answered twice: the test's
    # model has one answer, and says so if asked for a second.
    Scenario() \
        .given(a_model := _a_model_answering(_an_answer(SOME_ANSWER))) \
        .when(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL], _the_answer_in,
                                         attempts=SOME_ATTEMPTS, within=SOME_LIMIT)) \
        .then(the_answer_was(SOME_ANSWER))


@pytest.mark.unit
def test_an_unusable_answer_is_asked_for_again_and_the_next_usable_one_taken() -> None:
    Scenario() \
        .given(a_model := _a_model_answering(_a_reply_in_prose(),
                                             _an_answer(SOME_OTHER_ANSWER))) \
        .when(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL], _the_answer_in,
                                         attempts=SOME_ATTEMPTS, within=SOME_LIMIT)) \
        .then(the_answer_was(SOME_OTHER_ANSWER))


@pytest.mark.unit
@pytest.mark.parametrize("some_failure", [
    pytest.param(ModelRefused("dont-care refusal"), id="the model declined"),
    pytest.param(AnswerTruncated("dont-care cut"), id="its answer was cut short"),
    pytest.param(TurnPaused("dont-care pause"), id="its turn was paused"),
    pytest.param(ModelDidNotAnswer("dont-care failure"), id="any other way of not answering")
])
def test_a_model_that_did_not_answer_is_not_asked_again(some_failure: ModelDidNotAnswer) -> None:
    # The same question is likely to end the same way, so it is not asked
    # again. The model has an answer left, and is never
    # given the chance to send it.
    Scenario() \
        .given(a_model := _a_model_answering(some_failure,
                                             _an_answer(AN_ANSWER_NEVER_ASKED_FOR))) \
        .when(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL], _the_answer_in,
                                         attempts=SOME_ATTEMPTS, within=SOME_LIMIT)) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize(("some_failure", "category"), [
    pytest.param(ModelRefused(SOME_WORDS, category=SOME_CATEGORY), SOME_CATEGORY,
                 id="the model declined"),
    pytest.param(AnswerTruncated(SOME_WORDS), None, id="its answer was cut short")
])
def test_why_a_model_did_not_answer_is_logged(
    some_failure: ModelDidNotAnswer, category: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    # The caller is told only that there is no answer, so this is the one place that can.
    Scenario() \
        .given(a_model := _a_model_answering(some_failure)) \
        .when(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL], _the_answer_in,
                                         attempts=SOME_ATTEMPTS, within=SOME_LIMIT)) \
        .then(one_record_was_logged(caplog, "agent_runtime.asking", logging.WARNING,
                                    "model did not answer",
                                    values={"failure": SOME_WORDS, "category": category}))


@pytest.mark.unit
def test_an_answer_that_could_not_be_used_is_logged_with_the_tries_left(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(a_model := _a_model_answering(_a_reply_in_prose(), _an_answer(SOME_ANSWER))) \
        .when(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL], _the_answer_in,
                                         attempts=SOME_ATTEMPTS, within=SOME_LIMIT)) \
        .then(one_record_was_logged(caplog, "agent_runtime.asking", logging.WARNING,
                                    "model answer could not be used",
                                    values={"tries_left": SOME_ATTEMPTS - 1}))


@pytest.mark.unit
def test_no_usable_answer_in_every_attempt_is_no_answer_and_no_more_is_asked() -> None:
    # The model has an answer left for a third ask, and is never given it: a
    # caller that reads messages in order holds up every one behind this one
    # for as long as it keeps asking.
    Scenario() \
        .given(a_model := _a_model_answering(_a_reply_in_prose(), _a_reply_in_prose(),
                                             _an_answer(AN_ANSWER_NEVER_ASKED_FOR))) \
        .when(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL], _the_answer_in,
                                         attempts=SOME_ATTEMPTS, within=SOME_LIMIT)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_every_attempt_asks_the_same_question_with_the_same_tools() -> None:
    asked: Kept[Transcript] = Kept()
    offered: Kept[list[ToolDefinition]] = Kept()

    Scenario() \
        .given(a_model := _a_model_answering(_a_reply_in_prose(), _an_answer(SOME_ANSWER),
                                             asked=asked, offered=offered)) \
        .when(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL], _the_answer_in,
                                         attempts=SOME_ATTEMPTS, within=SOME_LIMIT)) \
        .then(all_of(_each_was(asked, SOME_QUESTION, times=SOME_ATTEMPTS),
                     _each_was(offered, [SOME_TOOL], times=SOME_ATTEMPTS)))


@pytest.mark.unit
def test_every_ask_is_given_what_those_before_it_left_of_the_time() -> None:
    # Given the whole limit each, two slow asks take twice as long as the caller said,
    # and whatever it holds meanwhile is let go under it.
    some_time_an_ask_takes = 25.0
    given = Kept[float | None]()
    a_clock = _AClock()

    Scenario() \
        .given(a_model := _a_model_answering(
            _a_reply_in_prose(), _an_answer(SOME_ANSWER), given=given,
            meanwhile=lambda: a_clock.moves_on(some_time_an_ask_takes)
        )) \
        .when(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL], _the_answer_in,
                                         attempts=SOME_ATTEMPTS, within=SOME_LIMIT,
                                         now=a_clock)) \
        .then(these_were_collected(given, [SOME_LIMIT, SOME_LIMIT - some_time_an_ask_takes]))


@pytest.mark.unit
@pytest.mark.parametrize("some_failure", [
    pytest.param(ModelUnavailable("dont-care outage"), id="it could not be reached"),
    pytest.param(OutOfTime("dont-care limit"), id="its time was up")
])
def test_a_model_that_gave_no_turn_at_all_is_not_asked_again(some_failure: Exception) -> None:
    # Not unanswered: it is the provider, not the question, and it reaches the caller as
    # it was raised.
    Scenario() \
        .given(a_model := _a_model_answering(some_failure,
                                             _an_answer(AN_ANSWER_NEVER_ASKED_FOR))) \
        .when(attempting(lambda: ask_until_answered(a_model, SOME_QUESTION, [SOME_TOOL],
                                                    _the_answer_in, attempts=SOME_ATTEMPTS,
                                                    within=SOME_LIMIT))) \
        .then(the_same_error_reached_the_caller(some_failure))


class _AClock:
    """A clock that stands still until it is moved on."""

    def __init__(self) -> None:
        self._seconds = 0.0

    def __call__(self) -> float:
        return self._seconds

    def moves_on(self, seconds: float) -> None:
        self._seconds += seconds


def _the_answer_in(turn: Turn) -> str | None:
    """The caller's reading: the answer the turn submitted, or None."""
    answering = the_call(turn, SOME_TOOL.name)

    return None if answering is None else str(answering.arguments[SOME_FIELD])


def _a_model_answering(*answers: Turn | Exception,
                       asked: Kept[Transcript] | None = None,
                       offered: Kept[list[ToolDefinition]] | None = None,
                       given: Kept[float | None] | None = None,
                       meanwhile: Callable[[], None] = lambda: None) -> LLMClient:
    """Answers each call from the list in turn - raising where the answer is an
    error - and keeps what it was asked and the time it was `given`, `meanwhile`
    happening while it answers. Asked more times than it has answers, it fails the
    test rather than repeating its last one."""
    class InTurn:
        def __init__(self) -> None:
            self._remaining = list(answers)

        def converse(self,
                     transcript: Transcript,
                     tools: list[ToolDefinition],
                     max_tokens: int | None = None, *,
                     within: float | None = None) -> Turn:
            if asked is not None:
                asked.take(transcript)
            if offered is not None:
                offered.take(tools)
            if given is not None:
                given.take(within)

            if not self._remaining:
                raise AssertionError("The model was called more times than the test expected.")

            meanwhile()
            answer = self._remaining.pop(0)

            if isinstance(answer, Exception):
                raise answer

            return answer

    return InTurn()


def _an_answer(answer: str) -> Turn:
    dont_care_call_id = "dont-care-call-id"
    dont_care_tokens = 0

    return Turn(text="",
                tool_calls=[ToolCall(id=dont_care_call_id, name=SOME_TOOL.name,
                                     arguments={SOME_FIELD: answer})],
                input_tokens=dont_care_tokens, output_tokens=dont_care_tokens)


def _a_reply_in_prose() -> Turn:
    dont_care_prose = "dont-care prose"
    dont_care_tokens = 0

    return Turn(text=dont_care_prose, tool_calls=[], input_tokens=dont_care_tokens,
                output_tokens=dont_care_tokens)


def _each_was[T](kept: Kept[T], expected: T, *, times: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if kept.taken != [expected] * times:
            raise AssertionError(
                f"Expected the model asked {times} times with [{expected}] each time; "
                f"it was asked with {kept.taken}.")

        return True

    return assertion
