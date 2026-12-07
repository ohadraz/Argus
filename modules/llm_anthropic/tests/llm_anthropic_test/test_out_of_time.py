"""A call given a time to answer in, and the model asked no longer than that.

The time is what the agent has left of its own bound. The SDK cannot keep to it:
its timeout bounds each attempt afresh, and it retries twice more on top. So a
call given a time asks with the SDK's retries off, each attempt given what is
left, and makes the retries itself - the SDK's own, decided as the SDK decides
them (`test_retrying.py`) - waiting for each attempt no longer than the time
left (`test_bounding.py`).

What comes of running out is `OutOfTime`, the agent's own bound, and not the
model being unavailable, which would put the whole run back to be tried again:

- given no time at all, nothing is asked;
- a retry whose wait would end past the deadline is not waited for;
- a failure that arrives once the deadline has passed - a connection lost, a
  timeout, a server error - is the time having run out. An answer that rejects
  the request stays a rejection: asking again would get the same one;
- an attempt still running when the time ends is abandoned, and a stream it
  opened is closed.

Before the deadline every failure is said as it always was. A call not bounded
in time is asked as it always was too, the SDK's retries and timeout
and all: the postmortem, the judge, the synopsis and the Intent Reader ask
that way.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from unittest.mock import MagicMock, Mock, call

import anthropic
import httpx2
import pytest
from anthropic.lib.streaming import MessageStream, MessageStreamManager
from anthropic.resources import Messages
from anthropic.types import Message, TextBlock
from argus_testkit import Assertion, Scenario, all_of
from core.llm import ModelUnavailable, OutOfTime, RequestRejected
from core.models import Ask, ToolDefinition, Turn
from llm_anthropic import (
    END_TURN_STOP_REASON,
    LARGEST_UNSTREAMED_ANSWER,
    MESSAGES_PATH,
    RETRY_AFTER_HEADER,
    TEXT_TYPE,
    TRANSPORT_RETRIES,
    AnthropicLLMClient,
)

from llm_anthropic_test.framework.anthropic_world import a_message_as_anthropic_writes
from llm_anthropic_test.framework.llm import (
    a_policy_naming_the_adapters_model,
    settings_that_reach_no_api,
)

SOME_REQUEST = httpx2.Request("POST", f"https://api.invalid{MESSAGES_PATH}")
SOME_SAYING = "some answer"
SOME_SECONDS = 60.0
# The SDK's own bound on making a connection (`anthropic/_constants.py`,
# DEFAULT_TIMEOUT), which an attempt with less time left than it gets the rest.
CONNECT_SECONDS = 5.0
# The SDK's first wait between retries (`anthropic/_constants.py`,
# INITIAL_RETRY_DELAY), doubling after.
FIRST_WAIT = 0.5
NO_JITTER = 0.0
# A stream longer than any attempt here reads, and the events read before the
# time runs out on one.
EVENTS_IN_THE_STREAM = 5
EVENTS_READ_BEFORE_TOLD = 1


class _Clock:
    """A monotonic clock that moves only when it is slept on or told to - the
    adapter's `now` and `sleep`, and how long each attempt takes."""

    def __init__(self) -> None:
        self.reading = 0.0
        self.slept: list[float] = []

    def now(self) -> float:
        return self.reading

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.reading += seconds

    def taking(self, seconds: float, then: object) -> Callable[..., object]:
        """An attempt that takes `seconds` and then answers, or raises, `then`."""
        def attempt(*_args: object, **_kwargs: object) -> object:
            self.reading += seconds
            if isinstance(then, BaseException):
                raise then
            return then

        return attempt


@pytest.mark.unit
@pytest.mark.parametrize(("within", "timeout"), [
    (SOME_SECONDS, httpx2.Timeout(SOME_SECONDS, connect=CONNECT_SECONDS)),
    (CONNECT_SECONDS / 2, httpx2.Timeout(CONNECT_SECONDS / 2, connect=CONNECT_SECONDS / 2))
], ids=["more-than-a-connect", "less-than-a-connect"])
def test_a_call_given_a_time_asks_with_no_retries_and_the_time_left(
        within: float, timeout: httpx2.Timeout) -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _an_answer())]),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(client, within=within)
        ) \
        .then(
            all_of(_the_turn_said(SOME_SAYING),
                   _asked_with(an_api, [timeout]))
        )


