"""A second model asked which claims in a text its record does not hold.

Two callers ask it - the postmortem's grounding, of a write-up and of the
executive overview, and Code-Fix, of the explanation on its pull request - each
under a brief of its own and over a record of its own. What they share is here:
the one tool the judge answers by, how its call is read, and how a quote is
matched against the text it quotes. What a flagged claim is checked against,
and what is done with one, is each caller's.

A judge that cannot be had - one that did not answer, could not be reached, or
whose request was refused - and one that answered without its call are one
failure to a caller: nothing was judged, and what was being judged is its
writer's either way. Any other failure, the time running out included, is the
caller's own and reaches it as it was raised.
"""

from __future__ import annotations

import re
from typing import Final

from core import said_in_its_words

from agent_runtime.calls import the_call
from agent_runtime.client import Conversation, ModelDidNotAnswer, ModelUnavailable, RequestRejected
from agent_runtime.flagged_claim import FlaggedClaim
from agent_runtime.json_schema import (
    ARRAY_TYPE,
    DESCRIPTION_KEY,
    ITEMS_KEY,
    OBJECT_TYPE,
    PROPERTIES_KEY,
    REQUIRED_KEY,
    STRING_TYPE,
    TYPE_KEY,
)
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.transcript import Transcript

JUDGE_TOOL_NAME: Final = "judge_claims"
SUPPORTED_FIELD: Final = "supported"
FLAGS_FIELD: Final = "flags"
QUOTE_FIELD: Final = "quote"
ROWS_FIELD: Final = "rows"
WHY_FIELD: Final = "why"

# What a judge that answered without its call is said as.
ANSWERED_WITHOUT_THE_CALL: Final = "it answered without the call"

# Left out of a quote before it is looked for: quote marks and dashes of every
# kind a model writes.
_TYPOGRAPHY: Final = re.compile("[\"'`\u2018\u2019\u201c\u201d\u00ab\u00bb"
                                "\\-\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
_SPACING: Final = re.compile(r"\s+")

JUDGE_CLAIMS: Final = ToolDefinition(
    name=JUDGE_TOOL_NAME,
    description=(
        "Submit every claim in the document, each either as supported or as flagged. "
        "Supported: the document's own words, quoted exactly, and the record's rows that "
        "support it. Flagged: the document's own words, quoted exactly, why, and the "
        "record's rows that contradict it (none where no row speaks to it at all). Empty "
        "lists say the document makes no claim to judge."
    ),
    properties={
        SUPPORTED_FIELD: {
            TYPE_KEY: ARRAY_TYPE,
            ITEMS_KEY: {
                TYPE_KEY: OBJECT_TYPE,
                PROPERTIES_KEY: {
                    QUOTE_FIELD: {TYPE_KEY: STRING_TYPE},
                    ROWS_FIELD: {TYPE_KEY: ARRAY_TYPE, ITEMS_KEY: {TYPE_KEY: STRING_TYPE}}
                },
                REQUIRED_KEY: [QUOTE_FIELD, ROWS_FIELD]
            }
        },
        FLAGS_FIELD: {
            TYPE_KEY: ARRAY_TYPE,
            ITEMS_KEY: {
                TYPE_KEY: OBJECT_TYPE,
                # The reason before the rows: properties are written in the
                # schema's order, and a reason left to the end of a flag came
                # back empty.
                PROPERTIES_KEY: {
                    QUOTE_FIELD: {TYPE_KEY: STRING_TYPE},
                    WHY_FIELD: {
                        TYPE_KEY: STRING_TYPE,
                        DESCRIPTION_KEY: "One sentence: what the record holds instead. Never "
                                       "empty."
                    },
                    ROWS_FIELD: {TYPE_KEY: ARRAY_TYPE, ITEMS_KEY: {TYPE_KEY: STRING_TYPE}}
                },
                REQUIRED_KEY: [QUOTE_FIELD, WHY_FIELD, ROWS_FIELD]
            }
        }
    },
    required=[SUPPORTED_FIELD, FLAGS_FIELD],
    # Both: a quote is the judged text's own words, matched against the text as
    # its prose was repaired, and a reason is said to a reader.
    prose=frozenset({SUPPORTED_FIELD, FLAGS_FIELD})
)


class JudgeDidNotAnswer(Exception):
    """Nothing was judged: the judge did not answer, could not be reached, had
    its request refused, or answered without its call - said in the words of
    what failed.

    Not a `ModelDidNotAnswer`, nor any failure a caller asking a model of its
    own catches: what was being judged is its writer's either way, and a
    caller that read the judge's failure as its own would let a judge nobody
    could reach cost its writer the answer.

    `rejected` is whether the request itself was refused - by a key, a model or a
    spending cap, say - which a person has to put right, and which its caller logs as
    an error. Anything else may pass by itself.
    """

    def __init__(self, said: str, *, rejected: bool = False) -> None:
        super().__init__(said)
        self.rejected = rejected


def the_claims_flagged(converse: Conversation,
                       asked: Transcript,
                       *,
                       within: float | None = None) -> list[FlaggedClaim]:
    """Every claim the judge, asked `asked`, flags - as it wrote them, rows
    and all, with no fields: which rows a flag may cite, and whether its quote
    is the judged text's, are the caller's to check.

    `within` is how long the caller has left to ask in, and `None` no bound
    of the caller's own. Raises `JudgeDidNotAnswer` where nothing was judged;
    anything else, `OutOfTime` included, reaches the caller as it was raised.
    What the judge found supported is its working, and is not read; neither is
    a key its tool does not declare.
    """
    try:
        turn = converse(asked, [JUDGE_CLAIMS], within=within)
    except (ModelDidNotAnswer, ModelUnavailable, RequestRejected) as failure:
        raise JudgeDidNotAnswer(
            said_in_its_words(failure), rejected=isinstance(failure, RequestRejected)
        ) from failure

    call = the_call(turn, JUDGE_TOOL_NAME)
    if call is None:
        raise JudgeDidNotAnswer(ANSWERED_WITHOUT_THE_CALL)

    return [FlaggedClaim(quote=flag[QUOTE_FIELD], rows=tuple(flag[ROWS_FIELD]),
                         why=flag[WHY_FIELD])
            for flag in call.arguments[FLAGS_FIELD]]


def is_quoted_in(quote: str, text: str) -> bool:
    """Whether `text` holds `quote`, matched as a reader would match it - case,
    spacing, quote marks and dashes left out. A quote of nothing is in no text:
    every text holds the empty string, so it would quote all of them."""
    return has_anything_to_quote(quote) and _as_compared(quote) in _as_compared(text)


def has_anything_to_quote(text: str) -> bool:
    """Whether anything is left of `text` once a quote is matched in it. Where
    nothing is, no quote is in it, so no flag on it could be kept and a judge
    asked of it would be paid for nothing."""
    return bool(_as_compared(text))


def _as_compared(text: str) -> str:
    """Text as a quote is matched in it: folded, its quote marks and dashes
    left out, and its spacing made single."""
    return _SPACING.sub(" ", _TYPOGRAPHY.sub(" ", text.casefold())).strip()
