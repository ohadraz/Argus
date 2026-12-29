"""The loop an agent drives a model in, until its policy says it has ended.

The mechanism is said here once: whether to go on, whether the incident is
still wanted, asking the model, the ways a turn can fail to arrive,
charging the turn and keeping it, and putting what the model is told next
after it. Everything else - what a turn means, what the model is told, the
tools it is offered, and every way the loop ends - is the agent's, in the
policy it hands in.

Whether to go on is asked before whether the incident is still wanted, so an
agent out of room and no longer wanted at once ends as out of room.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from core.still_wanted import StillWanted

from agent_runtime.client import (
    AnswerTruncated,
    Conversation,
    ModelDidNotAnswer,
    ModelRefused,
    OutOfTime,
)
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.transcript import Exchange
from agent_runtime.turn import Turn


@dataclass(frozen=True)
class Ended[T]:
    """What a loop ends with, told apart from the next thing the model is
    told.

    A dataclass rather than a NamedTuple: a generic NamedTuple narrowed by
    `isinstance` comes back as `Ended[Any]`, and its value as `Any`."""

    value: T


class TurnPolicy[T](Protocol):
    """What one agent does at each point of the loop. Every ending is a value,
    and the loop answers with it. What a policy raises is a failure, which the
    loop lets through to its caller."""

    def goes_on(self) -> bool:
        """Whether there is another turn to take, asked before each."""
        ...

    def stopped(self) -> T:
        """The ending where the incident is no longer wanted."""
        ...

    def tools(self) -> list[ToolDefinition]:
        """What the model is offered this turn."""
        ...

    def cut_short(self, cut_short: AnswerTruncated, /) -> T:
        """The ending where the model ran out of room for its answer."""
        ...

    def declined(self, declined: ModelRefused, /) -> T:
        """The ending where the model declined to answer."""
        ...

    def unusable(self, unusable: ModelDidNotAnswer, /) -> T:
        """The ending where what came back is no answer in any other way: it did
        not fit its schema, asked again where there was time to, or the turn
        ended in a way Argus does not know or never offered."""
        ...

    def out_of_time(self, out_of_time: OutOfTime, /) -> T:
        """The ending where the agent's time ran out during a call, or a retry
        could not be waited for inside it - which can happen before its budget
        has reached the bound, so the ending names the time itself."""
        ...

    def time_left(self) -> float | None:
        """How long the next call may take, `None` for no bound - asked before
        each call, once `goes_on` has said there is one, since only the policy
        knows a call it grants past its bounds."""
        ...

    def on_turn(self, turn: Turn, /) -> Ended[T] | list[Exchange]:
        """The turn read: an ending, or what the model is told next, in the
        order it is told - the results, then a notice where there is one."""
        ...

    def ran_out(self) -> T:
        """The ending where `goes_on` said there was no other turn."""
        ...


def converse_until[T](policy: TurnPolicy[T],
                      /,
                      *,
                      converse: Conversation,
                      transcript: list[Exchange],
                      record: Callable[[Turn], None],
                      still_wanted: StillWanted) -> T:
    """Drives the model through `policy` until one of its endings.

    `transcript` is the conversation so far, and is added to as it goes: each
    turn, then what the model is told next. `record` charges each turn, before
    the policy reads it. A turn that never arrived is charged nothing here:
    what it was billed (`ModelDidNotAnswer.billed`) is the policy's to charge,
    in its ending, or not.

    Each call is given the time the policy says is left, so no call outlasts
    the agent it is made for.
    """
    while policy.goes_on():
        if not still_wanted():
            return policy.stopped()

        try:
            turn = converse(transcript, policy.tools(), within=policy.time_left())
        except AnswerTruncated as cut_short:
            return policy.cut_short(cut_short)
        except ModelRefused as declined:
            return policy.declined(declined)
        except ModelDidNotAnswer as unusable:
            return policy.unusable(unusable)
        except OutOfTime as out_of_time:
            return policy.out_of_time(out_of_time)

        record(turn)
        transcript.append(turn)

        told = policy.on_turn(turn)
        if isinstance(told, Ended):
            return told.value

        transcript.extend(told)

    return policy.ran_out()