@pytest.mark.unit
def test_a_call_not_bounded_in_time_is_asked_as_it_always_was() -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _an_answer())]),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(client, within=None)
        ) \
        .then(
            all_of(_the_turn_said(SOME_SAYING),
                   _asked_with(an_api, []),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
@pytest.mark.parametrize("within", [0.0, -1.0], ids=["none-left", "overdrawn"])
def test_a_call_with_no_time_left_asks_nothing(within: float) -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, []),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _raised_by(client, within=within)
        ) \
        .then(
            all_of(_out_of_time(),
                   _attempts_made(an_api, 0))
        )


@pytest.mark.unit
def test_a_retry_inside_the_time_is_made_after_the_wait_asked_with_what_is_left() -> None:
    a_wait = 2.0
    an_attempt_took = 3.0

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [
                (an_attempt_took, _unavailable(retry_after=a_wait)),
                (0.0, _an_answer())
            ]),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_the_turn_said(SOME_SAYING),
                   _slept(clock, [a_wait]),
                   _asked_with(an_api, [
                       httpx2.Timeout(SOME_SECONDS, connect=CONNECT_SECONDS),
                       httpx2.Timeout(SOME_SECONDS - an_attempt_took - a_wait,
                                      connect=CONNECT_SECONDS)
                   ]))
        )


@pytest.mark.unit
def test_a_retry_whose_wait_would_end_past_the_deadline_is_not_waited_for() -> None:
    some_seconds_left = 1.0
    a_longer_wait = 2.0

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [
                (0.0, _unavailable(retry_after=a_longer_wait))
            ]),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _raised_by(client, within=some_seconds_left)
        ) \
        .then(
            all_of(_out_of_time(),
                   _slept(clock, []),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
def test_retries_that_run_out_inside_the_time_are_said_as_they_always_were() -> None:
    attempts = TRANSPORT_RETRIES + 1

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _unavailable())] * attempts),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _raised_by(client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_raised_as(ModelUnavailable),
                   _attempts_made(an_api, attempts),
                   # The SDK's schedule, each retry counted: half a second, then
                   # one.
                   _slept(clock, [FIRST_WAIT, FIRST_WAIT * 2]))
        )


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    anthropic.APIConnectionError(request=SOME_REQUEST),
    anthropic.APITimeoutError(request=SOME_REQUEST),
    anthropic.InternalServerError("dont care", response=httpx2.Response(503, request=SOME_REQUEST),
                                  body=None)
], ids=["no-connection", "timed-out", "a-server-error"])
def test_a_failure_arriving_past_the_deadline_is_the_time_having_run_out(
        failure: Exception) -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(SOME_SECONDS + 1, failure)]),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _raised_by(client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_out_of_time(),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
def test_a_rejection_arriving_past_the_deadline_is_still_a_rejection() -> None:
    a_bad_request = anthropic.BadRequestError(
        "dont care", response=httpx2.Response(400, request=SOME_REQUEST), body=None)

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(SOME_SECONDS + 1, a_bad_request)]),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _raised_by(client, within=SOME_SECONDS)
        ) \
        .then(
            _raised_as(RequestRejected)
        )


@pytest.mark.unit
def test_an_answer_arriving_a_moment_past_the_deadline_is_kept() -> None:
    # It was billed, and the agent's next turn ends on its bound.
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(SOME_SECONDS + 1, _an_answer())]),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(client, within=SOME_SECONDS)
        ) \
        .then(
            _the_turn_said(SOME_SAYING)
        )


@pytest.mark.unit
def test_a_failure_that_is_no_failure_to_answer_reaches_the_caller_as_raised() -> None:
    # Nothing to translate, so neither retried nor out of time: it arrives as it
    # was raised, and the cause under it is still there for whoever reads the log.
    some_cause = ValueError("some cause")
    some_failure = RuntimeError("some failure")
    some_failure.__cause__ = some_cause

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(SOME_SECONDS + 1, some_failure)]),
            client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _raised_by(client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_raised_as_it_came(some_failure, some_cause),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
def test_an_attempt_the_time_ran_out_on_is_out_of_time() -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _an_answer())]),
            client := _a_client(an_api, clock, bounded=_waited_for_too_long)
        ) \
        .when(
            lambda: _raised_by(client, within=SOME_SECONDS)
        ) \
        .then(
            _out_of_time()
        )


