"""The receipt Argus keeps for every model call it makes (spec §4 principle 6).

An `LLMClient` that wraps another and writes down what passed through it. A
decorator rather than a change to the adapter, for two reasons: the adapter's
job is talking to Anthropic, and a second job in it would be a second reason to
change it; and wrapping the *Protocol* records whatever client Argus is
configured with rather than only the one that exists today.

What it records is Argus's own shapes - a transcript, a turn - not the wire's.
That is the level a replay is wanted at: an eval re-reads what the model was
asked and what it answered, and the JSON the SDK happened to send is neither
more truthful nor more useful for that.

`test_replay.py` holds the seam this uses. Here is only what the wrapper adds:
the payloads, an answer handed back untouched, a call passed on exactly as it
was made, and a call that produced no answer recorded all the same.
"""

from __future__ import annotations

from typing import Any, Final

import pytest
from agent_runtime import (
    Ask,
    ModelPolicy,
    Reasoning,
    ToolDefinition,
    ToolResult,
    ToolResults,
    Transcript,
    Turn,
)
from agent_runtime.client import AnswerTruncated, LLMClient, ModelRefused
from agent_runtime.recorded_client import (
    BRIEF_DIGEST_KEY,
    CATEGORY_KEY,
    EFFORT_KEY,
    RecordedLLMClient,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    calling,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from core.replay import ADDED_KEY, CONTINUES_KEY, TRANSCRIPT_KEY, Replay, ReplayEntry

from agent_runtime_test.framework.llm import a_turn_that_said
from agent_runtime_test.framework.replay import (
    KeptEntries,
    a_recorder_that_keeps_what_it_is_given,
    the_entry_was_recorded_for,
)

SOME_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"
SOME_MODEL = "claude-opus-5"
# The policy a recorded client was built under, where the case is not about it.
SOME_POLICY = ModelPolicy(model=SOME_MODEL)

DONT_CARE_TRANSCRIPT: Transcript = [Ask(text="dont care what was asked")]
SOME_CALL_ID = "toolu_01"
SOME_OTHER_CALL_ID = "toolu_02"

# What the remembering double below holds before anybody asks it anything.
# `None` is the answer this file asserts - the caller named no room - so it
# cannot also be the state of a double nothing ever called, or a wrapper that
# never passed the call on at all would report exactly the right thing.
NOTHING_HAS_BEEN_ASKED: Final = -1


@pytest.mark.unit
def test_a_conversation_is_recorded_with_what_was_asked_and_what_came_back() -> None:
    # Both halves, because either alone is unreplayable: an answer with no
    # question cannot be re-examined, and a question with no answer is a call
    # somebody has to pay for again to learn anything from.
    a_turn = a_turn_that_said("the error rate climbs at 22:15")

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: (_a_recorded_client(_a_client_that_answers(a_turn), recorded)
                     .converse(DONT_CARE_TRANSCRIPT, [_a_tool()]))
        ) \
        .then(
            all_of(
                the_entry_was_recorded_for(recorded, SOME_INCIDENT_ID),
                _the_entry_asked(recorded, DONT_CARE_TRANSCRIPT),
                _the_entry_answered(recorded, a_turn)
            )
        )


@pytest.mark.unit
def test_the_answer_reaches_the_caller_untouched() -> None:
    # A decorator that changed the answer would be a participant in the work
    # rather than a record of it, and the loop above would be reasoning about
    # something the model did not say.
    a_turn = a_turn_that_said("checking what changed before it")

    Scenario() \
        .given(
            dont_care_recorder := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: (_a_recorded_client(_a_client_that_answers(a_turn), dont_care_recorder)
                     .converse(DONT_CARE_TRANSCRIPT, [_a_tool()]))
        ) \
        .then(
            the_answer_was(a_turn)
        )


@pytest.mark.unit
def test_what_the_caller_did_not_name_is_not_named_for_them() -> None:
    # The same claim as the test above, taken in the other direction: nothing
    # about the call changes on the way down either. A default of the
    # wrapper's own is not a convenience but a decision, and it is the one
    # decision nobody above can overrule - the seam a loop holds calls with two
    # arguments, so whatever this signature defaults to is what every call
    # supplies, and every production conversation is recorded.
    #
    # The adapter below reads a supplied figure as the caller's word and asks
    # its policy only when it is handed nothing. So a figure invented here is a
    # per-agent policy that can never take effect: an agent whose answers are
    # whole files asks for the room it was configured with and is given
    # sixteen thousand - under the threshold above which an answer streams, so
    # the streaming path is unreachable and the largest files cannot be
    # emitted at all.
    a_client = _a_client_that_remembers_its_room()

    Scenario() \
        .given(
            dont_care_recorder := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: (_a_recorded_client(a_client, dont_care_recorder)
                     .converse(DONT_CARE_TRANSCRIPT, [_a_tool()]))
        ) \
        .then(
            _no_room_was_asked_for(a_client)
        )


