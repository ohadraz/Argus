"""What a person meant, as the model classifies it - asked once, and once more
where its answer cannot be used.

An answer that cannot be used - prose instead of a call, or a call naming
something other than the five meanings, or two calls naming different ones - is
asked for once more, and after that the message is left unclassified. So is one
the model declined, or ran out of room answering, and that is not asked again: the
same question is likely to end the same way. Never more than twice: the intent
reader takes every message in order, and a message that is never classified holds
up every message behind it. And never for longer than `LONGEST_ASKED`, both times
together: past it the failure is raised, and the message is tried again later.

What an unclassified message counts as, and who is told, is `understanding`'s
to say: only it knows which incident and which message it was.
"""

from __future__ import annotations

from typing import Final

from agent_runtime import AsksUntilAnswered, LLMClient, Turn, ask_until_answered, the_calls
from conversation_contract import Meaning

from message_intent.prompting import (
    MEANING_FIELD,
    SUBMIT_MEANING,
    SUBMIT_TOOL_NAME,
    opening_ask,
)
from message_intent.retrying import LONGEST_ASKED

# How many times the model is asked about one message, at most.
_ATTEMPTS: Final = 2


def classify(words: str,
             llm: LLMClient,
             *,
             platform: str,
             ask: AsksUntilAnswered[Meaning] = ask_until_answered) -> Meaning | None:
    """What the person meant by `words`, written on `platform` - the chat
    platform's name, as its adapter gives it - or `None` where the model gave no
    usable answer. Raises `OutOfTime` where it had not answered in `LONGEST_ASKED`.

    `ask` is how it is asked, again where an answer cannot be used: a seam, so
    this module's suite holds what it asks and how it reads an answer, and
    leaves the asking to its own."""
    return ask(llm, opening_ask(words, platform), [SUBMIT_MEANING], _the_meaning_in,
               attempts=_ATTEMPTS, within=LONGEST_ASKED.total_seconds())


def _the_meaning_in(turn: Turn) -> Meaning | None:
    """The meaning the turn submitted, or `None` where it submitted none of the
    five, or two that differ: they do not say which was meant, and the order they
    came in is no reason to act on one."""
    submitted = {said if isinstance(said := call.arguments.get(MEANING_FIELD), str) else None
                 for call in the_calls(turn, SUBMIT_TOOL_NAME)}

    if len(submitted) != 1:
        return None

    meaning = submitted.pop()

    return Meaning(meaning) if meaning in set(Meaning) else None
