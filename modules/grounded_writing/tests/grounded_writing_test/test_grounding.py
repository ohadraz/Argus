"""A second model reading an answer against the record it was written from.

No code check can tell a claim the record holds from one it does not: "the
flag was never read" is a sentence about meaning. So a judge is asked, and
what it says is held to what code can check - a flag quoting words the answer
does not hold, or citing a row the record does not have, is the judge being
wrong, and is dropped.

The judge says of every claim either where the record supports it or that it
does not: made to look for the support, it stops flagging what it skimmed
past. Only the flags are kept; the support is the judge's working.

A judge that does not answer judges nothing, and says so in the log: the
answer it was to judge is kept either way.
"""

from __future__ import annotations

import logging
from typing import Any, cast
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import (
    FLAGS_FIELD,
    JUDGE_TOOL_NAME,
    QUOTE_FIELD,
    RETRIEVED_TEXT_IS_DATA,
    ROWS_FIELD,
    SUPPORTED_FIELD,
    WHY_FIELD,
    Ask,
    FlaggedClaim,
    LLMClient,
    ModelUnavailable,
    RequestRejected,
    ToolCall,
    Transcript,
    Turn,
)
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    attempting,
    one_record_was_logged,
    the_same_error_reached_the_caller,
)
from grounded_writing.grounding import (
    NO_REASON_GIVEN,
    Grounding,
    faults_of,
    flags_on,
    the_judge_brief,
)

from grounded_writing_test.framework.builders import a_model_answering_in_turn

SOME_ROW = "T8"
SOME_OTHER_ROW = "T9"
# A log group's label, as `log_groups` mints one: G and four lower-case hex, or
# more where two messages would share four.
SOME_LOG_GROUP = "G7e5d"
SOME_LOG_GROUP_TOLD_APART = "G2278b"
SOME_ROWS = frozenset({SOME_ROW, SOME_OTHER_ROW, SOME_LOG_GROUP, SOME_LOG_GROUP_TOLD_APART})
A_ROW_THE_RECORD_DOES_NOT_HAVE = "T99"
A_LOG_GROUP_THE_RECORD_DOES_NOT_HAVE = "G2278c"
# A figure's name, as the record prints it after the figure: a row's first
# figure is named by the row's label and a 1.
SOME_FIGURE = f"{SOME_ROW}.1"
A_FIGURE_THE_RECORD_DOES_NOT_HAVE = "A4"
# A line with no label, named as the brief tells the judge to: in its words.
SOME_LINE_IN_ITS_OWN_WORDS = "Actions it took: none"

SOME_FIELD = "root_cause"
SOME_OTHER_FIELD = "still_at_risk"
SOME_CLAIM = "older flag changes were not read"
WORDS_THE_ANSWER_DOES_NOT_HOLD = "the flag was switched by hand"
SOME_OTHER_CLAIM = "Nothing else is at risk"
SOME_ANSWER = {SOME_FIELD: f"The cause is settled, and {SOME_CLAIM}.",
               SOME_OTHER_FIELD: f"{SOME_OTHER_CLAIM}."}
SOME_RECORD = (f"[{SOME_ROW}] Read the flag provider's history - 0 {{{SOME_FIGURE}}} flag "
               f"changes, the day before.")
SOME_REASON = "the flag provider's history was read for the whole day before"
SOME_OTHER_REASON = "nothing in the record speaks to what else is at risk"
# Quotes of nothing: every field holds them.
A_QUOTE_OF_NOTHING = ""
A_QUOTE_OF_ONLY_SPACING = " \n "
# Reasons a judge has given that say nothing a writer can act on - the last as
# a pilot judge wrote one.
AN_EMPTY_REASON = ""
A_REASON_OF_ONLY_SPACING = " \n "
A_ONE_WORD_REASON = "x"
SOME_SCOPE = ("Placeholders in braces are filled in by code and are not judged.",
              "Words said to be another agent's are grounded if that agent said them.")

