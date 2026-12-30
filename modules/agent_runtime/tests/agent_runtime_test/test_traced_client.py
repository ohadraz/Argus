"""Every model call Argus makes, as a span and its measurements.

An `LLMClient` that wraps another and reports what passed through it - a
decorator for the reason `RecordedLLMClient` is one, and beside it rather than
instead of it: the replay log stands in for a call, and this tells whoever is
reading a trace what the call was, what it cost and how long it took.

Spelled in OTel's GenAI semantic conventions throughout, because a backend that
knows them draws a model call as one without being told. Two things are pinned
here rather than left to whoever reads a dashboard: that a turn's input is the
convention's, every token that went in, reported once; and what a stop is
called, where the convention and Anthropic disagree.

The tracer and meter are an SDK's in-memory pair, handed in where the process's
own would otherwise be taken, so nothing here touches global state.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from agent_runtime import (
    Ask,
    ModelPolicy,
    Notice,
    Reasoning,
    ToolCall,
    ToolDefinition,
    ToolResult,
    ToolResults,
    Transcript,
    Turn,
)
from agent_runtime.client import AnswerTruncated, LLMClient, ModelRefused
from agent_runtime.traced_client import TracedLLMClient
from argus_testkit import (
    Assertion,
    Scenario,
    a_clock_reading,
    all_of,
    attempting,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from core.telemetry import (
    ARGUS_AGENT,
    ARGUS_BRIEF_DIGEST,
    ARGUS_EFFORT,
    ARGUS_REFUSAL_CATEGORY,
    ERROR_TYPE,
    GEN_AI_CLIENT_INFERENCE_USAGE_CACHE_READ_INPUT_TOKENS,
    GEN_AI_CLIENT_INFERENCE_USAGE_CACHE_WRITE_INPUT_TOKENS,
    GEN_AI_CLIENT_OPERATION_DURATION,
    GEN_AI_CLIENT_TOKEN_USAGE,
    GEN_AI_INPUT_MESSAGES,
    GEN_AI_OPERATION_NAME,
    GEN_AI_OUTPUT_MESSAGES,
    GEN_AI_PROVIDER_NAME,
    GEN_AI_REQUEST_MAX_TOKENS,
    GEN_AI_REQUEST_MODEL,
    GEN_AI_RESPONSE_FINISH_REASONS,
    GEN_AI_TOKEN_MODALITY,
    GEN_AI_TOKEN_TYPE,
    GEN_AI_USAGE_CACHE_CREATION_INPUT_TOKENS,
    GEN_AI_USAGE_CACHE_READ_INPUT_TOKENS,
    GEN_AI_USAGE_INPUT_TOKENS,
    GEN_AI_USAGE_OUTPUT_TOKENS,
)
from opentelemetry import baggage, context
from opentelemetry.trace import SpanKind, StatusCode

from agent_runtime_test.framework.llm import (
    AClientThatAnswers,
    a_client_that_answers,
    a_turn_that_said,
)
from agent_runtime_test.framework.observing import Observed, attributes_of, observing

SOME_MODEL = "claude-opus-5"
SOME_PROVIDER = "anthropic"
SOME_ROOM = 16_000
# The policy a traced client was built under, where the case is not about it.
SOME_POLICY = ModelPolicy(model=SOME_MODEL, max_output_tokens=SOME_ROOM)

DONT_CARE_TRANSCRIPT: Transcript = [Ask(text="dont care what was asked")]

# What each cache count carries: whose call it was, and that its tokens were
# text - the one kind Argus sends.
WHAT_A_CACHE_COUNT_IS_LABELLED = {GEN_AI_REQUEST_MODEL: SOME_MODEL,
                                  GEN_AI_PROVIDER_NAME: SOME_PROVIDER,
                                  GEN_AI_TOKEN_MODALITY: "text"}


@pytest.mark.unit
def test_a_call_is_a_client_span_named_for_the_operation_and_the_model() -> None:
    # The convention's name, `{operation} {model}`, and its kind: a call out of
    # this process to somebody else's service. The room is the one its
    # policy gave it.
    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _a_traced_client(a_client_that_answers(a_turn_that_said("dont care")),
                                     observed).converse(DONT_CARE_TRANSCRIPT, [])
        ) \
        .then(
            all_of(
                _the_span_is(observed, named=f"chat {SOME_MODEL}", kind=SpanKind.CLIENT),
                _the_span_carries(observed, {
                    GEN_AI_OPERATION_NAME: "chat",
                    GEN_AI_PROVIDER_NAME: SOME_PROVIDER,
                    GEN_AI_REQUEST_MODEL: SOME_MODEL,
                    GEN_AI_REQUEST_MAX_TOKENS: SOME_ROOM
                })
            )
        )


@pytest.mark.unit
def test_a_call_says_on_its_span_how_hard_it_was_asked_and_under_which_brief() -> None:
    # On the span and on no measurement: every wording a brief ever has would
    # start a series of its own on the metrics' backend.
    some_policy = ModelPolicy(model=SOME_MODEL, effort=Reasoning.HIGHER,
                              brief="some standing brief")

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _a_traced_client(a_client_that_answers(a_turn_that_said("dont care")),
                                     observed, policy=some_policy)
            .converse(DONT_CARE_TRANSCRIPT, [])
        ) \
        .then(
            all_of(
                _the_span_carries(observed, {
                    ARGUS_EFFORT: some_policy.effort.value,
                    ARGUS_BRIEF_DIGEST: some_policy.brief_digest
                }),
                _no_measurement_is_labelled(observed, ARGUS_EFFORT, ARGUS_BRIEF_DIGEST)
            )
        )


@pytest.mark.unit
def test_a_call_with_no_brief_names_none_on_its_span() -> None:
    a_policy_with_no_brief = ModelPolicy(model=SOME_MODEL)

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _a_traced_client(a_client_that_answers(a_turn_that_said("dont care")),
                                     observed, policy=a_policy_with_no_brief)
            .converse(DONT_CARE_TRANSCRIPT, [])
        ) \
        .then(
            _the_span_does_not_carry(observed, ARGUS_BRIEF_DIGEST)
        )


@pytest.mark.unit
def test_every_input_token_is_counted_as_input_once() -> None:
    # A turn's input count and the convention's are the same figure: every
    # token that went in, with the cache counts as parts of it. So the input
    # is reported as the turn gives it, on the span and on what is measured,
    # and a client adding the cache counts on top would show a cached
    # investigation at up to twice its size - the more so the better the
    # caching worked.
    some_uncached_input = 22
    some_output = 308
    some_cache_read = 9_479
    some_cache_write = 1_204
    some_input = some_uncached_input + some_cache_read + some_cache_write
    a_turn = Turn(
        text="dont care",
        tool_calls=[],
        input_tokens=some_input,
        output_tokens=some_output,
        cache_read_tokens=some_cache_read,
        cache_write_tokens=some_cache_write
    )

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client_that_answers(a_turn), observed)
                     .converse(DONT_CARE_TRANSCRIPT, []))
        ) \
        .then(
            all_of(
                _the_span_carries(observed, {
                    GEN_AI_USAGE_INPUT_TOKENS: some_input,
                    GEN_AI_USAGE_OUTPUT_TOKENS: some_output,
                    GEN_AI_USAGE_CACHE_READ_INPUT_TOKENS: some_cache_read,
                    GEN_AI_USAGE_CACHE_CREATION_INPUT_TOKENS: some_cache_write
                }),
                _one_point_of(observed, GEN_AI_CLIENT_TOKEN_USAGE,
                              summing=some_input, labelled={GEN_AI_TOKEN_TYPE: "input"})
            )
        )


@pytest.mark.unit
def test_what_the_cache_served_and_was_written_is_counted_apart_from_the_input() -> None:
    # Billed at a tenth of an input token and at a quarter more than one, so a
    # dashboard of what the walks cost needs them as numbers of their own -
    # and as counters of their own, beside the input rather than among its
    # points, since they are parts of it: a third and a fourth kind of point
    # on the token metric would have every sum over it count them twice.
    some_uncached_input = 22
    some_cache_read = 9_479
    some_cache_write = 1_204
    a_turn = Turn(
        text="dont care",
        tool_calls=[],
        input_tokens=some_uncached_input + some_cache_read + some_cache_write,
        output_tokens=308,
        cache_read_tokens=some_cache_read,
        cache_write_tokens=some_cache_write
    )

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client_that_answers(a_turn), observed)
                     .converse(DONT_CARE_TRANSCRIPT, []))
        ) \
        .then(
            all_of(
                _one_count_of(observed, GEN_AI_CLIENT_INFERENCE_USAGE_CACHE_READ_INPUT_TOKENS,
                              adding_up_to=some_cache_read,
                              labelled=WHAT_A_CACHE_COUNT_IS_LABELLED),
                _one_count_of(observed, GEN_AI_CLIENT_INFERENCE_USAGE_CACHE_WRITE_INPUT_TOKENS,
                              adding_up_to=some_cache_write,
                              labelled=WHAT_A_CACHE_COUNT_IS_LABELLED),
                _the_token_metric_counts_only("input", "output", observed=observed)
            )
        )


@pytest.mark.unit
def test_a_call_that_used_no_cache_adds_nothing_to_either_count() -> None:
    # Every first turn of a walk, and every turn against a model that does not
    # cache. The convention has every measurement on these counters a strictly
    # positive one, so a call with nothing to add adds nothing - the span is
    # where it says it read none.
    a_turn = Turn(text="dont care", tool_calls=[], input_tokens=100, output_tokens=40)

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client_that_answers(a_turn), observed)
                     .converse(DONT_CARE_TRANSCRIPT, []))
        ) \
        .then(
            all_of(
                _nothing_was_counted_on(observed,
                                        GEN_AI_CLIENT_INFERENCE_USAGE_CACHE_READ_INPUT_TOKENS),
                _nothing_was_counted_on(observed,
                                        GEN_AI_CLIENT_INFERENCE_USAGE_CACHE_WRITE_INPUT_TOKENS)
            )
        )


@pytest.mark.unit
def test_a_turn_that_asked_for_a_tool_finished_to_call_it() -> None:
    a_turn_calling_a_tool = Turn(
        text="",
        tool_calls=[ToolCall(id="toolu_01", name="get_logs", arguments={})],
        input_tokens=1,
        output_tokens=1
    )

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client_that_answers(a_turn_calling_a_tool), observed)
                     .converse(DONT_CARE_TRANSCRIPT, []))
        ) \
        .then(
            _the_span_carries(observed, {GEN_AI_RESPONSE_FINISH_REASONS: ("tool_call",)})
        )


@pytest.mark.unit
def test_a_turn_that_only_spoke_finished_by_stopping() -> None:
    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _a_traced_client(
                a_client_that_answers(a_turn_that_said("the flag was switched at 22:14")),
                observed
            ).converse(DONT_CARE_TRANSCRIPT, [])
        ) \
        .then(
            _the_span_carries(observed, {GEN_AI_RESPONSE_FINISH_REASONS: ("stop",)})
        )


@pytest.mark.unit
def test_the_conversation_is_on_the_span_in_the_conventions_message_shape() -> None:
    # The whole of it, both ways. Telemetry is what a person debugging a walk
    # reads, and a model's answer read without the question is a guess about
    # why it said what it said.
    a_transcript: Transcript = [
        Ask(text="what caused the error rate to climb at 22:15?"),
        Turn(
            text="checking the logs first",
            tool_calls=[ToolCall(id="toolu_01", name="get_logs",
                                 arguments={"window_start": "22:00"})],
            input_tokens=1,
            output_tokens=1
        ),
        ToolResults(results=[ToolResult(call_id="toolu_01", content="22:14 flag switched")])
    ]
    the_answer = a_turn_that_said("the flag switched at 22:14")

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client_that_answers(the_answer), observed)
                     .converse(a_transcript, []))
        ) \
        .then(
            all_of(
                _the_span_says(observed, GEN_AI_INPUT_MESSAGES, [
                    {"role": "user", "parts": [
                        {"type": "text",
                         "content": "what caused the error rate to climb at 22:15?"}
                    ]},
                    {"role": "assistant", "parts": [
                        {"type": "text", "content": "checking the logs first"},
                        {"type": "tool_call", "id": "toolu_01", "name": "get_logs",
                         "arguments": {"window_start": "22:00"}}
                    ]},
                    {"role": "tool", "parts": [
                        {"type": "tool_call_response", "id": "toolu_01",
                         "response": "22:14 flag switched"}
                    ]}
                ]),
                _the_span_says(observed, GEN_AI_OUTPUT_MESSAGES, [
                    {"role": "assistant",
                     "parts": [{"type": "text", "content": "the flag switched at 22:14"}],
                     "finish_reason": "stop"}
                ])
            )
        )


@pytest.mark.unit
def test_a_call_read_from_text_is_on_the_span_as_the_model_wrote_it() -> None:
    # What the span says was sent is what was sent, and a call goes back to the
    # model as it wrote it.
    as_the_model_wrote_it = {"services": '["checkout"]'}
    a_transcript: Transcript = [
        Turn(
            text="",
            tool_calls=[ToolCall(id="toolu_01", name="get_logs",
                                 arguments={"services": ["checkout"]},
                                 as_written=as_the_model_wrote_it)],
            input_tokens=1,
            output_tokens=1
        )
    ]

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client_that_answers(a_turn_that_said("dont care")),
                                      observed)
                     .converse(a_transcript, []))
        ) \
        .then(
            _the_span_says(observed, GEN_AI_INPUT_MESSAGES, [
                {"role": "assistant", "parts": [
                    {"type": "tool_call", "id": "toolu_01", "name": "get_logs",
                     "arguments": as_the_model_wrote_it}
                ]}
            ])
        )


@pytest.mark.unit
def test_a_notice_is_on_the_span_as_the_system_s_whichever_way_the_model_was_sent_it() -> None:
    # Argus's own word to the model between two turns: the operator's, which
    # the convention calls the system. A reader of the trace sees who said it,
    # whether the provider was sent it in the system role or as text after the
    # results - that is the adapter's to choose, by model.
    some_notice = "This is your last turn: call final_answer now."
    a_transcript: Transcript = [
        ToolResults(results=[ToolResult(call_id="toolu_01", content="22:14 flag switched")]),
        Notice(text=some_notice)
    ]

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _a_traced_client(a_client_that_answers(a_turn_that_said("dont care")),
                                     observed).converse(a_transcript, [])
        ) \
        .then(
            _the_span_says(observed, GEN_AI_INPUT_MESSAGES, [
                {"role": "tool", "parts": [
                    {"type": "tool_call_response", "id": "toolu_01",
                     "response": "22:14 flag switched"}
                ]},
                {"role": "system", "parts": [{"type": "text", "content": some_notice}]}
            ])
        )


@pytest.mark.unit
def test_a_call_the_model_did_not_complete_is_an_error_span_carrying_what_it_cost() -> None:
    # A truncated turn generated every token of its cap before it was stopped,
    # and the trace is where somebody looks to find out why a walk cost what
    # it did. The failure still reaches the caller exactly as it was.
    some_truncation = AnswerTruncated(
        "the model ran out of room before finishing its turn",
        billed=Turn(text="", tool_calls=[], input_tokens=3_104, output_tokens=16_000)
    )

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            attempting(
                lambda: (_a_traced_client(_a_client_that_fails(some_truncation), observed)
                         .converse(DONT_CARE_TRANSCRIPT, []))
            )
        ) \
        .then(
            all_of(
                the_same_error_reached_the_caller(some_truncation),
                _the_span_failed(observed),
                _the_span_carries(observed, {
                    ERROR_TYPE: "AnswerTruncated",
                    GEN_AI_RESPONSE_FINISH_REASONS: ("length",),
                    GEN_AI_USAGE_OUTPUT_TOKENS: 16_000
                })
            )
        )


@pytest.mark.unit
def test_a_refusal_is_an_error_span_saying_why_it_was_made() -> None:
    some_category = "cyber"
    some_refusal = ModelRefused("the model did not complete its turn", category=some_category)

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            attempting(
                lambda: (_a_traced_client(_a_client_that_fails(some_refusal), observed)
                         .converse(DONT_CARE_TRANSCRIPT, []))
            )
        ) \
        .then(
            _the_span_carries(observed, {
                ERROR_TYPE: "ModelRefused",
                ARGUS_REFUSAL_CATEGORY: some_category
            })
        )


@pytest.mark.unit
def test_a_call_is_measured_for_how_long_it_took_and_what_it_cost() -> None:
    # The two metrics the convention gives every model call. Measured on an
    # injected clock, so the duration is exact and the test does not take
    # four seconds to say so.
    some_seconds_taken = 4.82
    a_turn = Turn(text="dont care", tool_calls=[], input_tokens=100, output_tokens=40)

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client_that_answers(a_turn), observed,
                                      clock=a_clock_reading(0.0, some_seconds_taken))
                     .converse(DONT_CARE_TRANSCRIPT, []))
        ) \
        .then(
            all_of(
                _one_point_of(observed, GEN_AI_CLIENT_OPERATION_DURATION,
                              summing=some_seconds_taken,
                              labelled={GEN_AI_REQUEST_MODEL: SOME_MODEL,
                                        GEN_AI_PROVIDER_NAME: SOME_PROVIDER}),
                _one_point_of(observed, GEN_AI_CLIENT_TOKEN_USAGE,
                              summing=100, labelled={GEN_AI_TOKEN_TYPE: "input"}),
                _one_point_of(observed, GEN_AI_CLIENT_TOKEN_USAGE,
                              summing=40, labelled={GEN_AI_TOKEN_TYPE: "output"})
            )
        )


@pytest.mark.unit
def test_a_call_made_inside_an_agent_says_which_agent_made_it() -> None:
    # The client is built once and handed around, and was never told whose it
    # is. The agent says so in the baggage of its own span, and the call reads
    # it from there - onto the span and onto what was measured.
    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _inside_the_agent("investigator", lambda: _a_traced_client(
                a_client_that_answers(a_turn_that_said("dont care")), observed
            ).converse(DONT_CARE_TRANSCRIPT, []))
        ) \
        .then(
            all_of(
                _the_span_carries(observed, {ARGUS_AGENT: "investigator"}),
                _one_point_of(observed, GEN_AI_CLIENT_OPERATION_DURATION,
                              labelled={ARGUS_AGENT: "investigator"})
            )
        )


@pytest.mark.unit
def test_the_answer_reaches_the_caller_untouched() -> None:
    a_turn = a_turn_that_said("checking what changed before it")

    Scenario() \
        .given(
            dont_care_observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client_that_answers(a_turn), dont_care_observed)
                     .converse(DONT_CARE_TRANSCRIPT, []))
        ) \
        .then(
            the_answer_was(a_turn)
        )


@pytest.mark.unit
def test_the_time_the_caller_gave_reaches_the_client() -> None:
    # Dropped here, the call below would run as long as the transport lets it,
    # whatever the agent has left.
    some_seconds = 120.0
    a_client = AClientThatAnswers(a_turn_that_said("dont care what it said"))

    Scenario() \
        .given(
            dont_care_observed := observing()
        ) \
        .when(
            lambda: (_a_traced_client(a_client, dont_care_observed)
                     .converse(DONT_CARE_TRANSCRIPT, [], within=some_seconds))
        ) \
        .then(
            _the_client_was_given(a_client, some_seconds)
        )


def _the_client_was_given(client: AClientThatAnswers, seconds: float) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if client.given != seconds:
            raise AssertionError(f"Expected the client given [{seconds}] seconds, it was "
                                 f"given [{client.given}].")

        return True

    return assertion


class _AClientThatFails:
    def __init__(self, failure: Exception) -> None:
        self._failure = failure

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 *,
                 within: float | None = None) -> Turn:
        raise self._failure


def _a_client_that_fails(failure: Exception) -> LLMClient:
    return _AClientThatFails(failure)


def _a_traced_client(client: LLMClient,
                     observed: Observed,
                     clock: Any = None,
                     policy: ModelPolicy = SOME_POLICY) -> TracedLLMClient:
    if clock is None:
        return TracedLLMClient(client, policy, SOME_PROVIDER,
                               tracer=observed.tracer, meter=observed.meter)

    return TracedLLMClient(client, policy, SOME_PROVIDER,
                           tracer=observed.tracer, meter=observed.meter, clock=clock)


def _inside_the_agent(agent: str, call: Any) -> Any:
    """Runs `call` with the agent named in the baggage, as an agent's span leaves it."""
    token = context.attach(baggage.set_baggage(ARGUS_AGENT, agent))

    try:
        return call()
    finally:
        context.detach(token)