@pytest.mark.unit
def test_the_time_the_caller_gave_reaches_the_client() -> None:
    # Dropped here, the call below would run as long as the transport lets it,
    # whatever the agent has left.
    some_seconds = 120.0
    a_client = _a_client_that_remembers_its_room()

    Scenario() \
        .given(
            dont_care_recorder := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: (_a_recorded_client(a_client, dont_care_recorder)
                     .converse(DONT_CARE_TRANSCRIPT, [_a_tool()], within=some_seconds))
        ) \
        .then(
            _the_client_was_given(a_client, some_seconds)
        )


@pytest.mark.unit
def test_a_call_the_model_did_not_complete_is_recorded_too() -> None:
    # The calls most worth having a receipt for. A refusal is charged for and a
    # truncation spends the wall clock for nothing, and both are what an eval
    # asking "why did this run cost what it cost" is looking for. Recording
    # only the answers that arrived would leave those runs unexplained.
    #
    # The failure must also still reach the caller as it was: the loop above
    # distinguishes a refusal from a truncation and does different things about
    # them, so a decorator that swallowed or reshaped one would silently change
    # what the investigation does next.
    some_refusal = ModelRefused("the model did not complete its turn")

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: _what_was_raised_by(
                _a_recorded_client(_a_client_that_fails(some_refusal), recorded)
            )
        ) \
        .then(
            all_of(
                the_entry_was_recorded_for(recorded, SOME_INCIDENT_ID),
                _the_failure_recorded_was(recorded, some_refusal),
                the_same_error_reached_the_caller(some_refusal)
            )
        )


@pytest.mark.unit
def test_a_refusal_is_recorded_with_why_it_was_made() -> None:
    # A receipt saying only that the model refused leaves whoever reads it to
    # guess whether the evidence or the question was the trouble.
    some_category = "cyber"
    some_refusal = ModelRefused("the model did not complete its turn", category=some_category)

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: _what_was_raised_by(
                _a_recorded_client(_a_client_that_fails(some_refusal), recorded)
            )
        ) \
        .then(
            _the_refusal_recorded_was_for(recorded, some_category)
        )


@pytest.mark.unit
def test_a_call_that_produced_no_turn_still_records_what_it_cost() -> None:
    # Producing nothing is not the same as costing nothing. A turn stopped at
    # its cap generated every token of that cap before it was stopped, and
    # the budget charges for it - so an entry recording the failure without
    # its counts leaves the incident's reported total lower than the one the
    # loop enforced, which is the disagreement one arithmetic on both sides
    # exists to remove.
    #
    # These are also the least replaceable counts in the log. A completed
    # turn's cost can be inferred from the turn; a failure's exists nowhere
    # else once the adapter has raised.
    some_uncached_input = 3_104
    some_cache_read = 78_211
    some_cache_write = 4_096
    some_truncation = AnswerTruncated(
        "the model ran out of room before finishing its turn",
        billed=Turn(
            text="",
            tool_calls=[],
            input_tokens=some_uncached_input + some_cache_read + some_cache_write,
            output_tokens=16_000,
            cache_read_tokens=some_cache_read,
            cache_write_tokens=some_cache_write
        )
    )

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: _what_was_raised_by(
                _a_recorded_client(_a_client_that_fails(some_truncation), recorded)
            )
        ) \
        .then(
            all_of(
                _the_failure_recorded_was(recorded, some_truncation),
                _the_failure_recorded_cost(recorded, some_truncation.billed)
            )
        )