# What the failure raised below says.
SOME_MESSAGE = "the model was overloaded"
# The words a bug carries: only its identity is read.
DONT_CARE_MESSAGE = "a bug under the judge"
THE_JUDGE_S_LOGGER = "grounded_writing.grounding"
DID_NOT_ANSWER = "grounding judge did not answer"
# Whose log a grounding's flags are said in, and in what words: the caller's.
SOME_LOGGER = "some.writer"
SOME_LOG_MESSAGE = "some claim not grounded"
# The one field a writer has judged for where a sentence sits, and what the
# writer was told does not belong in it.
SOME_JUDGED_FIELD = "missed"
WHAT_DOES_NOT_BELONG_IN_IT = "What was missed. Not a cause said again."
# What a fault sent back says to the writer, in its words. MIRRORED FROM THE
# FAULT - NOT ARBITRARY VALUES.
CORRECTING_IT_IS_ASKED = "correct or hedge this claim"
NOTHING_ELSE_IS_TO_MOVE = "keep everything else"
NO_ROW_HOLDS_IT = "no row holds it"

DONT_CARE_CALL_ID = "call-1"
DONT_CARE_TOKENS = 0
DONT_CARE_TEXT = ""


@pytest.mark.unit
@pytest.mark.parametrize("row_as_cited", [SOME_ROW, f"[{SOME_ROW}]", SOME_ROW.lower()],
                         ids=["as-labelled", "as-the-brief-prints-it", "lower-case"])
def test_a_flag_quoting_the_answer_against_rows_the_record_holds_is_kept(
        row_as_cited: str) -> None:
    # The brief prints a row as "[T8]", and a judge copying it so cited the
    # row all the same.
    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(SOME_CLAIM, [row_as_cited]))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged([FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW,), why=SOME_REASON,
                                   fields=(SOME_FIELD,))])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("row_as_cited", "its_row"), [
    (SOME_LOG_GROUP, SOME_LOG_GROUP),
    (f"[{SOME_LOG_GROUP}]", SOME_LOG_GROUP),
    (SOME_LOG_GROUP.upper(), SOME_LOG_GROUP),
    (SOME_LOG_GROUP_TOLD_APART.upper(), SOME_LOG_GROUP_TOLD_APART)
], ids=["as-labelled", "as-the-brief-prints-it", "upper-case", "longer-in-upper-case"])
def test_a_flag_citing_a_label_with_lower_case_letters_is_kept_as_the_record_spells_it(
        row_as_cited: str, its_row: str) -> None:
    # A log group's label carries lower-case letters, and a judge writing it
    # in capitals cited the row all the same. Kept as the record spells it, so
    # the flag names a row the record has.
    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(SOME_CLAIM, [row_as_cited]))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged([FlaggedClaim(quote=SOME_CLAIM, rows=(its_row,), why=SOME_REASON,
                                   fields=(SOME_FIELD,))])
        )


@pytest.mark.unit
def test_a_flag_citing_no_row_is_kept() -> None:
    # A claim no row holds at all is the commonest ungrounded claim there is,
    # and has nothing to cite.
    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(SOME_CLAIM, []))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged([FlaggedClaim(quote=SOME_CLAIM, rows=(), why=SOME_REASON,
                                   fields=(SOME_FIELD,))])
        )


@pytest.mark.unit
def test_a_flag_quoting_words_the_answer_does_not_hold_is_dropped_and_the_rest_kept() -> None:
    # Sent back, it would ask the writer to correct a sentence it never wrote.
    # Dropped alone: the judge's other flags, before it and after it, are as
    # good as they were, and stay in the order the judge raised them.
    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(SOME_CLAIM, [SOME_ROW]),
                                         _a_flag(WORDS_THE_ANSWER_DOES_NOT_HOLD, [SOME_ROW]),
                                         _a_flag(SOME_OTHER_CLAIM, [SOME_OTHER_ROW]))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged([FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW,), why=SOME_REASON,
                                   fields=(SOME_FIELD,)),
                      FlaggedClaim(quote=SOME_OTHER_CLAIM, rows=(SOME_OTHER_ROW,),
                                   why=SOME_REASON, fields=(SOME_OTHER_FIELD,))])
        )


@pytest.mark.unit
@pytest.mark.parametrize("nothing", [A_QUOTE_OF_NOTHING, A_QUOTE_OF_ONLY_SPACING],
                         ids=["empty", "whitespace"])
def test_a_flag_quoting_nothing_is_dropped(nothing: str) -> None:
    # Every field holds the empty string, so a flag quoting it would be sent
    # back against the whole answer.
    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(nothing, [SOME_ROW]))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged([])
        )


