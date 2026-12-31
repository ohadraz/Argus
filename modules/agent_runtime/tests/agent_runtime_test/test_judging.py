"""A second model asked which claims in a text its record does not hold.

Two callers ask it - the postmortem's grounding, of a write-up and of the
executive overview, and Code-Fix, of the explanation on its pull request - each
under a brief of its own and over a record of its own. What they share is here:
the one tool the judge answers by, how its call is read, and how a quote is
matched against the text it quotes. What a flagged claim is checked against,
and what is done with one, is each caller's.
"""

from __future__ import annotations

from typing import Any, Final, cast
from unittest.mock import Mock, call, create_autospec

import pytest
from agent_runtime import (
    FLAGS_FIELD,
    JUDGE_CLAIMS,
    JUDGE_TOOL_NAME,
    QUOTE_FIELD,
    ROWS_FIELD,
    SUPPORTED_FIELD,
    WHY_FIELD,
    AnswerTruncated,
    Ask,
    Conversation,
    FlaggedClaim,
    JudgeDidNotAnswer,
    ModelDidNotAnswer,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    RequestRejected,
    ToolCall,
    ToolDefinition,
    Transcript,
    Turn,
    TurnPaused,
    has_anything_to_quote,
    is_quoted_in,
    the_claims_flagged,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from pydantic import ValidationError

SOME_CLAIM = "older flag changes were not read"
SOME_OTHER_CLAIM = "Nothing else is at risk"
SOME_ROW = "T8"
SOME_OTHER_ROW = "src/io_shop/spend_summary.py:12"
SOME_REASON = "the flag provider's history was read for the whole day before"
SOME_OTHER_REASON = "the record names no other service"
SOME_TEXT = f"The cause is settled, and {SOME_CLAIM}."
SOME_ASKED: Transcript = [Ask(text=f"The record: [{SOME_ROW}] Read the flag provider's "
                                   f"history.")]
# What the failure raised below says.
SOME_MESSAGE = "the model was overloaded"
# What a judge answering without its call is said as. MIRRORED FROM THE FAILURE
# THE POSTMORTEM'S GROUNDING LOGS TODAY - NOT AN ARBITRARY VALUE.
WHAT_ANSWERING_WITHOUT_THE_CALL_IS_SAID_AS = "it answered without the call"
# A word inside SOME_CLAIM, for a judge to wrap in its own quote marks or set
# off with a dash.
A_WORD_OF_THE_CLAIM = SOME_CLAIM.split()[3]
WORDS_THE_TEXT_DOES_NOT_HOLD = "the flag was switched by hand"
NOTHING = ""
ONLY_SPACING = " \n "
# The quote marks and dashes a judge writes most, each named once.
AN_EM_DASH = "—"
AN_ASCII_HYPHEN = "-"
A_LEFT_CURLY_QUOTE_MARK = "‘"
A_RIGHT_CURLY_QUOTE_MARK = "’"
A_STRAIGHT_QUOTE_MARK = "'"
A_LEFT_DOUBLE_CURLY_QUOTE_MARK = "“"
A_RIGHT_DOUBLE_CURLY_QUOTE_MARK = "”"
# Nothing once the match drops quote marks and dashes.
A_DASH_ALONE = AN_EM_DASH
# Every quote mark and dash the match leaves out. MIRRORED FROM THE MATCH - NOT
# ARBITRARY VALUES.
EVERY_MARK_THE_MATCH_LEAVES_OUT = "\"'`‘’“”«»-‐‑‒–—―−"
# How long the caller's own bound leaves for asking the judge, in seconds.
SOME_TIME_LEFT = 41.5

# JSON Schema's words `agent_runtime` has no public name for.
ITEMS_KEY: Final = "items"
PROPERTIES_KEY: Final = "properties"

DONT_CARE_CALL_ID = "call-1"
DONT_CARE_TOKENS = 0
DONT_CARE_WHAT_IT_SAID_WITH_ITS_CALL = ""
# What a judge says instead of calling its tool: nothing reads it.
DONT_CARE_WHAT_IT_SAID = "The explanation looks grounded to me."
# The words a failure other than silence carries: only its identity is read.
DONT_CARE_MESSAGE = "the walk's time ran out"
# A validation error raised asking the judge, by a turn its own validator
# refuses: only its identity is read.
SOME_VALIDATION_ERROR = ValidationError.from_exception_data(Turn.__name__, [])


@pytest.mark.unit
def test_the_claims_the_judge_flagged_come_back_as_it_flagged_them() -> None:
    # As it wrote them, rows and all: which rows a flagged claim may cite, and
    # whether its quote is the text's, are each caller's to check against its
    # own record and text.
    Scenario() \
        .given(
            a_judge := _a_judge_answering(_judged(_a_flag(SOME_CLAIM, [SOME_ROW]),
                                                  _a_flag(SOME_OTHER_CLAIM, [SOME_OTHER_ROW],
                                                          why=SOME_OTHER_REASON)))
        ) \
        .when(
            lambda: the_claims_flagged(a_judge, SOME_ASKED)
        ) \
        .then(
            the_answer_was([FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW,), why=SOME_REASON),
                            FlaggedClaim(quote=SOME_OTHER_CLAIM, rows=(SOME_OTHER_ROW,),
                                         why=SOME_OTHER_REASON)])
        )


