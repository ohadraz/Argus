"""That every stored answer asking for a tool still reads as the calls it holds.

Every offline suite replays these answers, so one the SDK or the adapter could
no longer read would leave a replayed investigation acting on nothing. Read here
through the adapter's own front door: what a loop is handed is what is claimed.

Served to the SDK from memory rather than by the stand-in, and all of them by
one client in one test: a connection and a reset apiece would cost a push over a
minute, and would claim nothing more.

No tool is offered, so the adapter makes none of its repairs to a call's
arguments and each call is compared with the recording as it was stored. The
repairs are `test_translating`'s.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, Final

import anthropic
import httpx2
import pytest
from agent_runtime import Ask, ToolCall
from anthropic_double import recordings
from argus_testkit import Assertion, Scenario, as_handed
from core.models import ModelPolicy
from llm_anthropic import (
    CONTENT_KEY,
    ID_KEY,
    INPUT_KEY,
    MODEL,
    NAME_KEY,
    STOP_REASON_KEY,
    TOOL_USE_STOP_REASON,
    TOOL_USE_TYPE,
    TYPE_FIELD,
    AnthropicProvider,
    AnthropicSettings,
)

SOME_POLICY: Final = ModelPolicy(model=MODEL)
SOME_QUESTION: Final = [Ask(text="some question")]
DONT_CARE_KEY: Final = "dont-care"
OK: Final = 200

# One stored answer's calls as they were read, or what reading it raised.
type Read = list[ToolCall] | Exception


@pytest.mark.integration
def test_every_stored_answer_asking_for_a_tool_reads_as_the_calls_it_holds() -> None:
    stored = _the_recordings_asking_for_a_tool()

    Scenario() \
        .given(provider := _a_provider_answering_with(stored)) \
        .when(lambda: {name: _the_calls_read_by(provider) for name in stored}) \
        .then(_each_read_as_stored(stored))


def _the_recordings_asking_for_a_tool() -> dict[str, dict[str, Any]]:
    """Every such answer by its name - told by its own stop reason, never by the
    name, so none is left out for being called something else."""
    answers = {name: recordings.load(name) for name in recordings.available()}

    return {name: answer for name, answer in answers.items()
            if answer.get(STOP_REASON_KEY) == TOOL_USE_STOP_REASON}


def _a_provider_answering_with(stored: Mapping[str, dict[str, Any]]) -> AnthropicProvider:
    """The adapter over an SDK answered with each of `stored`, in order."""
    left: Iterator[dict[str, Any]] = iter(stored.values())

    def serve(dont_care_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(OK, json=next(left))

    return AnthropicProvider(
        as_handed(AnthropicSettings)(anthropic_api_key=DONT_CARE_KEY),
        sdk=anthropic.Anthropic(
            api_key=DONT_CARE_KEY, http_client=httpx2.Client(transport=httpx2.MockTransport(serve))
        )
    )


def _the_calls_read_by(provider: AnthropicProvider) -> Read:
    """What the next answer reads as. An error is kept as that answer's reading,
    so one that cannot be read does not hide the ones after it."""
    try:
        return provider.client(SOME_POLICY).converse(SOME_QUESTION, []).tool_calls
    except Exception as error:
        return error


def _each_read_as_stored(
    stored: Mapping[str, dict[str, Any]]
) -> Assertion[dict[str, Read]]:
    """Refuses an empty store too, and an answer holding no call though it
    stopped for one: either would agree with any reading that found nothing."""
    def assertion(read: dict[str, Read]) -> bool:
        if not stored:
            raise AssertionError("Expected stored answers asking for a tool, found none.")

        misread = [name for name, answer in stored.items()
                   if not _the_calls_in(answer) or read[name] != _the_calls_in(answer)]
        if misread:
            first = misread[0]
            raise AssertionError(
                f"Expected every stored answer to read as the calls it holds; {len(misread)} of "
                f"{len(stored)} did not: {misread}. The first holds "
                f"{_the_calls_in(stored[first])}, and read as [{read[first]!r}]."
            )

        return True

    return assertion


def _the_calls_in(answer: dict[str, Any]) -> list[ToolCall]:
    return [ToolCall(id=block[ID_KEY], name=block[NAME_KEY], arguments=block[INPUT_KEY])
            for block in answer[CONTENT_KEY] if block[TYPE_FIELD] == TOOL_USE_TYPE]