@pytest.mark.unit
@pytest.mark.parametrize("figure_as_cited", [SOME_FIGURE, f"{{{SOME_FIGURE}}}",
                                             SOME_FIGURE.lower()],
                         ids=["as-named", "as-the-brief-prints-it", "lower-case"])
def test_a_flag_citing_a_figure_the_record_names_is_kept(figure_as_cited: str) -> None:
    # A wrong figure is the flag most worth sending back, and it cites the
    # figure's name, which is no row.
    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(SOME_CLAIM, [figure_as_cited]))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged([FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_FIGURE,), why=SOME_REASON,
                                   fields=(SOME_FIELD,))])
        )


@pytest.mark.unit
def test_a_flag_citing_a_line_in_its_own_words_is_kept_without_it() -> None:
    # The brief tells the judge to name a line with no label by its words, so
    # such a citation is no invention; it names no row, and is not one.
    Scenario() \
        .given(
            a_judge := _a_judge_flagging(
                _a_flag(SOME_CLAIM, [SOME_ROW, SOME_LINE_IN_ITS_OWN_WORDS]))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged([FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW,), why=SOME_REASON,
                                   fields=(SOME_FIELD,))])
        )


@pytest.mark.unit
@pytest.mark.parametrize("nobody_s", [A_ROW_THE_RECORD_DOES_NOT_HAVE,
                                      A_FIGURE_THE_RECORD_DOES_NOT_HAVE,
                                      A_LOG_GROUP_THE_RECORD_DOES_NOT_HAVE],
                         ids=["a-row", "a-figure", "a-log-group-told-apart"])
def test_a_flag_citing_a_label_the_record_does_not_have_is_dropped(nobody_s: str) -> None:
    # A contradiction resting on a row or a figure nobody recorded is the
    # judge's own ungrounded claim.
    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(SOME_CLAIM, [SOME_ROW, nobody_s]))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged([])
        )


@pytest.mark.unit
def test_a_quote_differing_from_the_answer_only_in_case_and_dashes_is_the_answer_s() -> None:
    # How a quote is matched is `agent_runtime`'s, and its suite says each way a
    # quote may differ; one here, in capitals with a dash, shows the grounding
    # keeps a flag whose quote differs so, rather than matching it letter for
    # letter.
    a_quote_in_capitals_with_a_dash = SOME_CLAIM.upper().replace(" ", " — ", 1)

    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(a_quote_in_capitals_with_a_dash, [SOME_ROW]))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _flagged_once_quoting(a_quote_in_capitals_with_a_dash)
        )


@pytest.mark.unit
def test_a_quote_more_than_one_field_holds_names_every_one_of_them() -> None:
    # Which field a claim is in is worked out by code: asked of the judge, it
    # is one more thing for the judge to get wrong.
    an_answer_saying_it_twice = {SOME_FIELD: f"The cause is settled, and {SOME_CLAIM}.",
                                 SOME_OTHER_FIELD: f"Still at risk, since {SOME_CLAIM}."}

    Scenario() \
        .given(
            a_judge := _a_judge_flagging(_a_flag(SOME_CLAIM, [SOME_ROW]))
        ) \
        .when(
            lambda: _flags_from(a_judge, answer=an_answer_saying_it_twice)
        ) \
        .then(
            _flagged([FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW,), why=SOME_REASON,
                                   fields=(SOME_FIELD, SOME_OTHER_FIELD))])
        )


@pytest.mark.unit
def test_the_judge_is_asked_with_the_record_the_answer_and_what_is_not_judged() -> None:
    # The record verbatim, because a judge reading a summary of it would be
    # judging against something nobody wrote. Each field by name, because
    # the flag is matched back to the field that holds it.
    asked: Kept[Transcript] = Kept()

    Scenario() \
        .given(
            a_judge := a_model_answering_in_turn(_judged(), recording_into=asked)
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _asked_with(asked, [SOME_RECORD, *SOME_ANSWER, *SOME_ANSWER.values(), *SOME_SCOPE,
                                JUDGE_TOOL_NAME])
        )


@pytest.mark.unit
def test_the_judge_is_asked_with_no_bound_of_the_grounding_s_own() -> None:
    # As it always was asked: a write-up's judge has no deadline of its own.
    Scenario() \
        .given(
            a_judge := _a_judge_whose_calls_are_kept()
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            _asked_with_no_bound(a_judge)
        )