@pytest.mark.unit
def test_a_claim_the_judge_found_support_for_is_not_flagged() -> None:
    # What it found supported is its working, and nothing a caller acts on.
    Scenario() \
        .given(
            a_judge := _a_judge_answering({SUPPORTED_FIELD: [{QUOTE_FIELD: SOME_CLAIM,
                                                              ROWS_FIELD: [SOME_ROW]}],
                                           FLAGS_FIELD: []})
        ) \
        .when(
            lambda: the_claims_flagged(a_judge, SOME_ASKED)
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_the_judge_is_asked_what_it_was_handed_offered_its_one_tool_in_the_time_left() -> None:
    # In the time its caller has left, so asking the judge never outlasts the
    # agent it is made for. Handed a copy, so a transcript changed in place
    # shows.
    Scenario() \
        .given(
            a_judge := _a_judge_answering(_judged())
        ) \
        .when(
            lambda: the_claims_flagged(a_judge, list(SOME_ASKED), within=SOME_TIME_LEFT)
        ) \
        .then(
            _asked_once(a_judge, SOME_ASKED, [JUDGE_CLAIMS], within=SOME_TIME_LEFT)
        )


@pytest.mark.unit
def test_a_judge_asked_with_no_time_named_is_given_no_bound() -> None:
    # The postmortem's judge is asked as it always was, with no deadline of
    # its own.
    Scenario() \
        .given(
            a_judge := _a_judge_answering(_judged())
        ) \
        .when(
            lambda: the_claims_flagged(a_judge, list(SOME_ASKED))
        ) \
        .then(
            _asked_once(a_judge, SOME_ASKED, [JUDGE_CLAIMS], within=None)
        )


@pytest.mark.unit
def test_the_tool_the_judge_is_offered_is_the_one_its_calls_are_read_by() -> None:
    # Offered under one name and read under another, every call the judge made
    # would be read as no call at all, and every text would go out unjudged.
    Scenario() \
        .when(
            lambda: JUDGE_CLAIMS.name
        ) \
        .then(
            the_answer_was(JUDGE_TOOL_NAME)
        )


@pytest.mark.unit
def test_a_judge_answering_in_prose_did_not_answer() -> None:
    # The API will not force the call on these models, so a paragraph can come
    # back. Raised, so each caller says so in its own log, with what failed.
    Scenario() \
        .given(
            a_judge := _a_judge_answering(None)
        ) \
        .when(
            attempting(lambda: the_claims_flagged(a_judge, SOME_ASKED))
        ) \
        .then(
            all_of(
                an_error_was_raised(JudgeDidNotAnswer),
                _the_message_was(WHAT_ANSWERING_WITHOUT_THE_CALL_IS_SAID_AS)
            )
        )


@pytest.mark.unit
def test_a_key_the_judge_was_not_asked_for_is_not_read() -> None:
    # Which fields hold a quote is each caller's to find. A key nobody declared
    # is held to nothing before it gets here, so a judge that wrote one of its
    # own would be setting them, in whatever shape it liked.
    a_flag_naming_fields_of_its_own = {**_a_flag(SOME_CLAIM, [SOME_ROW]), "fields": 5}

    Scenario() \
        .given(
            a_judge := _a_judge_answering(_judged(a_flag_naming_fields_of_its_own))
        ) \
        .when(
            lambda: the_claims_flagged(a_judge, SOME_ASKED)
        ) \
        .then(
            the_answer_was([FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW,), why=SOME_REASON)]))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [ModelDidNotAnswer(SOME_MESSAGE),
                                     ModelRefused(SOME_MESSAGE),
                                     AnswerTruncated(SOME_MESSAGE),
                                     TurnPaused(SOME_MESSAGE),
                                     ModelUnavailable(SOME_MESSAGE),
                                     RequestRejected(SOME_MESSAGE)],
                         ids=["did-not-answer", "refused", "truncated", "paused",
                              "unavailable", "rejected"])