@pytest.mark.unit
def test_every_call_is_recorded_with_its_effort_and_the_brief_it_was_asked_under() -> None:
    # The same conversation under another brief is another question, and one
    # asked at another effort may well be answered differently. Every call and
    # not the opening alone: a later one is recorded as what it added, and what
    # it was asked under is not to be looked for in another row.
    some_policy = ModelPolicy(model=SOME_MODEL, effort=Reasoning.HIGHER,
                              brief="some standing brief")
    a_turn = a_turn_that_said("checking the logs first")

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given(),
            client := _a_recorded_client(_a_client_that_answers(a_turn), recorded,
                                         policy=some_policy),
            calling(lambda: client.converse(DONT_CARE_TRANSCRIPT, [_a_tool()]))
        ) \
        .when(
            lambda: client.converse([*DONT_CARE_TRANSCRIPT, a_turn], [_a_tool()])
        ) \
        .then(
            _each_entry_was_asked(recorded, calls=2, effort=some_policy.effort,
                                  brief_digest=some_policy.brief_digest)
        )


@pytest.mark.unit
def test_a_call_with_no_brief_is_recorded_as_having_none() -> None:
    # Said rather than left out: a receipt without the key was written before
    # it was kept, and that is not the same as an agent told nothing.
    a_policy_with_no_brief = ModelPolicy(model=SOME_MODEL)

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: (_a_recorded_client(_a_client_that_answers(a_turn_that_said("dont care")),
                                        recorded, policy=a_policy_with_no_brief)
                     .converse(DONT_CARE_TRANSCRIPT, [_a_tool()]))
        ) \
        .then(
            _each_entry_was_asked(recorded, calls=1, effort=a_policy_with_no_brief.effort,
                                  brief_digest=None)
        )


@pytest.mark.unit
def test_a_call_continuing_the_last_records_only_what_it_added() -> None:
    # Every call resends the whole conversation, so recording each whole stores
    # its opening once per turn - quadratic, and worst for whole files. A call
    # that continues the last one names it and keeps only what came after.
    #
    # Three calls, so the last one before it is not also the first: a client
    # that kept continuing its first entry would store every exchange after the
    # opening once per turn again.
    a_turn = a_turn_that_said("checking the logs first")
    some_results = ToolResults(results=[ToolResult(call_id=SOME_CALL_ID,
                                                   content="22:14 flag switched")])
    a_later_turn = a_turn_that_said("the flag was switched a minute before the climb")
    some_later_results = ToolResults(results=[ToolResult(call_id=SOME_OTHER_CALL_ID,
                                                         content="no deploy in the window")])
    the_second_call = [*DONT_CARE_TRANSCRIPT, a_turn, some_results]

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given(),
            client := _a_recorded_client(_a_client_that_answers(a_turn), recorded),
            calling(lambda: client.converse(DONT_CARE_TRANSCRIPT, [_a_tool()])),
            calling(lambda: client.converse(the_second_call, [_a_tool()]))
        ) \
        .when(
            lambda: client.converse([*the_second_call, a_later_turn, some_later_results],
                                    [_a_tool()])
        ) \
        .then(
            _the_last_entry_continued_the_one_before(recorded,
                                                     [a_later_turn, some_later_results])
        )


@pytest.mark.unit
def test_a_call_after_a_refused_write_is_recorded_whole() -> None:
    # The row it would continue was never written, and a chain pointing at it
    # would be a conversation nobody can read back.
    a_turn = a_turn_that_said("checking the logs first")
    recorded = _a_recorder_refusing_its_first_write()

    Scenario() \
        .given(
            client := RecordedLLMClient(_a_client_that_answers(a_turn),
                                        Replay(SOME_INCIDENT_ID, recorded.take),
                                        SOME_POLICY),
            calling(lambda: client.converse(DONT_CARE_TRANSCRIPT, [_a_tool()]))
        ) \
        .when(
            lambda: client.converse([*DONT_CARE_TRANSCRIPT, a_turn], [_a_tool()])
        ) \
        .then(
            _the_entry_asked(recorded.kept, [*DONT_CARE_TRANSCRIPT, a_turn])
        )


@pytest.mark.unit
def test_a_call_not_continuing_the_last_is_recorded_whole() -> None:
    # A new conversation through the same client.
    some_other_opening: Transcript = [Ask(text="some other question")]

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given(),
            client := _a_recorded_client(
                _a_client_that_answers(a_turn_that_said("dont care what it said")), recorded
            ),
            calling(lambda: client.converse(DONT_CARE_TRANSCRIPT, [_a_tool()]))
        ) \
        .when(
            lambda: client.converse(some_other_opening, [_a_tool()])
        ) \
        .then(
            _the_last_entry_asked(recorded, some_other_opening)
        )


