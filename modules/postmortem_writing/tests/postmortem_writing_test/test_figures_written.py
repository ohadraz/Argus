"""An answer with every figure it names written in: every sentence of it, with
what the engine is handed beside its figures.

How one sentence is written in is `grounded_writing`'s, and its suite says each
way. What the postmortem adds is here: every field an answer publishes, what
each figure Argus measured measures, the day the incident began, and the
paragraph said off the page. The table the names are looked up in is
`test_figures.py`'s subject.
"""

from __future__ import annotations

from datetime import date

import pytest
from argus_testkit import Scenario, the_answer_was
from grounded_writing import Figure
from postmortem_contract import ActionItemType, Lessons
from postmortem_writing.answer import (
    SubmittedFactor,
    SubmittedItem,
    SubmittedPostmortem,
    SubmittedStep,
)
from postmortem_writing.estimate import ErrorRates, RuleSeriesLevels
from postmortem_writing.figures import (
    ALERT_RAISED_FIGURE,
    ARGUS_STOPPED_FIGURE,
    BEGAN_FIGURE,
    DURATION_FIGURE,
    HELD_FIGURE,
    figures_of,
    the_evidence_figures,
)
from postmortem_writing.figures_written import (
    a_sentence_written_in,
    a_span_from_the_alert,
    with_figures_written,
    with_figures_written_with_every_day,
)

from postmortem_writing_test.framework.builders import (
    a_measured_incident,
    an_evidence_bundle,
)
from postmortem_writing_test.framework.sections import some_evidence

SOME_AMOUNT = Figure(given="1,297.31", written="1,297.31")

# The day an incident began, where nothing read is an instant it could leave
# unsaid.
DONT_CARE_DAY = date(2026, 9, 2)

# A log group as the model reads it: a setting, a count, a span and the minutes
# it covers.
SOME_EVIDENCE = some_evidence(
    label="Gbac1",
    text="pool exhausted at 20 connections - 29 occurrences in 32 minutes, 15:11–15:42")


@pytest.mark.unit
def test_every_sentence_the_answer_publishes_has_its_figures_written_in() -> None:
    # A figure is named wherever the model writes one, and a field left out
    # here is one that reaches the page saying {A3}.
    Scenario() \
        .given(
            an_answer_naming_it_everywhere := _an_answer_saying_everywhere("short by {A3}")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_it_everywhere, {"A3": SOME_AMOUNT})
        ) \
        .then(
            the_answer_was(_an_answer_saying_everywhere("short by 1,297.31"))
        )