@pytest.mark.unit
def test_a_stream_the_time_ran_out_on_is_closed_without_its_answer_read() -> None:
    Scenario() \
        .given(
            an_api := _an_api_streaming(),
            client := _a_client(an_api, _Clock(), bounded=_waited_for_too_long)
        ) \
        .when(
            lambda: _raised_by(client, within=SOME_SECONDS, streamed=True)
        ) \
        .then(
            all_of(_out_of_time(),
                   _the_stream_was_closed_unread(an_api))
        )


@pytest.mark.unit
def test_a_stream_the_time_runs_out_on_while_it_is_read_is_left_at_the_next_event() -> None:
    # Told between two events, not only as it opens: a stream that keeps
    # sending would otherwise be read to its end by an attempt nobody waits for.
    told: list[threading.Event] = []

    Scenario() \
        .given(
            an_api := _an_api_streaming(told_after_the_first_event=told),
            client := _a_client(an_api, _Clock(), bounded=_told_while_read(told))
        ) \
        .when(
            lambda: _raised_by(client, within=SOME_SECONDS, streamed=True)
        ) \
        .then(
            all_of(_out_of_time(),
                   _the_stream_was_closed_unread(an_api),
                   _events_read(an_api, EVENTS_READ_BEFORE_TOLD + 1))
        )


# What the adapter waits for an attempt through: handed the attempt, which is
# handed its flag, and the seconds left.
type _Bounded = Callable[[Callable[[threading.Event], Message], float], Message]


def _a_client(api: Mock,
              clock: _Clock,
              bounded: _Bounded | None = None) -> AnthropicLLMClient:
    """The adapter on `api`, keeping time by `clock`, with every attempt run in
    the asking thread and given all the time it takes - unless `bounded` says
    otherwise."""
    return AnthropicLLMClient(settings_that_reach_no_api(),
                              a_policy_naming_the_adapters_model(),
                              client=api,
                              now=clock.now,
                              sleep=clock.sleep,
                              jitter=lambda: NO_JITTER,
                              bounded=bounded if bounded is not None else _never_waited_out)


def _never_waited_out(attempt: Callable[[threading.Event], Message], _seconds: float) -> Message:
    return attempt(threading.Event())


def _waited_for_too_long(attempt: Callable[[threading.Event], Message],
                         _seconds: float) -> Message:
    """The wait ending before the attempt does: the attempt finds it was told
    so as soon as it looks, and the agent is out of time."""
    overrun = threading.Event()
    overrun.set()
    attempt(overrun)

    raise OutOfTime("dont care")


def _told_while_read(told: list[threading.Event]) -> _Bounded:
    """The wait ending while the attempt reads its stream: the flag is handed
    over unset, and kept in `told` for the stream to set between two events."""
    def bounded(attempt: Callable[[threading.Event], Message], _seconds: float) -> Message:
        overrun = threading.Event()
        told.append(overrun)
        attempt(overrun)

        raise OutOfTime("dont care")

    return bounded


def _an_answer() -> object:
    dont_care_tokens = 1

    return a_message_as_anthropic_writes([TextBlock(type=TEXT_TYPE, text=SOME_SAYING)],
                                         stop_reason=END_TURN_STOP_REASON,
                                         input_tokens=dont_care_tokens,
                                         output_tokens=dont_care_tokens)


def _unavailable(retry_after: float | None = None) -> anthropic.InternalServerError:
    headers = {RETRY_AFTER_HEADER: str(retry_after)} if retry_after is not None else {}

    return anthropic.InternalServerError(
        "dont care", response=httpx2.Response(503, headers=headers, request=SOME_REQUEST),
        body=None)


def _an_api_answering_each(clock: _Clock, attempts: list[tuple[float, object]]) -> Mock:
    """An SDK client whose unstreamed attempts each take their time on `clock`
    and then answer or fail, in order - and which hands itself back from
    `with_options`, so every attempt is counted in one place. Specced against
    the SDK's own client and resource, so a rename of either fails here."""
    api = Mock(spec=anthropic.Anthropic)
    api.messages = Mock(spec=Messages)
    api.with_options.return_value = api
    taken = [clock.taking(seconds, then) for seconds, then in attempts]
    api.messages.create.side_effect = lambda *args, **kwargs: taken.pop(0)(*args, **kwargs)

    return api