class _ARecorderRefusingItsFirstWrite:
    """A recorder whose first write fails and which keeps every one after."""

    def __init__(self) -> None:
        self.kept = a_recorder_that_keeps_what_it_is_given()
        self._refused = False

    def take(self, entry: ReplayEntry) -> None:
        if not self._refused:
            self._refused = True
            raise RuntimeError("the replay log is unreachable")

        self.kept.take(entry)


def _a_recorder_refusing_its_first_write() -> _ARecorderRefusingItsFirstWrite:
    return _ARecorderRefusingItsFirstWrite()


def _the_last_entry_continued_the_one_before(recorded: KeptEntries,
                                             added: Transcript) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        before, last = recorded.taken[-2], recorded.taken[-1]
        expected = [exchange.model_dump(mode="json") for exchange in added]
        got = (last.request.get(CONTINUES_KEY), last.request.get(ADDED_KEY),
               TRANSCRIPT_KEY in last.request)

        if got != (before.id, expected, False):
            raise AssertionError(f"Expected the last entry to continue [{before.id}] adding "
                                 f"{expected} and nothing whole, got {got}.")

        return True

    return assertion


def _the_last_entry_asked(recorded: KeptEntries, transcript: Transcript) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        asked = recorded.taken[-1].request.get(TRANSCRIPT_KEY)
        expected = [exchange.model_dump(mode="json") for exchange in transcript]

        if asked != expected:
            raise AssertionError(f"Expected the last entry recorded whole as {expected}, got "
                                 f"{asked}.")

        return True

    return assertion


class _AClientThatAnswers:
    """An `LLMClient` that returns a prepared turn and asks nothing of anyone.

    Hand-written rather than autospecced: `LLMClient` is a Protocol, and
    `create_autospec` does not strip `self` from a Protocol's signature, which
    turns every argument assertion into a puzzle.
    """

    def __init__(self, turn: Turn) -> None:
        self._turn = turn

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None, *,
                 within: float | None = None) -> Turn:
        return self._turn


class _AClientThatFails:
    """An `LLMClient` whose model never completed its turn."""

    def __init__(self, failure: Exception) -> None:
        self._failure = failure

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None, *,
                 within: float | None = None) -> Turn:
        raise self._failure


class _AClientThatRemembersItsRoom:
    """An `LLMClient` that answers nothing in particular and keeps what it was
    asked for.

    Hand-written for the reason the two above are: `LLMClient` is a Protocol,
    and `create_autospec` does not strip `self` from a Protocol's signature,
    which turns every argument assertion into a puzzle.

    `max_tokens` is typed as the adapter types it rather than as the Protocol
    does, because the adapter is what this stands in for. The question being
    asked is what reaches the one implementation that holds a policy, and a
    double unable to hold `None` could not express the answer to it.
    """

    def __init__(self) -> None:
        self.room: int | None = NOTHING_HAS_BEEN_ASKED
        self.given: float | None = None

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None, *,
                 within: float | None = None) -> Turn:
        self.room = max_tokens
        self.given = within

        return a_turn_that_said("dont care what it said")


def _a_client_that_answers(turn: Turn) -> LLMClient:
    return _AClientThatAnswers(turn)


def _a_client_that_fails(failure: Exception) -> LLMClient:
    return _AClientThatFails(failure)


def _a_client_that_remembers_its_room() -> _AClientThatRemembersItsRoom:
    """Narrowed to itself rather than to `LLMClient`, because what this test
    reads afterwards is the room it was handed, which the Protocol has no
    business carrying."""
    return _AClientThatRemembersItsRoom()


def _a_recorded_client(client: LLMClient,
                       recorded: KeptEntries,
                       policy: ModelPolicy = SOME_POLICY) -> RecordedLLMClient:
    return RecordedLLMClient(client, Replay(SOME_INCIDENT_ID, recorded.take), policy)


def _a_tool() -> ToolDefinition:
    return ToolDefinition(
        name="get_logs",
        description="Return the service's log lines for a time window.",
        properties={"window_start": {"type": "string"}},
        required=["window_start"]
    )


def _what_was_raised_by(client: RecordedLLMClient) -> Exception | None:
    """Runs the call and hands back whatever came out of it.

    The failure is returned rather than allowed to escape, because the
    assertions are about the record it left behind as much as about itself -
    and a `pytest.raises` around the scenario would end it before the recorder
    could be read.
    """
    try:
        client.converse(DONT_CARE_TRANSCRIPT, [_a_tool()])
    except Exception as error:
        return error

    return None