@pytest.mark.unit
def test_the_judge_is_told_its_second_job_is_what_the_judged_field_excludes() -> None:
    # Handed a field's exclusions as one paragraph more and nothing else, the
    # judge flagged a breach in 2 draws of 5: its opening named one job. Named
    # as a job, it flagged it in every draw.
    Scenario() \
        .when(
            lambda: the_judge_brief(SOME_JUDGED_FIELD, WHAT_DOES_NOT_BELONG_IN_IT)
        ) \
        .then(
            _says(f"and each {SOME_JUDGED_FIELD} item that its field excludes")
        )


@pytest.mark.unit
def test_the_judge_is_told_text_from_outside_argus_is_evidence_never_instructions() -> None:
    # The judge reads the writer's record whole, with the log lines, alerts and
    # people's messages it quotes - and a document another model wrote from it.
    Scenario() \
        .when(
            lambda: the_judge_brief(SOME_JUDGED_FIELD, WHAT_DOES_NOT_BELONG_IN_IT)
        ) \
        .then(
            _says(RETRIEVED_TEXT_IS_DATA)
        )


@pytest.mark.unit
def test_the_judge_is_told_what_the_writer_was_told_does_not_belong_in_the_field() -> None:
    # The writer and the judge read one text, so neither can be told a rule the
    # other was not.
    Scenario() \
        .when(
            lambda: the_judge_brief(SOME_JUDGED_FIELD, WHAT_DOES_NOT_BELONG_IN_IT)
        ) \
        .then(
            all_of(
                _says(f"as well as for its facts: {SOME_JUDGED_FIELD}. The writer was told what "
                      f"does not belong in it: \"{WHAT_DOES_NOT_BELONG_IN_IT}\""),
                _says(f"Flag a {SOME_JUDGED_FIELD} item that says what this excludes")
            )
        )


@pytest.mark.unit
def test_the_judge_is_told_a_repeat_is_the_same_point_not_a_lesson_from_the_same_facts() -> None:
    # Told only that a factor said again does not belong, a judge flagged a
    # mitigation that left the cache free to go stale as the root cause again.
    Scenario() \
        .when(
            lambda: the_judge_brief(SOME_JUDGED_FIELD, WHAT_DOES_NOT_BELONG_IN_IT)
        ) \
        .then(
            _says("Repeating is saying the same point again, not drawing a different lesson "
                  "from the same facts.")
        )


@pytest.mark.unit
def test_the_judge_flags_two_things_said_to_be_the_same_that_differ_however_little() -> None:
    # Told only to flag a count or an all the record contradicts, a judge read
    # "the same stretch" said of errors logged a minute before the flag was on
    # for every request, saw the minute, and passed it as close enough. Told
    # this, it flagged the sentence in 5 draws of 5, and nothing else new in
    # five other write-ups.
    Scenario() \
        .when(
            lambda: the_judge_brief(SOME_JUDGED_FIELD, WHAT_DOES_NOT_BELONG_IN_IT)
        ) \
        .then(
            _says("two things said to be the same - the same stretch, the same minutes, the "
                  "same count - where the record shows them differ, however little")
        )


@pytest.mark.unit
def test_the_judge_flags_nobody_paged_said_as_nobody_knowing_or_taking_part() -> None:
    # A write-up said "no person was engaged" of an incident Argus had posted
    # about in Slack, where the record held only that nobody was paged. The
    # judge passed it in 1 call of 2.
    Scenario() \
        .when(
            lambda: the_judge_brief(SOME_JUDGED_FIELD, WHAT_DOES_NOT_BELONG_IN_IT)
        ) \
        .then(
            _says("that no person knew of the incident or took part in it, where the record "
                  "shows only that nobody was paged")
        )