def _the_span_is(observed: Observed, named: str, kind: SpanKind) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        span = observed.only_span()

        if (span.name, span.kind) != (named, kind):
            raise AssertionError(
                f"Expected a [{kind.name}] span named [{named}], "
                f"got a [{span.kind.name}] span named [{span.name}]."
            )

        return True

    return assertion


def _the_span_carries(observed: Observed, expected: dict[str, Any]) -> Assertion[Any]:
    """That the span holds each of these attributes, and says which it does not."""
    def assertion(_result: Any) -> bool:
        carried = dict(observed.only_span().attributes or {})
        wrong = {
            key: (wanted, carried.get(key))
            for key, wanted in expected.items()
            if carried.get(key) != wanted
        }

        if wrong:
            raise AssertionError(
                f"Expected the span to carry these, and {wrong} differed "
                f"(expected, got) among {carried}."
            )

        return True

    return assertion


def _the_span_does_not_carry(observed: Observed, attribute: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        carried = dict(observed.only_span().attributes or {})

        if attribute in carried:
            raise AssertionError(
                f"Expected no [{attribute}] on the span, got [{carried[attribute]}].")

        return True

    return assertion


def _no_measurement_is_labelled(observed: Observed, *attributes: str) -> Assertion[Any]:
    """That the call was measured, and no point of it carries any of these."""
    def assertion(_result: Any) -> bool:
        labels = [attributes_of(point)
                  for metric in (GEN_AI_CLIENT_OPERATION_DURATION, GEN_AI_CLIENT_TOKEN_USAGE)
                  for point in observed.points_of(metric)]

        if not labels or any(attribute in labelled
                             for attribute in attributes for labelled in labels):
            raise AssertionError(
                f"Expected the call measured with none of {attributes}, got {labels}.")

        return True

    return assertion


def _the_span_says(observed: Observed, attribute: str, expected: Any) -> Assertion[Any]:
    """That a JSON attribute, parsed, is exactly this."""
    def assertion(_result: Any) -> bool:
        said = (observed.only_span().attributes or {}).get(attribute)
        parsed = json.loads(str(said)) if said is not None else None

        if parsed != expected:
            raise AssertionError(
                f"Expected [{attribute}] to say {expected}, and it said {parsed}."
            )

        return True

    return assertion


def _the_span_failed(observed: Observed) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        status = observed.only_span().status.status_code

        if status is not StatusCode.ERROR:
            raise AssertionError(f"Expected the span's status to be ERROR, got [{status.name}].")

        return True

    return assertion


def _one_count_of(observed: Observed,
                  metric: str,
                  adding_up_to: int,
                  labelled: dict[str, Any]) -> Assertion[Any]:
    """That exactly one point of the counter carries these labels, and that it
    adds up to this."""
    def assertion(_result: Any) -> bool:
        points = observed.counter_points_of(metric)
        matching = [
            point for point in points
            if labelled.items() <= attributes_of(point).items()
        ]

        if len(matching) != 1:
            raise AssertionError(
                f"Expected one point of [{metric}] labelled {labelled}, and there were "
                f"{len(matching)} among {[attributes_of(point) for point in points]}."
            )

        if matching[0].value != adding_up_to:
            raise AssertionError(
                f"Expected [{metric}] to add up to [{adding_up_to}], and it added up to "
                f"[{matching[0].value}]."
            )

        return True

    return assertion


def _nothing_was_counted_on(observed: Observed, metric: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        counted = [(attributes_of(point), point.value)
                   for point in observed.counter_points_of(metric)]

        if counted:
            raise AssertionError(f"Expected nothing counted on [{metric}], got {counted}.")

        return True

    return assertion


def _the_token_metric_counts_only(*kinds: str, observed: Observed) -> Assertion[Any]:
    """That every point of the token metric is one of these kinds of token."""
    def assertion(_result: Any) -> bool:
        counted = sorted(str(attributes_of(point).get(GEN_AI_TOKEN_TYPE))
                         for point in observed.points_of(GEN_AI_CLIENT_TOKEN_USAGE))

        if counted != sorted(kinds):
            raise AssertionError(
                f"Expected the token metric to count {sorted(kinds)}, and it counted "
                f"{counted}."
            )

        return True

    return assertion


def _one_point_of(observed: Observed,
                  metric: str,
                  labelled: dict[str, Any],
                  summing: float | None = None) -> Assertion[Any]:
    """That exactly one point of the metric carries these labels - and, given
    `summing`, that it recorded one value adding up to that."""
    def assertion(_result: Any) -> bool:
        points = observed.points_of(metric)
        matching = [
            point for point in points
            if labelled.items() <= attributes_of(point).items()
        ]

        if len(matching) != 1:
            raise AssertionError(
                f"Expected one point of [{metric}] labelled {labelled}, and there were "
                f"{len(matching)} among {[attributes_of(point) for point in points]}."
            )

        if summing is not None and (matching[0].count, matching[0].sum) != (1, summing):
            raise AssertionError(
                f"Expected [{metric}] to have recorded one value of [{summing}], and it "
                f"recorded {matching[0].count} adding up to [{matching[0].sum}]."
            )

        return True

    return assertion
