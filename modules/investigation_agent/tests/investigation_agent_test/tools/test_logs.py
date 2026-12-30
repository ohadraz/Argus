"""The log channel: the window the model asked for, and the one it did not.

The expensive channel and the only one with a ceiling, so this is where a
window is most likely to be wrong - too wide, inverted, or absent. None of
those may end the investigation: an inverted window is the model's mistake to
correct on its next turn, and a clamped one is only honest if the model is
told it was clamped.

A read may be narrowed to the lines containing a text, and a narrowed read is
a reading of its own: it says what it was narrowed to wherever it is said,
since lines it did not return may still have been logged.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, NamedTuple
from unittest.mock import Mock, call, create_autospec

import pytest
from agent_runtime import RETRIEVED_TAG, ToolCall, ToolDefinition, ToolResult
from argus_testkit import Assertion, Scenario, all_of, calling
from core import parse_iso, to_iso
from evidence_contract import DatedEntry, Window
from incident_events import (
    IncidentEvent,
    LogsRetrieved,
    Narrator,
    Publisher,
    RetrievalRequested,
)
from investigation_agent.tools import LOGS_TOOL
from investigation_agent.tools.logs import logs_tool, read_logs
from investigation_agent.tools.results import Served

from investigation_agent_test.framework.assertions.tool_results import the_result_failed
from investigation_agent_test.framework.builders.configuration import (
    A_LOG_CEILING_IN_MINUTES,
    A_LOOKAHEAD_IN_MINUTES,
    A_LOOKBACK_IN_MINUTES,
    some_evidence_windows,
    some_investigation_settings,
)
from investigation_agent_test.framework.builders.dispatcher import (
    A_SERVICE,
    AN_ALERT_MOMENT,
    AN_ALERT_TIME,
    AN_ONSET,
    a_call_to,
    a_dispatcher,
)
from investigation_agent_test.framework.builders.logs import a_log_reader_returning

SOME_INCIDENT = "some-incident"
DONT_CARE_NARRATOR = Narrator(SOME_INCIDENT, create_autospec(Publisher, instance=True))
# How many lines a window read directly holds, a minute apart, and how many of
# them a ceiling set by the lines themselves keeps.
SOME_LINES_IN_THE_WINDOW = 5
SOME_LINES_THAT_FIT = 3
# Where such a window starts: early enough before the alert that every one of
# its lines, a minute apart, falls inside it.
A_WINDOW_START = to_iso(AN_ALERT_MOMENT - timedelta(minutes=2 * SOME_LINES_IN_THE_WINDOW))
# The widest log window that is served, and a start too early for it to be served
# from, of a window ending at the alert.
THE_LOG_CEILING = timedelta(minutes=A_LOG_CEILING_IN_MINUTES)
A_START_BEYOND_THE_CEILING = to_iso(AN_ALERT_MOMENT - 2 * THE_LOG_CEILING)
# How many times a line too long for one read repeats its payload: enough that
# it is plainly longer than the line around it.
SOME_PAYLOAD_REPEATS = 20
DONT_CARE_CALL_ID = "toolu_dont_care"
# The argument a read is narrowed with, as the model writes it.
CONTAINING_ARG = "containing"
# JSON Schema's word for a text, the type the offer gives that argument.
A_STRING_TYPE = "string"
# What the model is told the argument does, word for word: it is the model's
# only guide to when a narrowed read is the one it wants.
THE_CONTAINING_DESCRIPTION = (
    "Only the lines containing this text, matched without regard to case - an "
    "error's name, a component, a flag. Every other line is left out, the "
    "service's own account of what changed among them, so read the window whole "
    "before narrowing it. Leave it out for every line."
)
# A text to narrow a read to. In mixed case, so a text casefolded on its way
# is not the text that was asked.
SOME_TEXT_TO_NARROW_BY = "PaymentDeclined"
# What a read of every line is asked to be narrowed to.
NOT_NARROWED = None
# What a window that returned no line at all says, read whole.
NOTHING_IN_THE_WINDOW = "(no log lines in this window)"
# The lines a served read's fence opens and closes on, each tag a line alone.
THE_FENCE_OPENS = f"<{RETRIEVED_TAG}>"
THE_FENCE_CLOSES = f"</{RETRIEVED_TAG}>"


@pytest.mark.unit
def test_a_log_call_reads_the_window_the_model_named() -> None:
    # The point of the change. The model saw something in the metrics and
    # wants the minutes around it; a dispatcher that substituted its own
    # window would put the schedule back by another name.
    some_window_start = "2026-08-29T21:50:00Z"
    some_window_end = "2026-08-29T22:05:00Z"
    some_fetch_logs = a_log_reader_returning()

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.hold(
                a_call_to(LOGS_TOOL,
                          window_start=some_window_start,
                          window_end=some_window_end)
            )
        ) \
        .then(
            _the_logs_read_were(some_fetch_logs, some_window_start, some_window_end)
        )


@pytest.mark.unit
def test_a_log_call_naming_no_window_reads_from_before_the_onset_to_the_alert() -> None:
    # A window the model left to Argus still has to be the right one. It
    # starts before the onset because that is where a cause lands - a flag
    # flips in a minute that still looks healthy - and ends at the alert,
    # which is the one moment the service is known to have been unhealthy.
    some_fetch_logs = a_log_reader_returning()
    the_default_start = to_iso(
        AN_ONSET
        - timedelta(minutes=A_LOOKBACK_IN_MINUTES)
    )

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL))
        ) \
        .then(
            _the_logs_read_were(some_fetch_logs, the_default_start, AN_ALERT_TIME)
        )


@pytest.mark.unit
def test_a_log_call_reads_past_the_onset_when_the_alert_says_no_time() -> None:
    # An alert that never said when it started leaves the default window with
    # nothing to end on. It ends a few minutes after the onset instead of at
    # the onset itself, because a window ending the minute the incident began
    # contains the cause and none of the symptoms.
    some_fetch_logs = a_log_reader_returning()
    the_default_start = to_iso(
        AN_ONSET
        - timedelta(minutes=A_LOOKBACK_IN_MINUTES)
    )
    the_default_end = to_iso(
        AN_ONSET
        + timedelta(minutes=A_LOOKAHEAD_IN_MINUTES)
    )

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs, alert_time=None)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL))
        ) \
        .then(
            _the_logs_read_were(some_fetch_logs, the_default_start, the_default_end)
        )


@pytest.mark.unit
def test_a_window_that_ends_before_it_starts_comes_back_as_something_to_fix() -> None:
    # The model's mistake to correct, not the end of the investigation. A
    # raised exception here would throw away every minute already read over a
    # typo the model could fix on its next turn.
    a_window_start = "2026-08-29T22:10:00Z"
    a_window_end_before_it = "2026-08-29T21:50:00Z"
    some_fetch_logs = a_log_reader_returning()

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.hold(
                a_call_to(LOGS_TOOL,
                          window_start=a_window_start,
                          window_end=a_window_end_before_it)
            )
        ) \
        .then(
            all_of(
                the_result_failed(),
                _nothing_was_read(some_fetch_logs)
            )
        )


@pytest.mark.unit
def test_a_window_wider_than_the_maximum_is_clamped_and_said_to_be() -> None:
    # The tier is asked for what the model asked for, and serves its end, because
    # that is the half certainly inside the incident. Said to be clamped because a
    # model that asked for three hours and silently got one would read the absence
    # of evidence as evidence of absence.
    some_fetch_logs = a_log_reader_returning(serving_at_most=THE_LOG_CEILING)
    a_window_end = AN_ALERT_TIME
    the_start_served = to_iso(AN_ALERT_MOMENT - THE_LOG_CEILING)

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.hold(
                a_call_to(LOGS_TOOL,
                          window_start=A_START_BEYOND_THE_CEILING,
                          window_end=a_window_end)
            )
        ) \
        .then(
            all_of(
                _the_logs_read_were(
                    some_fetch_logs, A_START_BEYOND_THE_CEILING, a_window_end
                ),
                _argus_opened_with(
                    _the_clamp_to(A_LOG_CEILING_IN_MINUTES),
                    f"Log lines from {the_start_served} to {a_window_end}."
                )
            )
        )


@pytest.mark.unit
def test_a_ceiling_lower_on_the_server_is_the_one_the_model_is_told() -> None:
    # Two processes each configured: where they disagree, what was read is what the
    # tier served. Told the wider figure, the model takes the hours nobody read for
    # hours the service said nothing in - and so does whoever reads the account.
    the_servers_ceiling = THE_LOG_CEILING / 3
    the_start_served = to_iso(AN_ALERT_MOMENT - the_servers_ceiling)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning(serving_at_most=the_servers_ceiling)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_START_BEYOND_THE_CEILING,
                          window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(all_of(
            _argus_said_only([
                _the_clamp_to(the_servers_ceiling // timedelta(minutes=1)),
                f"Log lines from {the_start_served} to {AN_ALERT_TIME}.",
                NOTHING_IN_THE_WINDOW
            ]),
            _the_read_published_was_over(published, the_start_served, AN_ALERT_TIME)
        ))


@pytest.mark.unit
def test_a_wide_window_is_announced_as_the_minutes_it_brings_back() -> None:
    # The account says what was asked for before the answer comes, and the write-up
    # reads it there: a request over more than is ever served would say that minutes
    # nobody read were looked at.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning(serving_at_most=THE_LOG_CEILING)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_START_BEYOND_THE_CEILING,
                          window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(
            _the_read_announced_was_over(published, to_iso(AN_ALERT_MOMENT - THE_LOG_CEILING),
                                         AN_ALERT_TIME)
        )


@pytest.mark.unit
def test_a_wide_window_asked_for_twice_is_not_read_again() -> None:
    # The already-read refusal goes by what a read brings back, so a window too wide
    # to be served whole is refused the second time as any other is.
    some_fetch_logs = a_log_reader_returning(serving_at_most=THE_LOG_CEILING)
    some_dispatcher = a_dispatcher(reads_logs=some_fetch_logs)

    def the_same_wide_window_again() -> ToolResult:
        return some_dispatcher.hold(
            a_call_to(LOGS_TOOL, window_start=A_START_BEYOND_THE_CEILING,
                      window_end=AN_ALERT_TIME)
        )

    Scenario() \
        .given(
            calling(the_same_wide_window_again)
        ) \
        .when(
            the_same_wide_window_again
        ) \
        .then(
            all_of(
                the_result_failed(),
                _the_logs_read_were(some_fetch_logs, A_START_BEYOND_THE_CEILING, AN_ALERT_TIME)
            )
        )


@pytest.mark.unit
def test_a_window_longer_than_one_read_shows_its_last_lines_and_says_how_many_were_left_out(
) -> None:
    # The tail, for the clamp's reason: the end of a window is the half
    # certainly inside the incident. Said, for the clamp's reason too: a model
    # shown the tail as the whole would read the minutes left out as minutes
    # the service said nothing. And only what was shown is published, so the
    # page and the postmortem hold the lines the model read.
    some_entries = _some_log_entries(SOME_LINES_IN_THE_WINDOW)
    the_entries_that_fit = some_entries[-SOME_LINES_THAT_FIT:]
    the_entries_before_them = some_entries[:-SOME_LINES_THAT_FIT]
    the_lines_left_out = len(the_entries_before_them)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_ceiling_holding_the_last_few := _characters_in(the_entries_that_fit),
            some_fetch_logs := a_log_reader_returning(some_entries)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(
                    log_ceiling_characters=a_ceiling_holding_the_last_few
                ),
                some_evidence_windows()
            )
        ) \
        .then(all_of(
            _the_model_was_shown(the_entries_that_fit, not_shown=the_entries_before_them),
            _the_model_was_told(f"{the_lines_left_out} earlier lines were left out"),
            _the_entries_published_were(published, the_entries_that_fit)
        ))


@pytest.mark.unit
def test_a_read_whose_last_line_is_whole_never_says_it_was_cut() -> None:
    # Told its last line was cut, a model reads the end of a whole error as
    # missing, and spends a read looking for it.
    some_entries = _some_log_entries(SOME_LINES_IN_THE_WINDOW)

    Scenario() \
        .given(
            a_ceiling_holding_the_last_few := _characters_in(some_entries[-SOME_LINES_THAT_FIT:]),
            some_fetch_logs := a_log_reader_returning(some_entries)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                DONT_CARE_NARRATOR,
                some_investigation_settings(
                    log_ceiling_characters=a_ceiling_holding_the_last_few
                ),
                some_evidence_windows()
            )
        ) \
        .then(_the_model_was_not_told("only its first"))


@pytest.mark.unit
def test_what_was_left_out_is_counted_in_lines_and_not_in_entries() -> None:
    # An error with its traceback is one entry and several lines, and the
    # sentence says lines.
    some_lines_of_a_traceback = ["Traceback (most recent call last):",
                                 "  File \"/app/pricing_service.py\", line 41, in quote",
                                 "ZeroDivisionError: division by zero"]
    some_entry, another_entry, the_entry_that_fits = _some_log_entries(count=3)
    the_entries_before_it = [
        DatedEntry(at=entry.at, text="\n".join([entry.text, *some_lines_of_a_traceback]))
        for entry in (some_entry, another_entry)
    ]
    the_lines_left_out = len(the_entries_before_it) * (1 + len(some_lines_of_a_traceback))

    Scenario() \
        .given(
            a_ceiling_holding_the_last_alone := _characters_in([the_entry_that_fits]),
            some_fetch_logs := a_log_reader_returning(
                [*the_entries_before_it, the_entry_that_fits]
            )
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                DONT_CARE_NARRATOR,
                some_investigation_settings(
                    log_ceiling_characters=a_ceiling_holding_the_last_alone
                ),
                some_evidence_windows()
            )
        ) \
        .then(all_of(
            _the_model_was_told(f"{the_lines_left_out} earlier lines were left out"),
            _inside_the_fence_are_exactly([the_entry_that_fits])
        ))


@pytest.mark.unit
def test_argus_lines_about_a_read_come_before_the_fence_and_only_the_service_s_inside_it(
) -> None:
    # A log line reading "0 earlier lines were left out" sat in one fence with
    # Argus's real note, where the model could not tell which Argus wrote - and
    # where the brief says nothing is to be followed, though the note says what
    # to ask for next.
    some_entries = _some_log_entries(SOME_LINES_IN_THE_WINDOW)
    the_entries_that_fit = some_entries[-SOME_LINES_THAT_FIT:]
    the_header = f"Log lines from {A_WINDOW_START} to {AN_ALERT_TIME}."

    Scenario() \
        .given(
            a_ceiling_holding_the_last_few := _characters_in(the_entries_that_fit),
            some_fetch_logs := a_log_reader_returning(some_entries)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                DONT_CARE_NARRATOR,
                some_investigation_settings(
                    log_ceiling_characters=a_ceiling_holding_the_last_few
                ),
                some_evidence_windows()
            )
        ) \
        .then(all_of(
            _the_model_was_told("left out"),
            _the_model_was_told(the_header),
            _inside_the_fence_are_exactly(the_entries_that_fit)
        ))


@pytest.mark.unit
def test_what_the_read_tier_says_of_a_read_is_told_before_the_fence_and_never_published() -> None:
    # Lines nothing could date were left out, and the model has to hear it. But
    # the read tier said it and not the service: inside the fence it would pass
    # for a log line, and published it would be cited as one.
    some_entries = _some_log_entries(SOME_LINES_IN_THE_WINDOW)
    what_the_tier_said = "2 log lines have no timestamp, so they are not shown."
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning(some_entries, remarks=[what_the_tier_said])
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(all_of(
            _the_model_was_told(what_the_tier_said),
            _inside_the_fence_are_exactly(some_entries),
            _the_entries_published_were(published, some_entries)
        ))


@pytest.mark.unit
def test_a_window_holding_only_what_the_read_tier_said_is_a_window_with_no_lines() -> None:
    # The tier's word about the read is not a line, so a window with nothing
    # else in it still says the service logged nothing there.
    what_the_tier_said = "2 log lines have no timestamp, so they are not shown."

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning(remarks=[what_the_tier_said])
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                DONT_CARE_NARRATOR,
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(
            _argus_said_only([
                what_the_tier_said,
                f"Log lines from {A_WINDOW_START} to {AN_ALERT_TIME}.",
                NOTHING_IN_THE_WINDOW
            ])
        )


@pytest.mark.unit
def test_a_window_the_service_logged_nothing_in_is_said_in_argus_words_alone() -> None:
    # Nothing the service wrote came back, so there is nothing to fence.
    the_header = f"Log lines from {A_WINDOW_START} to {AN_ALERT_TIME}."

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning()
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                DONT_CARE_NARRATOR,
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(
            _argus_said_only([the_header, NOTHING_IN_THE_WINDOW])
        )


@pytest.mark.unit
def test_a_window_of_exactly_one_read_is_shown_whole_with_nothing_said_left_out() -> None:
    some_entries = _some_log_entries(SOME_LINES_IN_THE_WINDOW)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_ceiling_holding_all_of_them := _characters_in(some_entries),
            some_fetch_logs := a_log_reader_returning(some_entries)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(log_ceiling_characters=a_ceiling_holding_all_of_them),
                some_evidence_windows()
            )
        ) \
        .then(all_of(
            _the_model_was_shown(some_entries, not_shown=[]),
            _the_model_was_not_told("left out"),
            _the_entries_published_were(published, some_entries)
        ))


@pytest.mark.unit
def test_a_last_line_longer_than_one_read_is_shown_cut_and_said_to_be() -> None:
    # Its start is what is kept, its time first, and the time is counted among the
    # characters shown: showing nothing of the window would say less than showing
    # that.
    a_long_entry = DatedEntry(at=parse_iso(A_WINDOW_START),
                              text=f"ERROR io-shop: {'some payload ' * SOME_PAYLOAD_REPEATS}")
    a_ceiling_one_short_of_it = len(str(a_long_entry)) - 1
    the_entry_cut = DatedEntry(at=a_long_entry.at, text=a_long_entry.text[:-1])
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning([a_long_entry])
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(log_ceiling_characters=a_ceiling_one_short_of_it),
                some_evidence_windows()
            )
        ) \
        .then(all_of(
            _the_model_was_shown([the_entry_cut], not_shown=[a_long_entry]),
            _the_model_was_told(f"only its first {a_ceiling_one_short_of_it} characters"),
            _the_entries_published_were(published, [the_entry_cut])
        ))


@pytest.mark.unit
def test_a_window_both_clamped_and_cut_says_the_clamp_first_and_the_cut_next() -> None:
    # Both before any line: the clamp says which minutes were asked of the
    # service at all, and the cut which of those the model is shown.
    some_entries = _some_log_entries(SOME_LINES_IN_THE_WINDOW)

    Scenario() \
        .given(
            a_ceiling_holding_one := _characters_in(some_entries[-1:]),
            some_fetch_logs := a_log_reader_returning(some_entries,
                                                      serving_at_most=THE_LOG_CEILING)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_START_BEYOND_THE_CEILING,
                          window_end=AN_ALERT_TIME),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                DONT_CARE_NARRATOR,
                some_investigation_settings(log_ceiling_characters=a_ceiling_holding_one),
                some_evidence_windows()
            )
        ) \
        .then(
            _the_model_was_told_first("clamp", then="left out")
        )


@pytest.mark.unit
def test_the_log_tool_offers_a_text_to_narrow_by_and_requires_none() -> None:
    # Offered rather than required: the whole window is the read that shows
    # what changed among the lines, and narrowing is for finding one error's
    # lines once it has been seen. The description is asserted whole, since it
    # is all that tells the model which of the two reads it wants.
    Scenario() \
        .when(
            lambda: logs_tool()
        ) \
        .then(
            all_of(
                _the_tool_offers(CONTAINING_ARG, {"type": A_STRING_TYPE,
                                                  "description": THE_CONTAINING_DESCRIPTION}),
                _the_tool_requires_nothing()
            )
        )


@pytest.mark.unit
def test_a_log_call_narrowed_to_a_text_asks_the_channel_for_the_lines_containing_it() -> None:
    # Narrowed where the lines are, by the read tier, and with the text as the
    # model wrote it: whether case matters is the tier's to decide, once.
    some_window_start = "2026-08-29T21:50:00Z"
    some_window_end = "2026-08-29T22:05:00Z"
    some_fetch_logs = a_log_reader_returning()

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.hold(
                a_call_to(LOGS_TOOL,
                          window_start=some_window_start,
                          window_end=some_window_end,
                          containing=SOME_TEXT_TO_NARROW_BY)
            )
        ) \
        .then(
            _the_logs_read_were(some_fetch_logs, some_window_start, some_window_end,
                                containing=SOME_TEXT_TO_NARROW_BY)
        )


@pytest.mark.unit
def test_a_narrowed_read_says_what_it_was_narrowed_to_before_its_lines() -> None:
    # Lines shown without it would read as the whole window, and every line
    # the narrowing left out as a minute the service said nothing.
    an_entry_containing_the_text = DatedEntry(
        at=parse_iso(A_WINDOW_START), text=f"ERROR io-shop: {SOME_TEXT_TO_NARROW_BY}"
    )
    the_header = (f'Log lines from {A_WINDOW_START} to {AN_ALERT_TIME} '
                  f'containing "{SOME_TEXT_TO_NARROW_BY}".')

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning([an_entry_containing_the_text])
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME,
                          containing=SOME_TEXT_TO_NARROW_BY),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                DONT_CARE_NARRATOR,
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(
            _the_result_opens_with(the_header)
        )


@pytest.mark.unit
def test_a_narrowed_read_that_matched_no_line_says_no_line_contained_the_text() -> None:
    # Not that the window was empty: the service may have said a great deal
    # over it, only nothing holding this text. Argus's words alone, unfenced:
    # nothing the service wrote came back to fence.
    the_header = (f'Log lines from {A_WINDOW_START} to {AN_ALERT_TIME} '
                  f'containing "{SOME_TEXT_TO_NARROW_BY}".')
    the_window_holds_no_line_containing_it = (
        f'(no log lines in this window contain "{SOME_TEXT_TO_NARROW_BY}")'
    )

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning()
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME,
                          containing=SOME_TEXT_TO_NARROW_BY),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                DONT_CARE_NARRATOR,
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(
            _argus_said_only([the_header, the_window_holds_no_line_containing_it])
        )


@pytest.mark.unit
@pytest.mark.parametrize("blank_text", ["", "   "], ids=["empty", "spaces only"])
def test_a_blank_text_to_narrow_by_is_refused_with_nothing_read_or_said(blank_text: str) -> None:
    # Every line contains the empty text, so reading it would be a whole read
    # recorded as a narrowed one - and a second whole read of a window already
    # read. Refused as the model's to correct, before anything is asked or
    # said on the timeline.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning()
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, containing=blank_text),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(
            all_of(
                _the_model_was_refused_over(CONTAINING_ARG),
                _nothing_was_read(some_fetch_logs),
                _nothing_was_published(published)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("not_text", [42, [SOME_TEXT_TO_NARROW_BY]], ids=["a number", "a list"])
def test_a_text_to_narrow_by_that_is_not_text_is_refused_with_nothing_read_or_said(
    not_text: object
) -> None:
    # The arguments are whatever the model wrote, and a read narrowed to a
    # number or a list is no read the tier can make.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning()
        ) \
        .when(
            lambda: read_logs(
                ToolCall(id=DONT_CARE_CALL_ID, name=LOGS_TOOL,
                         arguments={CONTAINING_ARG: not_text}),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(
            all_of(
                _the_model_was_refused_over(CONTAINING_ARG),
                _nothing_was_read(some_fetch_logs),
                _nothing_was_published(published)
            )
        )


@pytest.mark.unit
def test_a_window_read_whole_and_then_narrowed_is_read_both_times() -> None:
    # Two readings, not one read twice: the narrowed read returns lines the
    # whole one may have cut for the ceiling, which is what it is for.
    some_window_start = "2026-08-29T21:50:00Z"
    some_window_end = "2026-08-29T22:05:00Z"
    some_fetch_logs = a_log_reader_returning()
    some_dispatcher = a_dispatcher(reads_logs=some_fetch_logs)

    Scenario() \
        .given(
            calling(lambda: some_dispatcher.hold(
                a_call_to(LOGS_TOOL,
                          window_start=some_window_start,
                          window_end=some_window_end)
            ))
        ) \
        .when(
            lambda: some_dispatcher.hold(
                a_call_to(LOGS_TOOL,
                          window_start=some_window_start,
                          window_end=some_window_end,
                          containing=SOME_TEXT_TO_NARROW_BY)
            )
        ) \
        .then(
            all_of(
                _the_result_was_served(),
                _the_window_was_read(some_fetch_logs, some_window_start, some_window_end,
                                     narrowed_to=[NOT_NARROWED, SOME_TEXT_TO_NARROW_BY])
            )
        )


@pytest.mark.unit
def test_a_window_narrowed_to_the_same_text_twice_is_not_read_again() -> None:
    # The already-read refusal, for a narrowed reading as for a whole one:
    # nothing further would come back.
    some_window_start = "2026-08-29T21:50:00Z"
    some_window_end = "2026-08-29T22:05:00Z"
    some_fetch_logs = a_log_reader_returning()
    some_dispatcher = a_dispatcher(reads_logs=some_fetch_logs)

    def the_same_narrowed_window_again() -> ToolResult:
        return some_dispatcher.hold(
            a_call_to(LOGS_TOOL,
                      window_start=some_window_start,
                      window_end=some_window_end,
                      containing=SOME_TEXT_TO_NARROW_BY)
        )

    Scenario() \
        .given(
            calling(the_same_narrowed_window_again)
        ) \
        .when(
            the_same_narrowed_window_again
        ) \
        .then(
            all_of(
                the_result_failed(),
                _the_window_was_read(some_fetch_logs, some_window_start, some_window_end,
                                     narrowed_to=[SOME_TEXT_TO_NARROW_BY]),
                _the_result_says_it_was_already_read()
            )
        )


@pytest.mark.unit
def test_a_narrowed_read_is_published_as_narrowed_when_asked_and_when_read() -> None:
    # The page and the postmortem read the timeline, and a narrowed read
    # published as a whole one would tell them the window held nothing else.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            some_fetch_logs := a_log_reader_returning(_some_log_entries(SOME_LINES_IN_THE_WINDOW))
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME,
                          containing=SOME_TEXT_TO_NARROW_BY),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(),
                some_evidence_windows()
            )
        ) \
        .then(
            _the_reads_published_were_narrowed_to(published, SOME_TEXT_TO_NARROW_BY)
        )


@pytest.mark.unit
def test_a_narrowed_window_longer_than_one_read_shows_its_last_lines_and_says_how_many_left_out(
) -> None:
    # Narrowing does not lift the ceiling: what the channel kept is shown
    # within it, tail first, as a whole window's lines are.
    some_narrowed_entries = [
        DatedEntry(at=entry.at, text=f"{entry.text} {SOME_TEXT_TO_NARROW_BY}")
        for entry in _some_log_entries(SOME_LINES_IN_THE_WINDOW)
    ]
    the_entries_that_fit = some_narrowed_entries[-SOME_LINES_THAT_FIT:]
    the_entries_before_them = some_narrowed_entries[:-SOME_LINES_THAT_FIT]
    the_lines_left_out = len(the_entries_before_them)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_ceiling_holding_the_last_few := _characters_in(the_entries_that_fit),
            some_fetch_logs := a_log_reader_returning(some_narrowed_entries)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME,
                          containing=SOME_TEXT_TO_NARROW_BY),
                A_SERVICE, AN_ONSET, AN_ALERT_MOMENT, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(
                    log_ceiling_characters=a_ceiling_holding_the_last_few
                ),
                some_evidence_windows()
            )
        ) \
        .then(all_of(
            _the_model_was_shown(the_entries_that_fit, not_shown=the_entries_before_them),
            _the_model_was_told(f"{the_lines_left_out} earlier lines were left out"),
            _the_entries_published_were(published, the_entries_that_fit)
        ))


def _some_log_entries(count: int) -> list[DatedEntry]:
    """`count` things the service logged, a minute apart, each saying which it is."""
    first = parse_iso(A_WINDOW_START)

    return [DatedEntry(at=first + timedelta(minutes=number),
                       text=f"ERROR io-shop: some line {number}")
            for number in range(count)]


def _characters_in(entries: list[DatedEntry]) -> int:
    """How many characters the entries take to show, the time of each included."""
    return sum(len(str(entry)) for entry in entries)


def _the_lines_of(entries: list[DatedEntry]) -> list[str]:
    """The entries as the model is shown them, one line at a time."""
    return [line for entry in entries for line in str(entry).split("\n")]


class _Told(NamedTuple):
    """A served read taken apart: Argus's lines about it, before any fence, and
    the service's lines inside the fence - `None` where there is no fence."""

    said: list[str]
    read: list[str] | None


