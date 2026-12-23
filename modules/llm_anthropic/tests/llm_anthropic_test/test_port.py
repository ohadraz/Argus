"""The model provider's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Anthropic
adapter against `anthropic_double`, served on loopback for this suite by the
conftest and emptied after each case, its answers seeded as Anthropic writes
them (`framework/anthropic_world.py`), and the in-memory double
(`model_provider_double`). A promise one keeps and the other does not fails
here, so the double cannot drift from the port, and the port names nothing only
Anthropic's wire could answer.

The promises and nothing beyond them. Thinking as it is asked for, caching, the
standing brief, strict schemas, the arguments the model wrote in its own call
syntax, streaming, which statuses are unavailable and the SDK's retries of them,
and the key a stand-in is asked with are the wire suites'. Since the stand-in
serves what it was seeded whatever it is asked, nothing here says a result was
matched to its call - only that a conversation carrying one is answered.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Final, Protocol

import anthropic
import httpx2
import pytest
from agent_runtime import (
    AnswerTruncated,
    Ask,
    Exchange,
    ModelDidNotAnswer,
    ModelProvider,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    RequestRejected,
    ToolCall,
    ToolDefinition,
    ToolResult,
    ToolResults,
    Turn,
    TurnPaused,
)
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    the_answer_was,
)
from core.models import ModelPolicy
from llm_anthropic import GEN_AI_PROVIDER_ANTHROPIC, MODEL, AnthropicProvider, AnthropicSettings
from model_provider_double import (
    Answer,
    Asked,
    InMemoryModel,
    ModelState,
    Pausing,
    Refusing,
    Rejecting,
    Slow,
    Truncating,
)

from llm_anthropic_test.framework.anthropic_world import a_seed_for

# The seed's name, as each row's provider gives it: the double is told it, and
# Anthropic is Anthropic.
THE_NAME: Final = GEN_AI_PROVIDER_ANTHROPIC

A_POLICY: Final = ModelPolicy(model=MODEL)
A_POLICY_ALLOWING_ONE_CALL: Final = ModelPolicy(model=MODEL, one_tool_call_per_turn=True)
THE_ROOM_IT_GIVES: Final = A_POLICY.max_output_tokens
SOME_ROOM: Final = THE_ROOM_IT_GIVES // 2

SOME_QUESTION: Final = [Ask(text="some question")]
SOME_ARGUMENT: Final = "some_argument"
SOME_VALUE: Final = "some value"
SOME_TOOL: Final = ToolDefinition(name="some_tool", description="some tool",
                                  properties={SOME_ARGUMENT: {"type": "string"}},
                                  required=[SOME_ARGUMENT])
SOME_OTHER_TOOL: Final = ToolDefinition(name="some_other_tool", description="some other tool",
                                        properties={}, required=[])
SOME_CALL: Final = ToolCall(id="toolu_some", name=SOME_TOOL.name,
                            arguments={SOME_ARGUMENT: SOME_VALUE})
SOME_OTHER_CALL: Final = ToolCall(id="toolu_some_other", name=SOME_OTHER_TOOL.name, arguments={})
SOME_RESULT: Final = "some result"

SOME_WORDS: Final = "some answer"
SOME_REASONING: Final = "some reasoning"
SOME_REASON_FOR_REJECTING: Final = "some reason the request was rejected"

SOME_OUTPUT_TOKENS: Final = 30
SOME_CACHE_READ_TOKENS: Final = 800
SOME_CACHE_WRITE_TOKENS: Final = 60
SOME_UNCACHED_INPUT_TOKENS: Final = 120
# The whole prompt, its cached parts included, so that a turn holding both cache
# counts is one a provider could report.
SOME_INPUT_TOKENS: Final = (
    SOME_UNCACHED_INPUT_TOKENS + SOME_CACHE_READ_TOKENS + SOME_CACHE_WRITE_TOKENS
)
NO_TOKENS: Final = 0
A_COUNT_BELOW_ZERO: Final = -1

DONT_CARE_KEY: Final = "dont-care"
# Where nothing listens, by address rather than by name.
A_PORT_NOTHING_LISTENS_ON: Final = "http://127.0.0.1:9"
# The SDK asked once: its retries are the wire suite's, and the backoff between
# them would be waited through here.
NO_RETRIES: Final = 0

# Time enough for no answer here to take, and too little for one held: the
# adapter waits this long for a held call, the suite's one real wait.
SOME_SECONDS: Final = 60.0
TOO_LITTLE_TIME: Final = 0.05
NO_TIME: Final = 0.0


def _a_turn(text: str = "", *calls: ToolCall, reasoning: str = "",
            output_tokens: int = SOME_OUTPUT_TOKENS) -> Turn:
    return Turn(text=text, reasoning=reasoning, tool_calls=list(calls),
                input_tokens=SOME_INPUT_TOKENS, output_tokens=output_tokens)


def _billed(output_tokens: int = SOME_OUTPUT_TOKENS) -> Turn:
    """What a failed attempt was billed: all four counts, and nothing else."""
    return Turn(text="", tool_calls=[], input_tokens=SOME_INPUT_TOKENS,
                output_tokens=output_tokens, cache_read_tokens=SOME_CACHE_READ_TOKENS,
                cache_write_tokens=SOME_CACHE_WRITE_TOKENS)


class _StandsUp(Protocol):
    def __call__(self, answers: tuple[Answer, ...], stand_in: str, *,
                 nowhere: anthropic.Anthropic | None = ...) -> ModelProvider:
        ...


def _in_memory(answers: tuple[Answer, ...], stand_in: str, *,
               nowhere: anthropic.Anthropic | None = None) -> ModelProvider:
    return InMemoryModel(ModelState(name=THE_NAME, answers=answers),
                         unreachable=nowhere is not None)


def _anthropic(answers: tuple[Answer, ...], stand_in: str, *,
               nowhere: anthropic.Anthropic | None = None) -> ModelProvider:
    """Anthropic over the stand-in, each answer seeded in the order it is to be
    given - or, handed an SDK onto nowhere, over that. An answer slow to arrive
    holds the next call, which outlasts any time given until the stand-in is
    reset after the case."""
    for answer in answers:
        if isinstance(answer, Slow):
            httpx2.post(f"{stand_in}/double-control/hold").raise_for_status()
            answer = answer.answer

        httpx2.post(f"{stand_in}/double-control/seed", json=a_seed_for(answer)).raise_for_status()

    return AnthropicProvider(
        as_handed(AnthropicSettings)(anthropic_api_key=DONT_CARE_KEY, anthropic_base_url=stand_in),
        sdk=nowhere
    )


@pytest.fixture
def nowhere() -> Iterator[anthropic.Anthropic]:
    """An SDK onto a provider nothing reaches, closed after the case. Refused at
    its transport, beneath the SDK, so no case waits on a connection the machine
    takes seconds to refuse, and asked once, so none waits through a backoff."""
    sdk = anthropic.Anthropic(api_key=DONT_CARE_KEY, base_url=A_PORT_NOTHING_LISTENS_ON,
                              max_retries=NO_RETRIES,
                              http_client=httpx2.Client(transport=httpx2.MockTransport(_refused)))

    try:
        yield sdk
    finally:
        sdk.close()


def _refused(request: httpx2.Request) -> httpx2.Response:
    """What a connect to a port nothing listens on comes to."""
    raise httpx2.ConnectError("connection refused", request=request)


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_anthropic, id="anthropic")
])


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_provider_is_named_as_telemetry_files_its_calls(stand_up: _StandsUp,
                                                            stand_in: str) -> None:
    Scenario() \
        .given(provider := stand_up((), stand_in)) \
        .when(lambda: provider.name) \
        .then(the_answer_was(THE_NAME))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("given", [
    pytest.param(_a_turn(SOME_WORDS), id="words"),
    pytest.param(_a_turn("", SOME_CALL), id="one-call"),
    pytest.param(_a_turn(SOME_WORDS, SOME_CALL, SOME_OTHER_CALL), id="words-and-two-calls"),
    pytest.param(_a_turn(SOME_WORDS, reasoning=SOME_REASONING), id="what-it-reasoned"),
    pytest.param(_a_turn(reasoning=SOME_REASONING), id="only-what-it-reasoned"),
    pytest.param(Turn(text=SOME_WORDS, tool_calls=[], input_tokens=SOME_INPUT_TOKENS,
                      output_tokens=SOME_OUTPUT_TOKENS, cache_read_tokens=SOME_CACHE_READ_TOKENS,
                      cache_write_tokens=SOME_CACHE_WRITE_TOKENS),
                 id="what-a-cached-prompt-cost")
])
def test_a_turn_is_answered_as_the_model_gave_it(stand_up: _StandsUp, stand_in: str,
                                                 given: Turn) -> None:
    # Its words, its reasoning apart from them, each call with the id a result
    # answers it by, in order, and the four counts it was billed - what a loop
    # dispatches on, a reader learns from and a budget charges.
    Scenario() \
        .given(provider := stand_up((given,), stand_in)) \
        .when(lambda: provider.client(A_POLICY).converse(SOME_QUESTION,
                                                         [SOME_TOOL, SOME_OTHER_TOOL])) \
        .then(the_answer_was(given))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_conversation_carrying_an_earlier_exchange_is_answered(stand_up: _StandsUp,
                                                                 stand_in: str) -> None:
    Scenario() \
        .given(the_answer_after_it := _a_turn(SOME_WORDS)) \
        .given(provider := stand_up((_a_turn("", SOME_CALL), the_answer_after_it), stand_in)) \
        .given(client := provider.client(A_POLICY)) \
        .given(the_earlier_turn := client.converse(SOME_QUESTION, [SOME_TOOL])) \
        .when(lambda: client.converse(
            [*SOME_QUESTION, the_earlier_turn,
             ToolResults(results=[ToolResult(call_id=SOME_CALL.id, content=SOME_RESULT)])],
            [SOME_TOOL]
        )) \
        .then(the_answer_was(the_answer_after_it))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("given", "raised"), [
    pytest.param(Refusing(billed=_billed()), ModelRefused, id="a-refusal"),
    pytest.param(Truncating(billed=_billed(output_tokens=THE_ROOM_IT_GIVES)), AnswerTruncated,
                 id="a-truncation"),
    pytest.param(Pausing(billed=_billed()), TurnPaused, id="a-pause")
])
def test_an_answer_the_model_did_not_give_is_raised_with_what_it_was_billed(
    stand_up: _StandsUp, stand_in: str, given: Refusing | Truncating | Pausing,
    raised: type[ModelDidNotAnswer]
) -> None:
    # Not answering is not free: a refusal is a complete response, and a turn
    # cut short generated to its cap.
    Scenario() \
        .given(provider := stand_up((given,), stand_in)) \
        .when(attempting(lambda: provider.client(A_POLICY).converse(SOME_QUESTION, [SOME_TOOL]))) \
        .then(_raised_billed(raised, given.billed))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_request_rejected_as_asked_is_said_in_the_providers_words(stand_up: _StandsUp,
                                                                    stand_in: str) -> None:
    Scenario() \
        .given(provider := stand_up((Rejecting(said=SOME_REASON_FOR_REJECTING),), stand_in)) \
        .when(attempting(lambda: provider.client(A_POLICY).converse(SOME_QUESTION, [SOME_TOOL]))) \
        .then(_rejected_saying(SOME_REASON_FOR_REJECTING))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_provider_nothing_reaches_is_unavailable(stand_up: _StandsUp, stand_in: str,
                                                   nowhere: anthropic.Anthropic) -> None:
    Scenario() \
        .given(provider := stand_up((_a_turn(SOME_WORDS),), stand_in, nowhere=nowhere)) \
        .when(attempting(lambda: provider.client(A_POLICY).converse(SOME_QUESTION, [SOME_TOOL]))) \
        .then(an_error_was_raised(ModelUnavailable))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("within", [NO_TIME, -SOME_SECONDS], ids=["none-left", "overdrawn"])
def test_a_question_given_no_time_is_out_of_time(stand_up: _StandsUp, stand_in: str,
                                                 within: float) -> None:
    Scenario() \
        .given(provider := stand_up((_a_turn(SOME_WORDS),), stand_in)) \
        .when(attempting(lambda: provider.client(A_POLICY).converse(SOME_QUESTION, [SOME_TOOL],
                                                                    within=within))) \
        .then(an_error_was_raised(OutOfTime))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("within", [NO_TIME, -SOME_SECONDS], ids=["none-left", "overdrawn"])
def test_a_question_given_no_time_takes_no_answer(stand_up: _StandsUp, stand_in: str,
                                                  within: float) -> None:
    # The answer still there for the next question is the proof nothing was
    # asked.
    Scenario() \
        .given(provider := stand_up((_a_turn(SOME_WORDS),), stand_in)) \
        .given(client := provider.client(A_POLICY)) \
        .given(attempting(
            lambda: client.converse(SOME_QUESTION, [SOME_TOOL], within=within))()) \
        .when(lambda: client.converse(SOME_QUESTION, [SOME_TOOL])) \
        .then(the_answer_was(_a_turn(SOME_WORDS)))


@pytest.mark.integration
@EVERY_ADAPTER
def test_an_answer_slower_than_the_time_given_is_out_of_time(stand_up: _StandsUp,
                                                             stand_in: str) -> None:
    Scenario() \
        .given(provider := stand_up((Slow(answer=_a_turn(SOME_WORDS), seconds=SOME_SECONDS),),
                                    stand_in)) \
        .when(attempting(lambda: provider.client(A_POLICY).converse(
            SOME_QUESTION, [SOME_TOOL], within=TOO_LITTLE_TIME))) \
        .then(an_error_was_raised(OutOfTime))


@pytest.mark.unit
@pytest.mark.parametrize(("max_tokens", "room"), [
    pytest.param(SOME_ROOM, SOME_ROOM, id="the-callers"),
    pytest.param(None, THE_ROOM_IT_GIVES, id="the-policys")
])
def test_the_double_keeps_each_question_with_the_room_it_was_given(max_tokens: int | None,
                                                                   room: int) -> None:
    Scenario() \
        .given(provider := InMemoryModel(ModelState(name=THE_NAME,
                                                    answers=(_a_turn(SOME_WORDS),)))) \
        .when(lambda: _asked_after(provider, max_tokens)) \
        .then(the_answer_was([Asked(policy=A_POLICY, transcript=tuple(SOME_QUESTION),
                                    tools=(SOME_TOOL,), room=room)]))


@pytest.mark.unit
def test_the_double_keeps_each_question_as_it_stood_when_asked() -> None:
    # A loop appends each turn, and what the model is told next, to the list it
    # asked with: a question kept by reference would hold the conversation after it.
    Scenario() \
        .given(provider := InMemoryModel(ModelState(
            name=THE_NAME, answers=(_a_turn("", SOME_CALL), _a_turn(SOME_WORDS))
        ))) \
        .given(client := provider.client(A_POLICY)) \
        .given(some_conversation := list[Exchange](SOME_QUESTION)) \
        .given(the_earlier_turn := client.converse(some_conversation, [SOME_TOOL])) \
        .given(calling(lambda: some_conversation.extend([
            the_earlier_turn,
            ToolResults(results=[ToolResult(call_id=SOME_CALL.id, content=SOME_RESULT)])
        ]))) \
        .given(calling(lambda: client.converse(some_conversation, [SOME_TOOL]))) \
        .when(lambda: provider.asked[0].transcript) \
        .then(the_answer_was(tuple(SOME_QUESTION)))


@pytest.mark.unit
@pytest.mark.parametrize("answers", [
    pytest.param((_a_turn("", SOME_CALL, SOME_CALL),), id="two-calls-under-one-id"),
    pytest.param((_a_turn("", SOME_CALL), _a_turn("", SOME_CALL)),
                 id="one-id-given-in-two-turns"),
    pytest.param((Refusing(billed=_a_turn(SOME_WORDS)),), id="a-billed-attempt-carrying-words"),
    pytest.param((Pausing(billed=_a_turn("", SOME_CALL)),), id="a-billed-attempt-carrying-calls"),
    pytest.param((_a_turn(SOME_WORDS, output_tokens=A_COUNT_BELOW_ZERO),),
                 id="a-count-below-zero")
])
def test_the_double_refuses_a_seed_no_model_could_answer_with(
    answers: tuple[Answer, ...]
) -> None:
    Scenario() \
        .when(attempting(lambda: InMemoryModel(ModelState(name=THE_NAME, answers=answers)))) \
        .then(an_error_was_raised(ValueError))


@pytest.mark.unit
@pytest.mark.parametrize(("answers", "policy"), [
    pytest.param((), A_POLICY, id="no-answer-left"),
    pytest.param((_a_turn("", SOME_CALL, SOME_OTHER_CALL),), A_POLICY_ALLOWING_ONE_CALL,
                 id="two-calls-for-a-client-allowed-one"),
    pytest.param((_a_turn(SOME_WORDS, output_tokens=THE_ROOM_IT_GIVES + 1),), A_POLICY,
                 id="a-turn-longer-than-its-room"),
    pytest.param((Truncating(billed=_billed(output_tokens=THE_ROOM_IT_GIVES + 1)),), A_POLICY,
                 id="an-attempt-billed-longer-than-its-room")
])
def test_the_double_says_a_question_its_seed_could_not_answer_is_the_cases_mistake(
    answers: tuple[Answer, ...], policy: ModelPolicy
) -> None:
    Scenario() \
        .given(provider := InMemoryModel(ModelState(name=THE_NAME, answers=answers))) \
        .when(attempting(lambda: provider.client(policy).converse(SOME_QUESTION,
                                                                  [SOME_TOOL, SOME_OTHER_TOOL]))) \
        .then(an_error_was_raised(AssertionError))


@pytest.mark.unit
@pytest.mark.parametrize("within", [SOME_SECONDS, None], ids=["time-enough", "no-bound"])
def test_the_double_gives_a_slow_answer_to_a_question_with_time_for_it(
        within: float | None) -> None:
    # The double alone: the stand-in holds a call until it is reset, which no
    # time given outlasts.
    some_turn = _a_turn(SOME_WORDS)

    Scenario() \
        .given(provider := InMemoryModel(ModelState(
            name=THE_NAME, answers=(Slow(answer=some_turn, seconds=SOME_SECONDS),)))) \
        .when(lambda: provider.client(A_POLICY).converse(SOME_QUESTION, [SOME_TOOL],
                                                         within=within)) \
        .then(the_answer_was(some_turn))


@pytest.mark.unit
def test_the_double_refuses_an_answer_that_takes_no_time_as_slow() -> None:
    Scenario() \
        .when(attempting(lambda: InMemoryModel(ModelState(
            name=THE_NAME, answers=(Slow(answer=_a_turn(SOME_WORDS), seconds=NO_TIME),))))) \
        .then(an_error_was_raised(ValueError))


def _asked_after(provider: InMemoryModel, max_tokens: int | None) -> list[Asked]:
    provider.client(A_POLICY).converse(SOME_QUESTION, [SOME_TOOL], max_tokens=max_tokens)

    return provider.asked


def _raised_billed(raised: type[ModelDidNotAnswer], expected: Turn) -> Assertion[object]:
    def assertion(error: object) -> bool:
        if not isinstance(error, raised):
            raise AssertionError(f"Expected {raised.__name__}, got {error!r}.")

        if error.billed != expected:
            raise AssertionError(
                f"Expected the attempt to carry what it was billed, {expected!r}; "
                f"it carried {error.billed!r}."
            )

        return True

    return assertion


def _rejected_saying(words: str) -> Assertion[object]:
    def assertion(error: object) -> bool:
        if not isinstance(error, RequestRejected) or not str(error).endswith(words):
            raise AssertionError(
                f"Expected the request rejected, ending [{words}]; got {error!r}."
            )

        return True

    return assertion