def _an_api_streaming(told_after_the_first_event: list[threading.Event] | None = None) -> Mock:
    """An SDK client whose stream opens and has events to give, counting each
    one read - and, given where the attempt's flag is kept, setting it once the
    first has been read. The client, the stream's manager and the stream each
    specced against the SDK's own."""
    api = Mock(spec=anthropic.Anthropic)
    api.messages = Mock(spec=Messages)
    api.with_options.return_value = api
    streaming = MagicMock(spec=MessageStream)
    streaming.events_read = 0

    def events() -> Iterator[Mock]:
        for read in range(EVENTS_IN_THE_STREAM):
            if told_after_the_first_event and read == EVENTS_READ_BEFORE_TOLD:
                told_after_the_first_event[0].set()
            streaming.events_read += 1
            yield Mock()

    streaming.__iter__.side_effect = events
    opened = MagicMock(spec=MessageStreamManager)
    opened.__enter__.return_value = streaming
    api.messages.stream.return_value = opened

    return api


def _asked(client: AnthropicLLMClient, within: float | None) -> Turn:
    dont_care_transcript = [Ask(text="dont care what was asked")]
    dont_care_tool = ToolDefinition(name="dont_care", description="dont care",
                                    properties={}, required=[])

    return client.converse(dont_care_transcript, [dont_care_tool], within=within)


def _raised_by(client: AnthropicLLMClient,
               within: float | None,
               *, streamed: bool = False) -> Exception | None:
    dont_care_transcript = [Ask(text="dont care what was asked")]
    dont_care_tool = ToolDefinition(name="dont_care", description="dont care",
                                    properties={}, required=[])

    try:
        client.converse(dont_care_transcript, [dont_care_tool],
                        max_tokens=LARGEST_UNSTREAMED_ANSWER + 1 if streamed else None,
                        within=within)
    except Exception as error:
        return error

    return None


def _the_turn_said(text: str) -> Assertion[Turn]:
    def assertion(turn: Turn) -> bool:
        if turn.text != text:
            raise AssertionError(f"Expected the turn to say [{text}], it said [{turn.text}].")

        return True

    return assertion


def _out_of_time() -> Assertion[Exception | None]:
    return _raised_as(OutOfTime)


def _raised_as(kind: type[Exception]) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, kind):
            raise AssertionError(f"Expected the call to raise [{kind.__name__}], got "
                                 f"[{raised!r}].")

        return True

    return assertion


def _raised_as_it_came(failure: Exception, cause: Exception) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if raised is not failure or raised.__cause__ is not cause:
            raise AssertionError(
                f"Expected [{failure!r}] raised with its cause [{cause!r}], got [{raised!r}] "
                f"from [{getattr(raised, '__cause__', None)!r}].")

        return True

    return assertion


def _asked_with(api: Mock, timeouts: list[httpx2.Timeout]) -> Assertion[object]:
    """Each attempt asked through `with_options`, its retries off and given the
    timeout listed, in order - and none through it where none is listed."""
    def assertion(_: object) -> bool:
        expected = [call(max_retries=0, timeout=timeout) for timeout in timeouts]
        if api.with_options.call_args_list != expected:
            raise AssertionError(f"Expected the attempts asked with {expected}, got "
                                 f"{api.with_options.call_args_list}.")

        return True

    return assertion


def _attempts_made(api: Mock, count: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if api.messages.create.call_count != count:
            raise AssertionError(f"Expected [{count}] attempts made, got "
                                 f"[{api.messages.create.call_count}].")

        return True

    return assertion


def _slept(clock: _Clock, waits: list[float]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if clock.slept != waits:
            raise AssertionError(f"Expected waits of {waits} seconds, got {clock.slept}.")

        return True

    return assertion


def _events_read(api: Mock, count: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        read = api.messages.stream.return_value.__enter__.return_value.events_read
        if read != count:
            raise AssertionError(f"Expected [{count}] events read before the stream was left, "
                                 f"got [{read}].")

        return True

    return assertion


def _the_stream_was_closed_unread(api: Mock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        opened = api.messages.stream.return_value
        stream = opened.__enter__.return_value
        if not opened.__exit__.called or stream.get_final_message.called:
            raise AssertionError(
                f"Expected the stream left, closing it, with its answer never read; left: "
                f"[{opened.__exit__.called}], answer read: "
                f"[{stream.get_final_message.called}].")

        return True

    return assertion