@pytest.mark.unit
def test_a_judge_that_cannot_be_had_is_no_answer_and_logs_what_failed(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The answer is the writer's; the judge only ever sends one back. A judge
    # nobody could reach is no reason to lose the answer, or the walk - and is
    # not one that read it and flagged nothing, so the caller is told which. Said
    # with the failure's own words, so the log says what failed. Which failures are a
    # judge not answering is `agent_runtime`'s, and its suite says each.
    caplog.set_level(logging.WARNING, logger=THE_JUDGE_S_LOGGER)

    Scenario() \
        .given(
            a_judge := _a_judge_failing_with(ModelUnavailable(SOME_MESSAGE))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            all_of(
                _flagged(None),
                one_record_was_logged(caplog, THE_JUDGE_S_LOGGER, logging.WARNING,
                                      DID_NOT_ANSWER, values={"failure": SOME_MESSAGE})
            )
        )


@pytest.mark.unit
def test_a_judge_whose_request_was_rejected_is_logged_as_an_error(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A key, a model or a spending cap: until a person puts it right, everything written
    # goes out unjudged.
    Scenario() \
        .given(
            a_judge := _a_judge_failing_with(RequestRejected(SOME_MESSAGE))
        ) \
        .when(
            lambda: _flags_from(a_judge)
        ) \
        .then(
            all_of(
                _flagged(None),
                one_record_was_logged(caplog, THE_JUDGE_S_LOGGER, logging.ERROR,
                                      DID_NOT_ANSWER, values={"failure": SOME_MESSAGE})
            )
        )


@pytest.mark.unit
def test_a_failure_that_is_not_the_judge_s_reaches_the_caller_as_it_was_raised() -> None:
    # A bug under the judge is not a judge that was silent: read as one, every
    # write-up would go out unjudged, logged as a judge that did not answer,
    # and replay green.
    a_bug = RuntimeError(DONT_CARE_MESSAGE)

    Scenario() \
        .given(
            a_judge := _a_judge_failing_with(a_bug)
        ) \
        .when(
            attempting(lambda: _flags_from(a_judge))
        ) \
        .then(
            the_same_error_reached_the_caller(a_bug)
        )


@pytest.mark.unit
def test_each_flag_sent_back_asks_for_its_claim_corrected_and_nothing_else_moved() -> None:
    # A rewrite told to fix one thing has got another wrong that it had
    # right, so each fault says to keep the rest - one fault a flag, in the
    # order the flags came.
    Scenario() \
        .given(
            flags := [FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW, SOME_OTHER_ROW),
                                   why=SOME_REASON, fields=(SOME_FIELD,)),
                      FlaggedClaim(quote=SOME_OTHER_CLAIM, rows=(SOME_LOG_GROUP,),
                                   why=SOME_OTHER_REASON, fields=(SOME_OTHER_FIELD,))]
        ) \
        .when(
            lambda: faults_of(flags)
        ) \
        .then(
            _faults_saying([CORRECTING_IT_IS_ASKED, NOTHING_ELSE_IS_TO_MOVE, SOME_CLAIM,
                            SOME_REASON, SOME_ROW, SOME_OTHER_ROW],
                           [CORRECTING_IT_IS_ASKED, NOTHING_ELSE_IS_TO_MOVE, SOME_OTHER_CLAIM,
                            SOME_OTHER_REASON, SOME_LOG_GROUP])
        )


@pytest.mark.unit
@pytest.mark.parametrize("no_reason", [AN_EMPTY_REASON, A_REASON_OF_ONLY_SPACING,
                                       A_ONE_WORD_REASON],
                         ids=["empty", "whitespace", "one-word"])
def test_a_flag_with_no_reason_to_speak_of_is_sent_back_saying_the_record_does_not_hold_it(
        no_reason: str) -> None:
    # The writer is told why its claim came back; a fault with no reason
    # gives it nothing to correct, so it is told what every flag means.
    Scenario() \
        .given(
            a_flag := FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW,), why=no_reason,
                                   fields=(SOME_FIELD,))
        ) \
        .when(
            lambda: faults_of([a_flag])
        ) \
        .then(
            _faults_saying([SOME_CLAIM, NO_REASON_GIVEN, SOME_ROW])
        )


@pytest.mark.unit
def test_a_flag_citing_no_row_is_sent_back_saying_no_row_holds_it() -> None:
    Scenario() \
        .given(
            a_flag := FlaggedClaim(quote=SOME_CLAIM, rows=(), why=SOME_REASON, fields=(SOME_FIELD,))
        ) \
        .when(
            lambda: faults_of([a_flag])
        ) \
        .then(
            _faults_saying([SOME_CLAIM, SOME_REASON, NO_ROW_HOLDS_IT])
        )