@pytest.mark.unit
def test_a_name_no_figure_was_given_is_left_for_the_check() -> None:
    # Nothing here can know which figure it meant, and a guess written in as
    # the figure is a number nobody measured.
    Scenario() \
        .given(
            an_answer_naming_nothing_given := SubmittedPostmortem(root_cause="short by {A9}")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_nothing_given, {"A3": SOME_AMOUNT})
        ) \
        .then(
            the_answer_was(an_answer_naming_nothing_given)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("working", "written"), [
    ("{back_to_normal - began}", "10 minutes"),
    ("{held / duration}", "3.0 times"),
    ("{errors_while_broken - errors_before}", "32.7 percentage points"),
    ("{series_before - series_at_worst}", "0.8")
], ids=["of-instants", "of-spans", "of-shares", "of-levels"])
def test_a_working_of_figures_argus_measured_is_worked_by_what_each_measures(
        working: str, written: str) -> None:
    # The engine knows no name of the postmortem's: a figure whose kind it was
    # not handed is worked with by nothing, and reaches the page in braces. How
    # each working is written is the engine's, and its suite says each.
    Scenario() \
        .given(
            figures := figures_of(an_evidence_bundle(), a_measured_incident(
                error_rates=ErrorRates(baseline=0.0124, while_broken=0.3386, at_its_worst=0.5,
                                       usual_ceiling=0.02, usual_worst=0.04),
                rule_series=RuleSeriesLevels(baseline=0.92, while_broken=0.41,
                                             at_its_worst=0.12, worse_when="below"))),
            an_answer_naming_it := SubmittedPostmortem(root_cause=f"It was {working}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_it, figures)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause=f"It was {written}."))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("at", "said"), [
    ("2026-09-02T12:00:45Z", f"{{T13.1 - {ALERT_RAISED_FIGURE}}} after the alert was raised"),
    ("2026-09-02T12:00:00Z", f"{{T13.1 - {ALERT_RAISED_FIGURE}}} after the alert was raised"),
    ("2026-09-02T11:58:00Z", f"{{{ALERT_RAISED_FIGURE} - T13.1}} before the alert was raised")
], ids=["after", "at", "before"])
def test_a_span_from_the_alert_is_worked_the_larger_first(at: str, said: str) -> None:
    # A person can write before the alert fires, and a span worked the other
    # way round comes out below nothing.
    Scenario() \
        .when(
            lambda: a_span_from_the_alert("T13.1", {
                ALERT_RAISED_FIGURE: Figure(given="2026-09-02T12:00:00Z", written="dont care"),
                "T13.1": Figure(given=at, written="dont care")})
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
def test_an_instant_worked_out_onto_another_day_than_the_one_it_began_says_its_day() -> None:
    # The page dates the incident once, in its head; an instant on that day is
    # said as a time, and one past midnight says which day it fell on.
    some_figures = {
        BEGAN_FIGURE: Figure(given="2026-09-02T23:50:00Z", written="dont care"),
        DURATION_FIGURE: Figure(given="20 minutes", written="dont care")
    }

    Scenario() \
        .given(
            an_answer_naming_it := SubmittedPostmortem(root_cause="It was {began + duration}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_it, some_figures)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause="It was Sep 03, 00:10 UTC."))
        )


@pytest.mark.unit
def test_an_instant_worked_out_where_nothing_began_is_said_against_the_alert_s_day() -> None:
    # A disproven alarm names no beginning, and its brief is dated from the
    # alert: worked out against no day at all, an instant on the alert's own
    # day would say its date beside figures that say none.
    some_figures = {
        ALERT_RAISED_FIGURE: Figure(given="2026-09-02T12:00:00Z", written="dont care"),
        HELD_FIGURE: Figure(given="30 minutes", written="dont care")
    }

    Scenario() \
        .given(
            an_answer_naming_it := SubmittedPostmortem(root_cause="It was {alert_raised + held}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_it, some_figures)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause="It was 12:30 UTC."))
        )


@pytest.mark.unit
def test_an_instant_worked_out_with_no_day_it_began_says_its_date_in_full() -> None:
    # Nothing to leave unsaid: with no instant the incident is dated from, a
    # time alone says no day at all.
    some_figures = {
        ARGUS_STOPPED_FIGURE: Figure(given="2026-09-02T12:30:00Z", written="dont care"),
        HELD_FIGURE: Figure(given="30 minutes", written="dont care")
    }

    Scenario() \
        .given(
            an_answer_naming_it := SubmittedPostmortem(
                root_cause="It was {argus_stopped - held}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_it, some_figures)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause="It was Sep 02, 2026, 12:00 UTC."))
        )


@pytest.mark.unit
def test_one_sentence_is_written_in_as_each_of_an_answer_s_is() -> None:
    # A doubt quotes the answer as the judge read it, its names kept, and is
    # said to a reader as the page says the sentence.
    some_figures = {
        BEGAN_FIGURE: Figure(given="2026-09-02T23:50:00Z", written="dont care"),
        DURATION_FIGURE: Figure(given="20 minutes", written="dont care")
    }

    Scenario() \
        .when(
            lambda: a_sentence_written_in("It was {began + duration}.", some_figures)
        ) \
        .then(
            the_answer_was("It was Sep 03, 00:10 UTC.")
        )


@pytest.mark.unit
def test_a_working_s_instant_is_dated_with_every_other_figure_off_the_page() -> None:
    # Worked out from the figures as the model was shown them, an instant
    # after the onset came out bare beside figures that said their day.
    some_figures = {
        BEGAN_FIGURE: Figure(given="2026-10-18T14:03:00Z", written="14:03 UTC"),
        HELD_FIGURE: Figure(given="2 hours", written="2 hours")
    }

    Scenario() \
        .given(
            an_answer_working_an_instant := SubmittedPostmortem(
                root_cause=f"It began at {{{BEGAN_FIGURE}}} and was held until "
                           f"{{{BEGAN_FIGURE} + {HELD_FIGURE}}}.")
        ) \
        .when(
            lambda: with_figures_written_with_every_day(an_answer_working_an_instant,
                                                        some_figures, date(2026, 10, 18))
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(
                root_cause="It began at Oct 18, 14:03 UTC and was held until Oct 18, 16:03 UTC."))
        )


@pytest.mark.unit
def test_a_figure_named_after_a_piece_of_evidence_is_written_in() -> None:
    Scenario() \
        .given(
            an_answer_quoting_the_evidence := SubmittedPostmortem(
                root_cause="The pool ran out at {Gbac1.1} connections.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_quoting_the_evidence,
                                         the_evidence_figures([SOME_EVIDENCE], DONT_CARE_DAY))
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause="The pool ran out at 20 connections."))
        )


def _an_answer_saying_everywhere(said: str) -> SubmittedPostmortem:
    """An answer saying one sentence in every field it would publish."""
    return SubmittedPostmortem(
        root_cause=said,
        cause_in_plain_words=said,
        still_at_risk=said,
        symptom=said,
        assumptions=[said],
        lead_effects={"L1": said},
        causal_chain=[SubmittedStep(step=said, cites=["T1"])],
        contributing_factors=[SubmittedFactor(label="CF-1", factor=said,
                                              had_it_been_otherwise=said,
                                              addressed_by=["AI-1"])],
        action_items=[SubmittedItem(item=said, type=ActionItemType.PREVENT)],
        lessons=Lessons(went_well=[said], went_wrong=[said], got_lucky=[said])
    )
