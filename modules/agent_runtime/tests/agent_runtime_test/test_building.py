"""Which client a caller is handed, over the provider it was given.

None of it is the choosing - the caller already chose, by handing over a
`ModelProvider`. What this pins is the rest of the factory's job: a caller that
asked for a receipt is handed a client that keeps one, a caller that did not is
answered all the same, a malformed answer is asked for once more whoever asked,
and the policy a client was built with is what the provider is asked for.

The order the wrappers go in is the one nothing else would catch. Asked again
inside the recorder, a malformed answer would leave a receipt of the second call
alone, and what the first cost would be in no receipt at all.

The whole path - factory, recorder, a vendor's provider and its SDK - is driven
in `llm_anthropic`'s suite, where a provider that reaches a vendor can be built.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from agent_runtime import (
    AnswerMalformed,
    Ask,
    LLMClient,
    ModelPolicy,
    Reasoning,
    ToolCall,
    ToolDefinition,
    Transcript,
    Turn,
    build_llm_client,
)
from agent_runtime.recorded_client import BRIEF_DIGEST_KEY, EFFORT_KEY
from argus_testkit import Assertion, Scenario, all_of, attempting, the_answer_was
from core.replay import ADDED_KEY, Replay

from agent_runtime_test.framework.llm import a_turn_that_said
from agent_runtime_test.framework.replay import (
    KeptEntries,
    a_recorder_that_keeps_what_it_is_given,
)

SOME_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"
# Whichever model and policy a client is built under, where the case is about
# something else.
DONT_CARE_MODEL = "dont-care-model"
DONT_CARE_POLICY = ModelPolicy(model=DONT_CARE_MODEL)

# Room of its own, stated rather than defaulted: the policy has to reach the
# provider whole, so every field of it is set to something a default is not.
SOME_ROOM = 128_000
SOME_BRIEF = "some standing brief"
DONT_CARE_TRANSCRIPT: Transcript = [Ask(text="dont care what was asked")]
SOME_TOOL = ToolDefinition(name="submit_answer", description="Takes the answer.",
                           properties={"answer": {"type": "string"}}, required=["answer"])


@pytest.mark.unit
def test_a_caller_that_asked_for_no_receipt_is_answered_all_the_same() -> None:
    some_answer = a_turn_that_said("some answer")

    Scenario() \
        .given(
            an_agent_that_is_not_recording := None
        ) \
        .when(
            lambda: _asked(build_llm_client(_a_provider(some_answer),
                                            an_agent_that_is_not_recording, DONT_CARE_POLICY))
        ) \
        .then(
            the_answer_was(some_answer)
        )


@pytest.mark.unit
def test_a_caller_that_asked_to_keep_a_receipt_is_handed_one_that_does() -> None:
    # The wrapping happens in the factory rather than at the call site, because
    # the recorder has to be told which model it is recording - which the
    # policy says, and the client it wraps cannot be asked.
    some_policy = ModelPolicy(model="claude-haiku-4-5")

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given(),
            an_incident_keeping_its_receipts := Replay(SOME_INCIDENT_ID, recorded.take)
        ) \
        .when(
            lambda: _asked(build_llm_client(_a_provider(), an_incident_keeping_its_receipts,
                                            some_policy))
        ) \
        .then(
            _the_receipts_kept_were(recorded, calls=1, model=some_policy.model)
        )


@pytest.mark.unit
def test_a_malformed_answer_is_asked_for_again_with_a_receipt_of_each_call() -> None:
    # Two calls were made and two were billed, so an incident's receipts that
    # held only the one that answered would not add up to what it cost.
    #
    # Each says how it was asked, too: the same way, since it is one request
    # sent twice.
    a_malformed_answer = AnswerMalformed("dont care")
    dont_care_answer = a_turn_that_said("dont care what it said")
    some_policy = ModelPolicy(model="claude-haiku-4-5", effort=Reasoning.LOW, brief=SOME_BRIEF)

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given(),
            an_incident_keeping_its_receipts := Replay(SOME_INCIDENT_ID, recorded.take)
        ) \
        .when(
            lambda: _asked(build_llm_client(_a_provider(a_malformed_answer, dont_care_answer),
                                            an_incident_keeping_its_receipts, some_policy))
        ) \
        .then(all_of(
            _the_receipts_kept_were(recorded, calls=2, model=some_policy.model),
            _each_receipt_says_it_was_asked_under(recorded, some_policy)
        ))


@pytest.mark.unit
def test_an_answer_short_of_a_key_its_tool_requires_is_asked_for_again_and_kept() -> None:
    # Whichever provider answered, and whether or not it checks. The receipt of
    # the first holds what the model wrote: refused inside the recorder, it
    # would say only that something was wrong with an answer nobody can read. The
    # second's holds the request as it was made: the first answer, and what did
    # not fit in it.
    an_answer_short_of_its_key = _an_answer_giving({"another_key": "some words"})
    an_answer_that_fits = _an_answer_giving({"answer": "some answer"})

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given(),
            an_incident_keeping_its_receipts := Replay(SOME_INCIDENT_ID, recorded.take)
        ) \
        .when(
            lambda: _asked(build_llm_client(
                _a_provider(an_answer_short_of_its_key, an_answer_that_fits),
                an_incident_keeping_its_receipts, DONT_CARE_POLICY), offering=[SOME_TOOL])
        ) \
        .then(all_of(
            _the_answer_called_with({"answer": "some answer"}),
            _the_receipts_hold_the_turns(recorded, an_answer_short_of_its_key,
                                         an_answer_that_fits),
            _the_second_was_asked_with(recorded, an_answer_short_of_its_key,
                                       "submit_answer: answer is missing")
        ))


@pytest.mark.unit
def test_a_second_answer_short_of_the_key_reaches_the_caller_billed_for_both() -> None:
    first = _an_answer_giving({}, input_tokens=3_104, output_tokens=900)
    second = _an_answer_giving({}, input_tokens=3_104, output_tokens=410)

    Scenario() \
        .given(
            a_provider := _a_provider(first, second)
        ) \
        .when(
            attempting(lambda: _asked(build_llm_client(a_provider, None, DONT_CARE_POLICY),
                                      offering=[SOME_TOOL]))
        ) \
        .then(
            _it_was_malformed_and_billed(
                second.input_tokens, second.output_tokens,
                before_it=first.input_tokens + first.output_tokens))


@pytest.mark.unit
def test_the_provider_is_asked_for_a_client_under_the_callers_policy() -> None:
    # The provider is the one who knows how its vendor spells a model and an
    # effort, so the policy has to reach it whole. A factory that built the
    # client under a policy of its own would answer every agent as the same
    # one - in the same shape, and billed differently.
    some_policy = ModelPolicy(model="claude-haiku-4-5", effort=Reasoning.LOW,
                              max_output_tokens=SOME_ROOM, brief=SOME_BRIEF,
                              one_tool_call_per_turn=True)
    a_provider = _a_provider()

    Scenario() \
        .when(
            lambda: build_llm_client(a_provider, None, some_policy)
        ) \
        .then(
            _the_provider_was_asked_under(a_provider, some_policy)
        )


class _AProvider:
    """A `ModelProvider` handing out one prepared client, remembering the
    policy it was asked under.

    Hand-written rather than autospecced: `ModelProvider` is a Protocol, and
    `create_autospec` does not strip `self` from a Protocol's signature.
    """

    def __init__(self, answers: list[Turn | Exception]) -> None:
        self.asked_under: list[ModelPolicy] = []
        self._answers = answers

    @property
    def name(self) -> str:
        return "some-provider"

    def client(self, policy: ModelPolicy, /) -> LLMClient:
        self.asked_under.append(policy)

        return _AClientThatSaid(self._answers)


class _AClientThatSaid:
    """An `LLMClient` answering each call with the next prepared answer, raising
    where it is an error."""

    def __init__(self, answers: list[Turn | Exception]) -> None:
        self._answers = list(answers)

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 *,
                 within: float | None = None) -> Turn:
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer

        return answer


def _a_provider(*answers: Turn | Exception) -> _AProvider:
    """A provider whose client gives these answers in order - one that no case
    is about, where none is named."""
    return _AProvider(list(answers) or [a_turn_that_said("dont care what it said")])


def _an_answer_giving(arguments: dict[str, Any],
                      *, input_tokens: int = 1, output_tokens: int = 1) -> Turn:
    """A turn calling `SOME_TOOL` with `arguments`."""
    return Turn(text="", input_tokens=input_tokens, output_tokens=output_tokens,
                tool_calls=[ToolCall(id="dont-care-id", name=SOME_TOOL.name,
                                     arguments=arguments)])


def _asked(client: LLMClient, offering: Sequence[ToolDefinition] = ()) -> Turn:
    return client.converse(DONT_CARE_TRANSCRIPT, list(offering))


def _the_answer_called_with(arguments: dict[str, Any]) -> Assertion[Turn]:
    def assertion(turn: Turn) -> bool:
        given = [call.arguments for call in turn.tool_calls]
        if given != [arguments]:
            raise AssertionError(f"Expected one call with {arguments}, got {given}.")

        return True

    return assertion


def _the_receipts_hold_the_turns(recorded: KeptEntries, *turns: Turn) -> Assertion[object]:
    def assertion(_: object) -> bool:
        expected = [turn.model_dump(mode="json") for turn in turns]
        kept = [entry.response for entry in recorded.taken]
        if kept != expected:
            raise AssertionError(f"Expected the receipts to hold {expected}, got {kept}.")

        return True

    return assertion


def _the_second_was_asked_with(recorded: KeptEntries, answer: Turn,
                               what_did_not_fit: str) -> Assertion[object]:
    """That the second receipt's request continues the first's with `answer`, then
    its call's failed result naming the place that did not fit."""
    def assertion(_: object) -> bool:
        _, second = recorded.taken
        added: Any = second.request.get(ADDED_KEY)

        if added is None or added[:-1] != [answer.model_dump(mode="json")]:
            raise AssertionError(
                f"Expected the first request continued with {answer}, got {second.request}")

        results = [(result["failed"], what_did_not_fit in result["content"])
                   for result in added[-1]["results"]]
        if results != [(True, True)]:
            raise AssertionError(
                f"Expected one failed result saying [{what_did_not_fit}], got {added[-1]}")

        return True

    return assertion