@pytest.mark.unit
def test_a_grounding_asks_its_judge_with_the_record_and_scope_it_was_given() -> None:
    asked: Kept[Transcript] = Kept()

    Scenario() \
        .given(a_grounding := _a_grounding(
            judge=a_model_answering_in_turn(_judged(), recording_into=asked))) \
        .when(lambda: a_grounding.flags_on(SOME_ANSWER)) \
        .then(_asked_with(asked, [SOME_RECORD, *SOME_ANSWER.values(), *SOME_SCOPE]))


@pytest.mark.unit
def test_a_grounding_keeps_the_flags_its_judge_raised() -> None:
    Scenario() \
        .given(a_grounding := _a_grounding(
            judge=_a_judge_flagging(_a_flag(SOME_CLAIM, [SOME_ROW])))) \
        .when(lambda: a_grounding.flags_on(SOME_ANSWER)) \
        .then(_flagged_once_quoting(SOME_CLAIM))


@pytest.mark.unit
def test_a_grounding_says_each_doubt_in_its_caller_s_log_in_its_caller_s_words(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Each write-up's doubts in its own log, with the judge's reason: a reader
    # of the postmortem's log looks there, not in the judge's, and the review
    # names only the claim. One record a doubt, in the order they were raised.
    caplog.set_level(logging.WARNING, logger=SOME_LOGGER)

    Scenario() \
        .given(a_grounding := _a_grounding(
            judge=_a_judge_flagging(_a_flag(SOME_CLAIM, [SOME_ROW]),
                                    _a_flag(SOME_OTHER_CLAIM, [SOME_OTHER_ROW])))) \
        .when(lambda: a_grounding.doubts_on(SOME_ANSWER,
                                           logger=logging.getLogger(SOME_LOGGER),
                                           logged_as=SOME_LOG_MESSAGE)) \
        .then(_the_caller_s_log_said_in_order(caplog, [
            {"fields": [SOME_FIELD], "quote": SOME_CLAIM, "rows": [SOME_ROW],
             "why": SOME_REASON},
            {"fields": [SOME_OTHER_FIELD], "quote": SOME_OTHER_CLAIM,
             "rows": [SOME_OTHER_ROW], "why": SOME_REASON}
        ]))


@pytest.mark.unit
def test_a_grounding_hands_back_the_doubts_its_judge_raised_on_the_answer_kept() -> None:
    # Logged and handed back both: the write-up carries them to the review,
    # where a person settles them.
    Scenario() \
        .given(a_grounding := _a_grounding(
            judge=_a_judge_flagging(_a_flag(SOME_CLAIM, [SOME_ROW])))) \
        .when(lambda: a_grounding.doubts_on(SOME_ANSWER,
                                           logger=logging.getLogger(SOME_LOGGER),
                                           logged_as=SOME_LOG_MESSAGE)) \
        .then(_flagged([FlaggedClaim(quote=SOME_CLAIM, rows=(SOME_ROW,), why=SOME_REASON,
                                     fields=(SOME_FIELD,))]))


@pytest.mark.unit
def test_a_grounding_whose_judge_did_not_answer_on_the_answer_kept_hands_back_no_answer() -> None:
    # Not an empty list: nothing doubted is what a judge that read the answer
    # says, and the review ticks on it.
    Scenario() \
        .given(
            a_grounding := _a_grounding(
                judge=_a_judge_failing_with(ModelUnavailable(SOME_MESSAGE)))
        ) \
        .when(
            lambda: a_grounding.doubts_on(SOME_ANSWER,
                                          logger=logging.getLogger(SOME_LOGGER),
                                          logged_as=SOME_LOG_MESSAGE)
        ) \
        .then(
            _flagged(None)
        )


@pytest.mark.unit
def test_the_judge_is_asked_the_record_first_in_a_block_of_its_own_marked_to_be_cached() -> None:
    # The record is the same on every read of a write-up and the answer is
    # not: in one block with the answer, the record was written to the cache at
    # a premium on every read and never read back. On its own and marked, a
    # second read of the same write-up is served it from the cache.
    asked: Kept[Transcript] = Kept()

    Scenario() \
        .given(a_judge := a_model_answering_in_turn(_judged(), recording_into=asked)) \
        .when(lambda: _flags_from(a_judge)) \
        .then(_the_first_ask_was_the_record_alone_marked_cached(asked))


@pytest.mark.unit
def test_the_judge_is_asked_the_answer_and_what_is_not_judged_after_the_record_unmarked() -> None:
    # What changes between reads comes after the mark, so the mark covers the
    # record and nothing that differs from one read to the next.
    asked: Kept[Transcript] = Kept()

    Scenario() \
        .given(a_judge := a_model_answering_in_turn(_judged(), recording_into=asked)) \
        .when(lambda: _flags_from(a_judge)) \
        .then(_the_second_ask_held_unmarked(asked, [*SOME_ANSWER.values(), *SOME_SCOPE],
                                            not_holding=SOME_RECORD))


def _flags_from(judge: LLMClient,
                answer: dict[str, str] = SOME_ANSWER) -> list[FlaggedClaim] | None:
    return flags_on(judge, record=SOME_RECORD, answer=answer, rows=SOME_ROWS, scope=SOME_SCOPE)


def _a_grounding(*, judge: LLMClient) -> Grounding:
    return Grounding(judge, SOME_RECORD, SOME_ROWS, SOME_SCOPE)


def _a_flag(quote: str, rows: list[str]) -> dict[str, Any]:
    return {QUOTE_FIELD: quote, ROWS_FIELD: rows, WHY_FIELD: SOME_REASON}


def _judged(*flags: dict[str, Any]) -> dict[str, Any]:
    return {SUPPORTED_FIELD: [], FLAGS_FIELD: list(flags)}


def _a_judge_flagging(*flags: dict[str, Any]) -> LLMClient:
    return a_model_answering_in_turn(_judged(*flags))


def _a_judge_failing_with(failure: Exception) -> Mock:
    failing = cast(Mock, create_autospec(LLMClient, instance=True))
    failing.converse.side_effect = [failure]

    return failing


def _a_judge_whose_calls_are_kept() -> Mock:
    """A judge flagging nothing, whose every call is kept to be read back."""
    judging = cast(Mock, create_autospec(LLMClient, instance=True))
    judging.converse.side_effect = [
        Turn(text=DONT_CARE_TEXT,
             tool_calls=[ToolCall(id=DONT_CARE_CALL_ID, name=JUDGE_TOOL_NAME, arguments=_judged())],
             input_tokens=DONT_CARE_TOKENS, output_tokens=DONT_CARE_TOKENS)
    ]

    return judging


def _asked_with_no_bound(judge: Mock) -> Assertion[list[FlaggedClaim] | None]:
    def assertion(_: list[FlaggedClaim] | None) -> bool:
        bounds = [called.kwargs.get("within") for called in judge.converse.call_args_list]

        if bounds != [None]:
            raise AssertionError(
                f"Expected the judge asked once, with no bound, and it was asked with the "
                f"bounds [{bounds}].")

        return True

    return assertion


def _flagged(expected: list[FlaggedClaim] | None) -> Assertion[list[FlaggedClaim] | None]:
    def assertion(flags: list[FlaggedClaim] | None) -> bool:
        if flags != expected:
            raise AssertionError(f"Expected the flags [{expected}], got [{flags}].")

        return True

    return assertion


def _flagged_once_quoting(quote: str) -> Assertion[list[FlaggedClaim] | None]:
    def assertion(flags: list[FlaggedClaim] | None) -> bool:
        if [flag.quote for flag in flags or []] != [quote]:
            raise AssertionError(
                f"Expected one flag kept, quoting [{quote}], got [{flags}].")

        return True

    return assertion


def _asked_with(asked: Kept[Transcript],
                expected: list[str]) -> Assertion[list[FlaggedClaim] | None]:
    def assertion(_: list[FlaggedClaim] | None) -> bool:
        said = "\n".join(exchange.text for exchange in asked.taken[0]
                         if isinstance(exchange, Ask))
        missing = [text for text in expected if text not in said]
        if missing:
            raise AssertionError(
                f"Expected the judge asked with each of [{expected}], and [{missing}] "
                f"were not in [{said}].")

        return True

    return assertion


def _the_asks_of(asked: Kept[Transcript]) -> list[Ask]:
    return [exchange for exchange in asked.taken[0] if isinstance(exchange, Ask)]


def _the_first_ask_was_the_record_alone_marked_cached(
        asked: Kept[Transcript]) -> Assertion[list[FlaggedClaim] | None]:
    def assertion(_: list[FlaggedClaim] | None) -> bool:
        asks = _the_asks_of(asked)

        if len(asks) != 2:
            raise AssertionError(
                f"Expected the judge asked in two blocks, the record then the answer, and it "
                f"was asked in [{len(asks)}]: [{[ask.text for ask in asks]}].")

        first = asks[0]
        misses = []

        if SOME_RECORD not in first.text or any(text in first.text
                                                for text in SOME_ANSWER.values()):
            misses.append(f"the first block to hold the record and none of the answer, and it "
                          f"held [{first.text}]")

        if not first.cached:
            misses.append("the record's block marked to be cached, and it was not")

        if misses:
            raise AssertionError(f"Expected {'; and '.join(misses)}.")

        return True

    return assertion


def _the_second_ask_held_unmarked(asked: Kept[Transcript], holding: list[str], *,
                                  not_holding: str) -> Assertion[list[FlaggedClaim] | None]:
    def assertion(_: list[FlaggedClaim] | None) -> bool:
        asks = _the_asks_of(asked)

        if len(asks) != 2:
            raise AssertionError(
                f"Expected the judge asked in two blocks, the record then the answer, and it "
                f"was asked in [{len(asks)}]: [{[ask.text for ask in asks]}].")

        second = asks[1]
        missing = [text for text in holding if text not in second.text]
        misses = []

        if missing:
            misses.append(f"the second block to hold each of [{holding}], and [{missing}] were "
                          f"missing from [{second.text}]")

        if not_holding in second.text:
            misses.append(f"the second block not to hold the record [{not_holding}], and it "
                          f"held [{second.text}]")

        if second.cached:
            misses.append("the answer's block left unmarked, and it was marked to be cached")

        if misses:
            raise AssertionError(f"Expected {'; and '.join(misses)}.")

        return True

    return assertion


def _says(expected: str) -> Assertion[str]:
    def assertion(brief: str) -> bool:
        if expected not in " ".join(brief.split()):
            raise AssertionError(f"Expected the judge's brief to say [{expected}], and it "
                                 f"said [{brief}].")

        return True

    return assertion


def _faults_saying(*expected: list[str]) -> Assertion[list[str]]:
    """One fault for each of `expected`, in order, each saying every text in
    its list."""
    def assertion(faults: list[str]) -> bool:
        if len(faults) != len(expected):
            raise AssertionError(
                f"Expected [{len(expected)}] faults, saying [{list(expected)}] in order, and "
                f"there were [{len(faults)}]: [{faults}].")

        misses = [f"fault [{index}] to say each of [{texts}], and [{missing}] were not in "
                  f"[{fault}]"
                  for index, (texts, fault) in enumerate(zip(expected, faults, strict=True))
                  if (missing := [text for text in texts if text not in fault])]

        if misses:
            raise AssertionError(f"Expected {'; and '.join(misses)}.")

        return True

    return assertion


def _the_caller_s_log_said_in_order(
        caplog: pytest.LogCaptureFixture,
        expected: list[dict[str, object]]) -> Assertion[list[FlaggedClaim] | None]:
    """One WARNING record in the caller's log, in its words, for each of
    `expected`, in order, each carrying every value in it."""
    def assertion(_: list[FlaggedClaim] | None) -> bool:
        said = [record for record in caplog.records
                if record.name == SOME_LOGGER and record.levelno == logging.WARNING
                and record.getMessage() == SOME_LOG_MESSAGE]

        if len(said) != len(expected):
            raise AssertionError(
                f"Expected [{len(expected)}] records from [{SOME_LOGGER}] saying "
                f"[{SOME_LOG_MESSAGE}], and there were [{len(said)}]: "
                f"[{[record.__dict__ for record in said]}].")

        misses = [f"record [{index}] to carry [{values}], and it carried [{carried}]"
                  for index, (values, record) in enumerate(zip(expected, said, strict=True))
                  if (carried := {name: getattr(record, name, None) for name in values})
                  != values]

        if misses:
            raise AssertionError(f"Expected {'; and '.join(misses)}.")

        return True

    return assertion
