"""What a model provider will answer, before anybody asks it anything.

The seed both adapters in the port's suite are built from: the double answers
from it directly, and the suite seeds the Anthropic stand-in with the same
answers spelled as Anthropic writes them. Every value is frozen and every
collection the seed itself holds a tuple - a `Turn` carries its calls as the
kernel's list - so a seed is the same seed whoever holds it.

A model has nothing standing to hold - no records, no state a question reads -
so a seed is the answers it will give, in the order it will give them. A
provider nothing reaches is not an answer but how the double is built
(`unreachable`), since it answers every question the same way.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_runtime import Exchange, ToolDefinition, Turn
from core.models import ModelPolicy


@dataclass(frozen=True)
class Refusing:
    """The model reads the question and declines it: `ModelRefused`, carrying
    what the refusal was `billed` - a complete response, charged as one."""

    billed: Turn


@dataclass(frozen=True)
class Truncating:
    """The model runs out of room before it finishes: `AnswerTruncated`,
    carrying what the attempt was `billed` - every token of its cap."""

    billed: Turn


@dataclass(frozen=True)
class Pausing:
    """The model pauses mid-turn, expecting to be resumed: `TurnPaused`,
    carrying what the attempt was `billed`."""

    billed: Turn


@dataclass(frozen=True)
class Rejecting:
    """The provider rejects the request as asked, in its own words:
    `RequestRejected`."""

    said: str


# What the model gives once it answers: the turn, or the way it fails to.
type Given = Turn | Refusing | Truncating | Pausing | Rejecting


@dataclass(frozen=True)
class Slow:
    """An answer that takes `seconds` to arrive. Asked with less time than
    that, the call is `OutOfTime` and the answer is spent, as an attempt
    abandoned at its deadline is; asked with that long or more, or with no
    bound, it is `answer`, given or raised as it would be alone. Decided from
    the figures - nothing sleeps."""

    answer: Given
    seconds: float


# One answer to one question: the turn the model gives, or the way it fails to,
# arriving at once or after a while.
type Answer = Given | Slow


@dataclass(frozen=True)
class ModelState:
    """The provider's name, as telemetry files its calls, and the answers it
    gives, one per question, in order."""

    name: str
    answers: tuple[Answer, ...]


@dataclass(frozen=True)
class Asked:
    """One question put to the provider, as a suite reads back what was asked:
    under which policy, about what, offering which tools, and with how much
    room - the caller's figure, or the policy's where the caller named none.
    The conversation is kept as it stood when asked."""

    policy: ModelPolicy
    transcript: tuple[Exchange, ...]
    tools: tuple[ToolDefinition, ...]
    room: int