def _it_was_malformed_and_billed(input_tokens: int, output_tokens: int,
                                 *, before_it: int) -> Assertion[object]:
    def assertion(outcome: object) -> bool:
        if not isinstance(outcome, AnswerMalformed):
            raise AssertionError(f"Expected a malformed answer, got {outcome!r}.")

        billed = (outcome.billed.input_tokens, outcome.billed.output_tokens,
                  outcome.billed.failed_attempt_tokens)
        if billed != (input_tokens, output_tokens, before_it):
            raise AssertionError(
                f"Expected it billed {(input_tokens, output_tokens, before_it)}, the last the "
                f"attempt before it, got {billed}.")

        return True

    return assertion


def _the_provider_was_asked_under(provider: _AProvider,
                                  policy: ModelPolicy) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if provider.asked_under != [policy]:
            raise AssertionError(
                f"Expected the provider asked for one client under [{policy}], got "
                f"{provider.asked_under}."
            )

        return True

    return assertion


def _each_receipt_says_it_was_asked_under(recorded: KeptEntries,
                                          policy: ModelPolicy) -> Assertion[object]:
    def assertion(_: object) -> bool:
        expected = (policy.effort.value, policy.brief_digest)
        said = [(entry.request.get(EFFORT_KEY), entry.request.get(BRIEF_DIGEST_KEY))
                for entry in recorded.taken]

        if any(one != expected for one in said):
            raise AssertionError(
                f"Expected every receipt to say {expected}, the effort and the brief's "
                f"digest, got {said}.")

        return True

    return assertion


def _the_receipts_kept_were(recorded: KeptEntries,
                            *, calls: int, model: str) -> Assertion[object]:
    """One receipt a call, each naming the model that was asked."""
    def assertion(_: object) -> bool:
        kept = [entry.target for entry in recorded.taken]

        if kept != [model] * calls:
            raise AssertionError(
                f"Expected [{calls}] receipts naming [{model}], got {kept}.")

        return True

    return assertion
