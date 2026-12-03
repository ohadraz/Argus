"""A person's question, answered from the incident's record - asked once, and
once more.

The model is given the question exactly as written and the incident's timeline,
one line per event, each said in full as the postmortem's timeline gives it,
and nothing else. It is
held to that: an answer the record does not support is worse than none,
because the person reading it has no way to tell. Saying the record is silent
is an answer.

The answer is the one field of a tool the model must call, so a reply is never
parsed out of prose. An answer that cannot be used - prose, a blank, no answer
at all - is asked for once more, and after that there is none, for
`classifying`'s reason: the intent reader takes every message in order. What the
person is then told is `understanding`'s to say.
"""

from __future__ import annotations

from collections.abc import Sequence
from textwrap import indent
from typing import Final

from core import to_iso
from core.llm import AsksUntilAnswered, LLMClient, ask_until_answered, the_call
from core.models import Ask, ToolDefinition, Transcript, Turn
from narration import NarrationLine, said_in_full

# The tool's name and its one field, named once: the definition offered to the
# model and the reading of its call both use them.
ANSWER_TOOL_NAME: Final = "submit_answer"
ANSWER_FIELD: Final = "answer"

SUBMIT_ANSWER = ToolDefinition(
    name=ANSWER_TOOL_NAME,
    description="Submit your answer to the person's question about the incident.",
    properties={
        ANSWER_FIELD: {
            "type": "string",
            "description": (
                "The answer, as it will be posted in the thread: a few plain "
                "sentences, addressed to the person who asked."
            )
        }
    },
    required=[ANSWER_FIELD],
    prose=frozenset({ANSWER_FIELD})
)

# How many times the model is asked about one question.
_ATTEMPTS: Final = 2


def answer(question: str,
           story: Sequence[NarrationLine],
           llm: LLMClient,
           *,
           platform: str,
           ask: AsksUntilAnswered[str] = ask_until_answered) -> str | None:
    """The answer to `question`, asked on `platform` - the chat platform's name,
    as its adapter gives it - from the incident's timeline, or `None` where the
    model gave no usable answer twice.

    `ask` is how it is asked, again where an answer cannot be used: a seam, so
    this module's suite holds what it asks and how it reads an answer, and
    leaves the asking to its own."""
    return ask(llm, _the_opening(question, story, platform), [SUBMIT_ANSWER], _the_answer_in,
               attempts=_ATTEMPTS)


def _the_opening(question: str,
                 story: Sequence[NarrationLine],
                 platform: str) -> Transcript:
    """The question, the timeline, and what the answer may rest on, in one
    message."""
    return [Ask(text="\n".join([
        f"A person asked this in the {platform} thread of an incident Argus is "
        "responding to:",
        "",
        question,
        "",
        "This is everything Argus has recorded about the incident, oldest first:",
        "",
        *(said for line in story for said in _the_line_and_its_aside(line)),
        "",
        "Answer only from these lines. Where they do not hold the answer, say "
        "that the record does not say, rather than guessing. Do not say Argus "
        "will do anything; answer what happened.",
        "Tell what a line says was measured or seen in that line's own words, "
        "never as another measure: a service no longer at the incident's level "
        "has left that level, which is not the same as being back to normal.",
        "",
        f"Call {ANSWER_TOOL_NAME} with your answer."
    ]))]


def _the_line_and_its_aside(line: NarrationLine) -> list[str]:
    """One line of the timeline in full - what a page lays out beside its
    sentence, the move and the candidates, said in it - and what it says
    beside itself indented under it, every line of it, which already says
    whose reading it is."""
    said = [f"- {to_iso(line.at)} {line.who}: {said_in_full(line)}"]

    return [*said, indent(line.aside, "  ")] if line.aside else said


def _the_answer_in(turn: Turn) -> str | None:
    """The answer the turn submitted, or `None` where it submitted none, or
    one with nothing in it."""
    answering = the_call(turn, ANSWER_TOOL_NAME)
    if answering is None:
        return None

    submitted = answering.arguments.get(ANSWER_FIELD)

    return submitted.strip() if isinstance(submitted, str) and submitted.strip() else None