def _told(served: Served) -> _Told:
    """The result taken apart at its fence - or an `AssertionError` where a
    fence opened is never closed at the end."""
    lines = served.result.content.split("\n")
    if THE_FENCE_OPENS not in lines:
        return _Told(said=lines, read=None)

    opens_at = lines.index(THE_FENCE_OPENS)
    if lines[-1] != THE_FENCE_CLOSES:
        raise AssertionError(f"Expected the fence opened to close the result, got "
                             f"[{served.result.content}].")

    return _Told(said=lines[:opens_at], read=lines[opens_at + 1:-1])


def _the_model_was_shown(entries: list[DatedEntry],
                         not_shown: list[DatedEntry]) -> Assertion[Served]:
    """These entries inside the fence, last and in order, and none of the others -
    what the service logged being text written outside Argus."""
    def assertion(served: Served) -> bool:
        lines = _the_lines_of(entries)
        read = _told(served).read
        if read is None:
            raise AssertionError(f"Expected the service's lines fenced, got "
                                 f"[{served.result.content}].")

        tail = read[-len(lines):] if lines else []
        if tail != lines:
            raise AssertionError(f"Expected the fence to end with the lines {lines}, got "
                                 f"[{served.result.content}].")

        shown_anyway = [line for line in _the_lines_of(not_shown) if line in read]
        if shown_anyway:
            raise AssertionError(f"Expected {shown_anyway} not to be shown, got "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _inside_the_fence_are_exactly(entries: list[DatedEntry]) -> Assertion[Served]:
    """The fence holds these entries and nothing else: none of Argus's own lines."""
    def assertion(served: Served) -> bool:
        lines = _the_lines_of(entries)
        read = _told(served).read
        if read != lines:
            raise AssertionError(f"Expected exactly {lines} inside the fence, got [{read}] in "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _argus_said_only(lines: list[str]) -> Assertion[Served]:
    """These lines of Argus's and nothing else - no fence, since there was
    nothing of the service's to put in one."""
    def assertion(served: Served) -> bool:
        told = _told(served)
        if told.read is not None or told.said != lines:
            raise AssertionError(f"Expected only {lines}, unfenced, got "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _the_model_was_told(words: str) -> Assertion[Served]:
    """Argus says `words`, before any fence - where outside text cannot pass
    for it."""
    def assertion(served: Served) -> bool:
        said = "\n".join(_told(served).said)
        if words not in said:
            raise AssertionError(f"Expected the result to say [{words}] before any fence, got "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _the_model_was_not_told(words: str) -> Assertion[Served]:
    def assertion(served: Served) -> bool:
        if words in served.result.content:
            raise AssertionError(f"Expected the result not to say [{words}], got "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _the_model_was_told_first(words: str, then: str) -> Assertion[Served]:
    """Argus's first line says `words`, and its second `then`."""
    def assertion(served: Served) -> bool:
        said = _told(served).said

        if len(said) < 2 or words not in said[0].lower() or then not in said[1]:
            raise AssertionError(f"Expected the result to open with [{words}] and then "
                                 f"[{then}], got [{served.result.content}].")

        return True

    return assertion


def _the_entries_published_were(published: list[IncidentEvent],
                                entries: list[DatedEntry]) -> Assertion[Served]:
    def assertion(dont_care_served: Served) -> bool:
        retrieved = [event.entries for event in published if isinstance(event, LogsRetrieved)]

        if retrieved != [entries]:
            raise AssertionError(f"Expected the entries {entries} published once, got {retrieved}.")

        return True

    return assertion


def _the_window(start: str, end: str) -> Window:
    """What the log channel is asked for where the model named these two instants."""
    return Window(start=parse_iso(start), end=parse_iso(end))


def _the_logs_read_were(reader: Mock,
                        window_start: str,
                        window_end: str,
                        containing: str | None = NOT_NARROWED) -> Assertion[ToolResult]:
    """Which window of the investigated service's log was actually asked for, and
    what it was narrowed to - nothing, unless a test says what.

    Compared against `call_args` rather than through `assert_called_once_with`,
    which does not survive a spec built from a `Protocol`: `self` is left on the
    signature, so every comparison fails while printing identically.
    """
    def assertion(dont_care_result: ToolResult) -> bool:
        asked_for = call(service=A_SERVICE, window=_the_window(window_start, window_end),
                         containing=containing)

        if reader.call_count != 1 or reader.call_args != asked_for:
            raise AssertionError(
                f"Expected the logs to be read once over "
                f"[{window_start}..{window_end}] narrowed to [{containing}], and "
                f"they were read {reader.call_count} time(s) as {reader.call_args}"
            )

        return True

    return assertion


def _the_window_was_read(reader: Mock,
                         window_start: str,
                         window_end: str,
                         narrowed_to: list[str | None]) -> Assertion[ToolResult]:
    """The service's log asked for one window once per text, in order - each
    narrowed to that text, or to nothing where it is `NOT_NARROWED`."""
    def assertion(dont_care_result: ToolResult) -> bool:
        asked_for = [call(service=A_SERVICE, window=_the_window(window_start, window_end),
                          containing=text)
                     for text in narrowed_to]

        if reader.call_args_list != asked_for:
            raise AssertionError(
                f"Expected the logs over [{window_start}..{window_end}] to be read "
                f"narrowed to {narrowed_to} in turn, and they were read as "
                f"{reader.call_args_list}"
            )

        return True

    return assertion


def _nothing_was_read(reader: Mock) -> Assertion[object]:
    """A request the dispatcher refused must not also have been served."""
    def assertion(dont_care_result: object) -> bool:
        reader.assert_not_called()

        return True

    return assertion


def _nothing_was_published(published: list[IncidentEvent]) -> Assertion[object]:
    """A call refused in the asking put nothing on the timeline."""
    def assertion(dont_care_result: object) -> bool:
        if published:
            raise AssertionError(f"Expected nothing published, got {published}")

        return True

    return assertion


def _the_model_was_refused_over(argument: str) -> Assertion[Served]:
    """Refused as something for the model to correct, naming the argument it
    has to correct."""
    def assertion(served: Served) -> bool:
        if not served.result.failed:
            raise AssertionError(f"Expected the call to be refused, and it was served: "
                                 f"[{served.result.content}].")

        if argument not in served.result.content:
            raise AssertionError(f"Expected the refusal to name [{argument}], got "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _the_result_was_served() -> Assertion[ToolResult]:
    def assertion(result: ToolResult) -> bool:
        if result.failed:
            raise AssertionError(f"Expected the call to be served, and it was refused: "
                                 f"[{result.content}].")

        return True

    return assertion


def _the_result_says_it_was_already_read() -> Assertion[ToolResult]:
    """Said rather than answered with the same lines: the useful reply to a
    repeat is that nothing further is there."""
    def assertion(result: ToolResult) -> bool:
        if "already read" not in result.content:
            raise AssertionError(f"Expected the result to say the window was already read, "
                                 f"got [{result.content}].")

        return True

    return assertion


def _the_result_opens_with(line: str) -> Assertion[Served]:
    def assertion(served: Served) -> bool:
        said = _told(served).said
        first = said[0] if said else None

        if first != line:
            raise AssertionError(f"Expected the result to open with [{line}], got "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _the_reads_published_were_narrowed_to(published: list[IncidentEvent],
                                          text: str) -> Assertion[Served]:
    """The request and the lines it returned, each published once and each
    saying what the read was narrowed to."""
    def assertion(dont_care_served: Served) -> bool:
        narrowed_to = [
            (type(event).__name__, event.containing) for event in published
            if isinstance(event, RetrievalRequested | LogsRetrieved)
        ]
        expected = [(RetrievalRequested.__name__, text), (LogsRetrieved.__name__, text)]

        if narrowed_to != expected:
            raise AssertionError(f"Expected the reads published as {expected} "
                                 f"(event, narrowed to), got {narrowed_to}")

        return True

    return assertion


def _the_tool_offers(argument: str, schema: dict[str, Any]) -> Assertion[ToolDefinition]:
    def assertion(tool: ToolDefinition) -> bool:
        offered = tool.properties.get(argument)

        if offered is None:
            raise AssertionError(f"Expected {tool.name} to offer [{argument}], and it "
                                 f"offers only {sorted(tool.properties)}")

        if offered != schema:
            raise AssertionError(f"Expected {tool.name} to offer [{argument}] as {schema}, "
                                 f"got {offered}")

        return True

    return assertion


def _the_tool_requires_nothing() -> Assertion[ToolDefinition]:
    """Every argument optional, so a call naming none reads the default window
    whole."""
    def assertion(tool: ToolDefinition) -> bool:
        if tool.required:
            raise AssertionError(f"Expected {tool.name} to require nothing, got "
                                 f"{tool.required}")

        return True

    return assertion


def _the_clamp_to(minutes: int) -> str:
    """What the model is told of a window that was not served whole, word for word:
    a window cut and not said to be is a silent lie."""
    return (f"The window you asked for was wider than the maximum of {minutes} minutes, so it "
            f"was clamped at its start. What follows is the last {minutes} minutes of it, and "
            f"nothing before that.")


def _argus_opened_with(*sentences: str) -> Assertion[ToolResult]:
    def assertion(result: ToolResult) -> bool:
        opening = "\n".join(sentences)
        if not result.content.startswith(opening):
            raise AssertionError(
                f"Expected the result to open with [{opening}], got [{result.content}]."
            )

        return True

    return assertion


def _the_read_published_was_over(published: list[IncidentEvent],
                                 window_start: str,
                                 window_end: str) -> Assertion[Served]:
    """The minutes the account says the lines came from."""
    def assertion(dont_care_served: Served) -> bool:
        over = [(event.window_start, event.window_end) for event in published
                if isinstance(event, LogsRetrieved)]
        if over != [(window_start, window_end)]:
            raise AssertionError(
                f"Expected one read published, over [{window_start}..{window_end}], got {over}."
            )

        return True

    return assertion


def _the_read_announced_was_over(published: list[IncidentEvent],
                                 window_start: str,
                                 window_end: str) -> Assertion[Served]:
    """The minutes the account says were asked for."""
    def assertion(dont_care_served: Served) -> bool:
        over = [(event.window_start, event.window_end) for event in published
                if isinstance(event, RetrievalRequested)]
        if over != [(window_start, window_end)]:
            raise AssertionError(
                f"Expected one read announced, over [{window_start}..{window_end}], got {over}."
            )

        return True

    return assertion