def test_a_judge_that_cannot_be_had_did_not_answer(failure: Exception) -> None:
    # Told apart from a failure of the caller's own: what was being judged is
    # its writer's either way, and a judge nobody could reach must not cost its
    # writer it. So it is none of the failures a caller asking a model of its
    # own catches, or that caller would read the judge's as its own. Said in the
    # failure's own words and no others, which each caller logs as they are, so
    # the log says what failed.
    Scenario() \
        .given(
            a_judge := _a_judge_failing_with(failure)
        ) \
        .when(
            attempting(lambda: the_claims_flagged(a_judge, SOME_ASKED))
        ) \
        .then(
            all_of(
                an_error_was_raised(JudgeDidNotAnswer),
                _raised_as_none_of(ModelDidNotAnswer, ModelUnavailable, RequestRejected),
                _the_message_was(SOME_MESSAGE)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("failure", "rejected"), [
    (RequestRejected(SOME_MESSAGE), True),
    (ModelUnavailable(SOME_MESSAGE), False),
    (ModelDidNotAnswer(SOME_MESSAGE), False)
], ids=["rejected", "unavailable", "did-not-answer"])
def test_a_judge_whose_request_was_rejected_is_told_from_one_that_only_did_not_answer(
    failure: Exception, *, rejected: bool
) -> None:
    # A key, a model or a spending cap is a person's to put right, so its caller says it
    # as an error. The rest may pass by itself.
    Scenario() \
        .given(
            a_judge := _a_judge_failing_with(failure)
        ) \
        .when(
            attempting(lambda: the_claims_flagged(a_judge, SOME_ASKED))
        ) \
        .then(_it_was_rejected(expected=rejected))


@pytest.mark.unit
@pytest.mark.parametrize("a_failure_other_than_silence", [OutOfTime(DONT_CARE_MESSAGE),
                                                          RuntimeError(DONT_CARE_MESSAGE),
                                                          SOME_VALIDATION_ERROR],
                         ids=["out-of-time", "a-bug", "a-validation-error-asking-the-judge"])
def test_a_failure_that_is_not_the_judge_s_reaches_the_caller_as_it_was_raised(
        a_failure_other_than_silence: Exception) -> None:
    # The time running out is the caller's to act on - it knows what is left
    # of its walk and what an unjudged text does next - and read here as a
    # silent judge, it would be logged as one. Nor is a bug a silent judge:
    # read as one, every text would go out unjudged, logged as a judge that
    # did not answer, and replay green. A validation error raised asking the
    # judge is such a bug.
    Scenario() \
        .given(
            a_judge := _a_judge_failing_with(a_failure_other_than_silence)
        ) \
        .when(
            attempting(lambda: the_claims_flagged(a_judge, SOME_ASKED))
        ) \
        .then(
            the_same_error_reached_the_caller(a_failure_other_than_silence)
        )


@pytest.mark.unit
def test_what_the_judge_quotes_and_why_it_flags_are_prose() -> None:
    # Both lists. A quote is the text's own words, and is matched against the
    # text as its prose was written out: left as the judge escaped it, a quote
    # of a sentence with a dash in it would match nothing. And a flag's
    # reason is read by a person, or sent back to the writer.
    Scenario() \
        .when(
            lambda: JUDGE_CLAIMS.prose
        ) \
        .then(
            the_answer_was(frozenset({SUPPORTED_FIELD, FLAGS_FIELD}))
        )


@pytest.mark.unit
def test_the_judge_must_say_of_every_claim_where_it_is_supported_or_flag_it() -> None:
    # A judge free to name only what it doubts flags what it skimmed past:
    # asked for the support of every claim, it looks for it first.
    Scenario() \
        .when(
            lambda: list(JUDGE_CLAIMS.required)
        ) \
        .then(
            the_answer_was([SUPPORTED_FIELD, FLAGS_FIELD])
        )


@pytest.mark.unit
def test_the_judge_gives_a_flag_s_reason_before_its_rows() -> None:
    # A model writes a tool's fields in the order the schema gives them, and a
    # reason left until after the rows came back empty: written first, it is
    # what the rows are then chosen to show.
    Scenario() \
        .when(
            lambda: list(JUDGE_CLAIMS.properties[FLAGS_FIELD][ITEMS_KEY][PROPERTIES_KEY])
        ) \
        .then(
            the_answer_was([QUOTE_FIELD, WHY_FIELD, ROWS_FIELD])
        )


@pytest.mark.unit
@pytest.mark.parametrize("quoted", [
    SOME_CLAIM.upper(),
    SOME_CLAIM.replace(" ", f" {ONLY_SPACING}"),
    SOME_CLAIM.replace(A_WORD_OF_THE_CLAIM,
                       f"{A_LEFT_CURLY_QUOTE_MARK}{A_WORD_OF_THE_CLAIM}{A_RIGHT_CURLY_QUOTE_MARK}"),
    f"{A_LEFT_DOUBLE_CURLY_QUOTE_MARK}{SOME_CLAIM}{A_RIGHT_DOUBLE_CURLY_QUOTE_MARK}",
    SOME_CLAIM.replace(f" {A_WORD_OF_THE_CLAIM}", f" {AN_EM_DASH} {A_WORD_OF_THE_CLAIM}"),
    SOME_CLAIM.replace(f" {A_WORD_OF_THE_CLAIM}", f"{AN_EM_DASH}{A_WORD_OF_THE_CLAIM}"),
    SOME_CLAIM.replace(f" {A_WORD_OF_THE_CLAIM}", f" {AN_ASCII_HYPHEN} {A_WORD_OF_THE_CLAIM}"),
    SOME_CLAIM.replace(f" {A_WORD_OF_THE_CLAIM}",
                       f" {EVERY_MARK_THE_MATCH_LEAVES_OUT}{A_WORD_OF_THE_CLAIM}")
], ids=["case", "spacing", "curly-quote-marks", "wrapped-in-quote-marks", "dash",
        "unspaced-dash", "ascii-hyphen", "every-mark"])
def test_a_quote_differing_only_in_case_spacing_quote_marks_or_dashes_is_quoted_in_a_text(
        quoted: str) -> None:
    # A judge that copied a quote with its own typography quoted the text all
    # the same, and a true flag lost over a curly quote mark is a claim nobody
    # corrects. Quote marks and dashes are left out of the match altogether,
    # not only made alike: a judge adds and drops them as often as it changes
    # them. Dropped as a space, so a dash written between two words keeps
    # them two.
    Scenario() \
        .given(
            SOME_TEXT
        ) \
        .when(
            lambda: is_quoted_in(quoted, SOME_TEXT)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize("text", [
    SOME_TEXT.upper(),
    SOME_TEXT.replace(SOME_CLAIM, SOME_CLAIM.capitalize().replace(
        f" {A_WORD_OF_THE_CLAIM}", f" {AN_ASCII_HYPHEN} {A_WORD_OF_THE_CLAIM}")),
    SOME_TEXT.replace(A_WORD_OF_THE_CLAIM,
                      f"{A_STRAIGHT_QUOTE_MARK}{A_WORD_OF_THE_CLAIM}{A_STRAIGHT_QUOTE_MARK}"),
    SOME_TEXT.replace(f" {A_WORD_OF_THE_CLAIM}",
                      f" {EVERY_MARK_THE_MATCH_LEAVES_OUT}{A_WORD_OF_THE_CLAIM}")
], ids=["case", "a-capital-and-an-ascii-hyphen", "straight-quote-marks", "every-mark"])
def test_a_quote_is_quoted_in_a_text_differing_from_it_only_in_case_quote_marks_or_dashes(
        text: str) -> None:
    # Folded on both sides: a writer's capital, quote mark or hyphen is as much
    # its typography as the judge's is.
    Scenario() \
        .given(
            text
        ) \
        .when(
            lambda: is_quoted_in(SOME_CLAIM, text)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_quote_with_straight_quote_marks_is_quoted_in_a_text_with_curly_ones() -> None:
    a_text_with_curly_quote_marks = SOME_TEXT.replace(
        A_WORD_OF_THE_CLAIM,
        f"{A_LEFT_CURLY_QUOTE_MARK}{A_WORD_OF_THE_CLAIM}{A_RIGHT_CURLY_QUOTE_MARK}")
    a_quote_with_straight_ones = SOME_CLAIM.replace(
        A_WORD_OF_THE_CLAIM,
        f"{A_STRAIGHT_QUOTE_MARK}{A_WORD_OF_THE_CLAIM}{A_STRAIGHT_QUOTE_MARK}")

    Scenario() \
        .given(
            a_text_with_curly_quote_marks
        ) \
        .when(
            lambda: is_quoted_in(a_quote_with_straight_ones, a_text_with_curly_quote_marks)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize("quoted", [WORDS_THE_TEXT_DOES_NOT_HOLD, NOTHING, ONLY_SPACING,
                                    A_DASH_ALONE],
                         ids=["other-words", "empty", "whitespace", "a-dash-alone"])
def test_words_a_text_does_not_hold_and_nothing_at_all_are_not_quoted_in_it(
        quoted: str) -> None:
    # Nothing at all included: every text holds the empty string, so a quote of
    # nothing would quote all of them - and a dash alone is nothing once the
    # match has dropped it.
    Scenario() \
        .given(
            SOME_TEXT
        ) \
        .when(
            lambda: is_quoted_in(quoted, SOME_TEXT)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize("text", [
    NOTHING,
    ONLY_SPACING,
    A_DASH_ALONE,
    f"{A_LEFT_CURLY_QUOTE_MARK} {A_DASH_ALONE} {A_RIGHT_CURLY_QUOTE_MARK}"
], ids=["empty", "whitespace", "a-dash-alone", "quote-marks-and-a-dash-alone"])
def test_a_text_nothing_is_left_of_once_matched_has_nothing_to_quote(text: str) -> None:
    # Whatever a judge quotes, the quote is in no such text, so no flag on it
    # could be kept and a caller need not pay to ask.
    Scenario() \
        .given(
            text
        ) \
        .when(
            lambda: has_anything_to_quote(text)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize("text", [
    SOME_TEXT,
    f"{A_LEFT_CURLY_QUOTE_MARK}{A_WORD_OF_THE_CLAIM}{A_RIGHT_CURLY_QUOTE_MARK}"
], ids=["words", "a-word-in-quote-marks"])
def test_a_text_with_a_word_in_it_has_something_to_quote(text: str) -> None:
    Scenario() \
        .given(
            text
        ) \
        .when(
            lambda: has_anything_to_quote(text)
        ) \
        .then(
            the_answer_was(expected=True)
        )


def _a_flag(quote: str, rows: list[str], *, why: str = SOME_REASON) -> dict[str, Any]:
    return {QUOTE_FIELD: quote, WHY_FIELD: why, ROWS_FIELD: rows}


def _judged(*flags: dict[str, Any]) -> dict[str, Any]:
    return {SUPPORTED_FIELD: [], FLAGS_FIELD: list(flags)}


def _a_judge_answering(arguments: dict[str, Any] | None) -> Mock:
    """A judge answering once, with a call to its tool carrying `arguments` -
    or, given `None`, with a paragraph and no call."""
    calls = ([] if arguments is None
             else [ToolCall(id=DONT_CARE_CALL_ID, name=JUDGE_TOOL_NAME, arguments=arguments)])
    turn = Turn(text=DONT_CARE_WHAT_IT_SAID_WITH_ITS_CALL if calls else DONT_CARE_WHAT_IT_SAID,
                tool_calls=calls, input_tokens=DONT_CARE_TOKENS, output_tokens=DONT_CARE_TOKENS)

    return cast(Mock, create_autospec(Conversation, instance=True, side_effect=[turn]))


def _a_judge_failing_with(failure: Exception) -> Mock:
    return cast(Mock, create_autospec(Conversation, instance=True, side_effect=[failure]))


def _it_was_rejected(*, expected: bool) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if not isinstance(error, JudgeDidNotAnswer) or error.rejected is not expected:
            raise AssertionError(
                f"Expected a judge that did not answer, its request rejected [{expected}], "
                f"got [{error!r}], rejected [{getattr(error, 'rejected', None)}]."
            )

        return True

    return assertion


def _the_message_was(expected: str) -> Assertion[Exception | None]:
    """The error's message is `expected` and nothing else: each caller logs it
    as it stands, so a word added here is a word added to every log line."""
    def assertion(error: Exception | None) -> bool:
        if str(error) != expected:
            raise AssertionError(
                f"Expected the error's message to be [{expected}], and it was [{error}].")

        return True

    return assertion


def _raised_as_none_of(*callers_own: type[Exception]) -> Assertion[Exception | None]:
    """The error is none of `callers_own`, nor of any type derived from them."""
    def assertion(error: Exception | None) -> bool:
        caught_as = [each.__name__ for each in callers_own if isinstance(error, each)]

        if caught_as:
            raise AssertionError(
                f"Expected the error to be none of the caller's own failures, and it was "
                f"[{type(error).__name__}], caught as {caught_as}")

        return True

    return assertion


def _asked_once(judge: Mock,
                expected_asked: Transcript,
                expected_offered: list[ToolDefinition],
                *,
                within: float | None) -> Assertion[list[FlaggedClaim]]:
    def assertion(_: list[FlaggedClaim]) -> bool:
        expected = [call(expected_asked, expected_offered, within=within)]

        if judge.call_args_list != expected:
            raise AssertionError(
                f"Expected the judge asked once, as [{expected}]; it was asked as "
                f"[{judge.call_args_list}].")

        return True

    return assertion