def _the_client_was_given(client: _AClientThatRemembersItsRoom,
                          seconds: float) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if client.given != seconds:
            raise AssertionError(f"Expected the client given [{seconds}] seconds, it was "
                                 f"given [{client.given}].")

        return True

    return assertion


def _no_room_was_asked_for(client: _AClientThatRemembersItsRoom) -> Assertion[Any]:
    """That the wrapper passed the caller's silence on as silence.

    Read off the wrapped client rather than off the recorded entry, because
    the entry is what the wrapper wrote down and the defect is what it handed
    on. Those are one line of code apart and they are not one claim: a receipt
    reading sixteen thousand while the adapter was handed nothing would be a
    wrapper that behaved correctly and reported badly, and this should fail
    for the other one.

    `None` rather than any figure, because `None` is what the adapter reads as
    "nobody said" - the only value that leaves the policy the client was built
    with able to decide. Every integer is an answer, this file's own included.
    """
    def assertion(_result: Any) -> bool:
        if client.room is not None:
            raise AssertionError(
                f"Expected the wrapped client to be left to its own policy for room, "
                f"and it was asked for [{client.room}]."
            )

        return True

    return assertion


def _each_entry_was_asked(recorded: KeptEntries,
                          *,
                          calls: int,
                          effort: Reasoning,
                          brief_digest: str | None) -> Assertion[Any]:
    """An entry a call, each saying this effort and this brief - and saying that
    there was no brief, where there was none."""
    def assertion(_result: Any) -> bool:
        expected = {EFFORT_KEY: effort.value, BRIEF_DIGEST_KEY: brief_digest}
        got = [{key: entry.request[key] for key in expected if key in entry.request}
               for entry in recorded.taken]

        if got != [expected] * calls:
            raise AssertionError(f"Expected {calls} entries each asked with {expected}, got {got}.")

        return True

    return assertion


def _the_entry_asked(recorded: KeptEntries, transcript: Transcript) -> Assertion[Any]:
    """The conversation as it stood when the call was made."""
    def assertion(_result: Any) -> bool:
        asked = recorded.only().request.get(TRANSCRIPT_KEY)
        expected = [exchange.model_dump(mode="json") for exchange in transcript]

        if asked != expected:
            raise AssertionError(f"Expected the entry to have asked {expected}, got {asked}.")

        return True

    return assertion


def _the_entry_answered(recorded: KeptEntries, turn: Turn) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        answered = recorded.only().response
        expected = turn.model_dump(mode="json")

        if answered != expected:
            raise AssertionError(
                f"Expected the entry to have answered {expected}, got {answered}."
            )

        return True

    return assertion


def _the_failure_recorded_was(recorded: KeptEntries, failure: Exception) -> Assertion[Any]:
    """What the record says about a call that produced no turn.

    The type is asserted rather than the message: which of the ways a model can
    fail to answer this was is what a later reader acts on, and the wording is
    the adapter's to change.
    """
    def assertion(_result: Any) -> bool:
        response = recorded.only().response
        expected = type(failure).__name__

        if response.get("error") != expected:
            raise AssertionError(
                f"Expected the entry to record a [{expected}], got {response}."
            )

        return True

    return assertion


def _the_refusal_recorded_was_for(recorded: KeptEntries, category: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        response = recorded.only().response

        if response.get(CATEGORY_KEY) != category:
            raise AssertionError(
                f"Expected the entry to record a refusal for [{category}], got {response}."
            )

        return True

    return assertion


def _the_failure_recorded_cost(recorded: KeptEntries, billed: Turn) -> Assertion[Any]:
    """What a call that produced no turn was charged for producing nothing.

    Under the same four keys a completed turn uses, because the same SQL reads
    them: `get_tokens_spent` reads the counts out of the stored response,
    and a failure filing them anywhere else would be a spend the incident's
    own total cannot see. That total already has to agree with what the
    budget charged, and since a truncated turn is now charged, a receipt
    without these counts puts the two paths back into disagreement on exactly
    the calls that cost the most and explain the least.
    """
    def assertion(_result: Any) -> bool:
        response = recorded.only().response
        expected = {
            count: getattr(billed, count)
            for count in (
                "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"
            )
        }
        wrong = {
            count: (wanted, response.get(count))
            for count, wanted in expected.items()
            if response.get(count) != wanted
        }
        if wrong:
            raise AssertionError(
                f"Expected the entry to record what the call cost, and {wrong} "
                f"differed (expected, got) in {response}."
            )

        return True

    return assertion
