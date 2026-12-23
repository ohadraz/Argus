"""The write-up with every figure it names written in, and the checks on how a
sentence names them.

The model writes the name where the figure goes, and code writes the figure
in, in digits, as the incident gave it - a working of two figures worked out
from them as the model was shown them, and a unit or a qualifier the sentence
says already said once. The table the names are looked up in is
`test_figures.py`'s subject.
"""

from __future__ import annotations

from datetime import date

import pytest
from argus_testkit import Scenario, the_answer_was
from evidence_contract import Unit
from postmortem_contract import ActionItemType, CitedEvidence, Lessons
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
    CUSTOMER_LOSS_FIGURE,
    DURATION_FIGURE,
    ERRORS_BEFORE_FIGURE,
    ERRORS_RISE_FIGURE,
    HELD_FIGURE,
    SERIES_BEFORE_FIGURE,
    Figure,
    figures_of,
    the_evidence_figures,
)
from postmortem_writing.figures_written import (
    a_span_from_the_alert,
    names_in,
    units_against_their_figures,
    with_figures_written,
    with_figures_written_with_every_day,
    written_in,
)

from postmortem_writing_test.framework.builders import (
    a_measured_incident,
    an_evidence_bundle,
)

SOME_AMOUNT = Figure(given="1,297.31", written="1,297.31")

# Figures written in with their units - a level, a share and two spans - and
# one a log group gives with none.
SOME_FIGURES_WITH_UNITS = {
    SERIES_BEFORE_FIGURE: Figure(given="215.13 ms", written="215 ms"),
    ERRORS_BEFORE_FIGURE: Figure(given="1.2%", written="1.2%"),
    HELD_FIGURE: Figure(given="30 minutes", written="30 minutes"),
    DURATION_FIGURE: Figure(given="10 minutes", written="10 minutes"),
    "G46bc.2": Figure(given="37", written="37")
}

# The day an incident began, where nothing read is an instant it could leave
# unsaid.
DONT_CARE_DAY = date(2026, 9, 2)

# A log group as the model reads it: a setting, a count, a span and the minutes
# it covers.
SOME_EVIDENCE = CitedEvidence(
    label="Gbac1",
    text="pool exhausted at 20 connections - 29 occurrences in 32 minutes, 15:11–15:42")

# What prose puts around a figure that is a floor: before a stretch still going,
# and after a loss still adding up.
AT_LEAST = "at least"
SO_FAR = "so far"
# The same floor, said after an "at" of the prose's own.
NO_LESS_THAN = "no less than"

# A stretch still going, and a loss still adding up - one in a unit `_UNITS`
# spells and one in a currency's code, which it spells none of.
SOME_SPAN = "10 minutes"
SOME_LOSS = "1,840.01 USD"
SOME_OTHER_LOSS = "31.50 USD"
A_SPAN_STILL_GOING = Figure(given=f"{AT_LEAST} {SOME_SPAN}", written=f"{AT_LEAST} {SOME_SPAN}")
A_LOSS_STILL_ADDING_UP = Figure(given=SOME_LOSS, written=f"{SOME_LOSS} {SO_FAR}")
ANOTHER_LOSS_STILL_ADDING_UP = Figure(given=SOME_OTHER_LOSS, written=f"{SOME_OTHER_LOSS} {SO_FAR}")
SOME_OTHER_LOSS_NAME = "refunds"

# Two spans as a tile shows them, and the one between them as prose says it.
SOME_LONGER_SPAN_ON_A_TILE = "30m 0s"
SOME_SHORTER_SPAN_ON_A_TILE = "7m 12s"
THE_SPAN_BETWEEN_THEM = "22 minutes 48 seconds"


@pytest.mark.unit
def test_a_figure_the_prose_names_is_written_in() -> None:
    Scenario() \
        .given(
            an_answer_naming_it := SubmittedPostmortem(root_cause="The widest was short by {A3}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_it, {"A3": SOME_AMOUNT})
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause="The widest was short by 1,297.31."))
        )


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
def test_the_span_between_two_instants_is_written_in_as_one() -> None:
    # Worked out by code from the figures the model was shown, so the model
    # does no arithmetic and the page never disagrees with itself.
    Scenario() \
        .given(
            figures := figures_of(an_evidence_bundle(), a_measured_incident()),
            an_answer_naming_the_span := SubmittedPostmortem(
                root_cause="It was broken for {back_to_normal - began}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_the_span, figures)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause="It was broken for 10 minutes."))
        )


@pytest.mark.unit
def test_a_sentence_opening_with_a_working_opens_with_a_capital_once_written_in() -> None:
    # A span of no figure is written in words, lower case: "less than a second".
    the_same_instant = Figure(given="2026-09-02T12:00:00Z", written="12:00 UTC")

    Scenario() \
        .given(
            an_answer_opening_with_a_span := SubmittedPostmortem(
                root_cause=f"{{later - {ALERT_RAISED_FIGURE}}} after the alert, it was taken up.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_opening_with_a_span,
                                         {ALERT_RAISED_FIGURE: the_same_instant,
                                          "later": the_same_instant})
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(
                root_cause="Less than a second after the alert, it was taken up."))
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
def test_the_difference_of_two_shares_is_written_in_percentage_points() -> None:
    # Points, because "rose by 32.7%" reads as a share of where it started.
    # And from the shares as shown, 1.2% and 33.9%: worked from what was
    # measured, 1.24% and 33.86%, it would say 32.6 beside two figures that
    # plainly differ by 32.7.
    Scenario() \
        .given(
            figures := figures_of(an_evidence_bundle(), a_measured_incident(
                error_rates=ErrorRates(baseline=0.0124, while_broken=0.3386, at_its_worst=0.5,
                                       usual_ceiling=0.02, usual_worst=0.04))),
            an_answer_naming_the_difference := SubmittedPostmortem(
                root_cause="Errors rose by {errors_while_broken - errors_before}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_the_difference, figures)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(
                root_cause="Errors rose by 32.7 percentage points."))
        )


@pytest.mark.unit
def test_the_ratio_of_two_shares_is_written_in_as_how_many_times() -> None:
    # To a tenth, from the shares as shown: 50.0% over 1.5%.
    Scenario() \
        .given(
            figures := figures_of(an_evidence_bundle(), a_measured_incident(
                error_rates=ErrorRates(baseline=0.015, while_broken=0.338, at_its_worst=0.5,
                                       usual_ceiling=0.02, usual_worst=0.04))),
            an_answer_naming_the_ratio := SubmittedPostmortem(
                root_cause="At worst errors were {errors_at_worst / errors_before} as common.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_the_ratio, figures)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(
                root_cause="At worst errors were 33.3 times as common."))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("working", "written"), [
    ("{began + duration}", "12:10 UTC"),
    ("{argus_stopped - held}", "12:00 UTC"),
    ("{held + duration}", "40 minutes"),
    ("{held - duration}", "20 minutes"),
    ("{held / duration}", "3.0 times"),
    ("{series_before - series_at_worst}", "0.8"),
    ("{series_before / series_at_worst}", "7.7 times")
])
def test_every_working_the_kinds_allow_is_written_in(working: str, written: str) -> None:
    # An instant moved by a span is an instant, two spans add to a span, and a
    # level less a level is a level in the rule's own unit. Two of a kind
    # divide into how many times.
    Scenario() \
        .given(
            figures := figures_of(an_evidence_bundle(), a_measured_incident(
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
@pytest.mark.parametrize(("unit", "before", "at_worst", "working", "written"), [
    (Unit.MILLISECONDS, 900.0, 300.0, "{series_before - series_at_worst}",
     "600 ms"),
    (Unit.SHARE_OF_ONE, 0.899, 0.446, "{series_before - series_at_worst}",
     "45.3 percentage points"),
    (Unit.MILLISECONDS, 900.0, 300.0, "{series_before / series_at_worst}",
     "3.0 times")
], ids=["a-difference-in-milliseconds", "a-difference-of-two-percentages", "a-ratio"])
def test_a_working_of_two_levels_is_written_in_their_unit(unit: Unit, before: float,
                                                          at_worst: float, working: str,
                                                          written: str) -> None:
    # A level less a level is a level in the same unit - and two percentages
    # differ by points, as two shares of traffic do. How many times is no unit.
    Scenario() \
        .given(
            figures := figures_of(an_evidence_bundle(), a_measured_incident(
                rule_series=RuleSeriesLevels(baseline=before, while_broken=at_worst,
                                             at_its_worst=at_worst, worse_when="below"),
                rule_series_unit=unit)),
            an_answer_naming_it := SubmittedPostmortem(root_cause=f"It was {working}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_it, figures)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause=f"It was {written}."))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("said", "written"), [
    ("{series_before} ms", "215 ms"),
    ("{series_before} milliseconds", "215 ms"),
    ("{errors_before} percent", "1.2%"),
    ("{errors_before}%", "1.2%"),
    ("{held / duration} times", "3.0 times")
], ids=["the-same-spelling", "another-spelling", "a-share-in-a-word", "a-share-in-a-sign",
        "a-working"])
def test_a_unit_said_again_after_a_figure_written_with_it_is_written_once(said: str,
                                                                          written: str) -> None:
    # The model is shown a figure with its unit outside the name, "215.13 ms
    # {series_before}", so "{series_before} ms" is a fair reading of it. The
    # figure is written in with its unit already, and a bad-deployment write-up
    # reached the page as "1943 ms ms".
    Scenario() \
        .given(
            an_answer_saying_the_unit_again := SubmittedPostmortem(root_cause=f"It was {said}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_saying_the_unit_again,
                                         SOME_FIGURES_WITH_UNITS)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause=f"It was {written}."))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("name", "figure", "said", "written"), [
    (SERIES_BEFORE_FIGURE, Figure(given="1024 bytes", written="1024 bytes"),
     "{series_before} bytes", "1024 bytes"),
    (BEGAN_FIGURE, Figure(given="2026-09-02T12:00:00Z", written="12:00 UTC"),
     "{began} UTC", "12:00 UTC")
], ids=["a-unit-s-symbol", "an-instant-s-zone"])
def test_the_word_a_figure_is_written_ending_in_said_again_is_written_once(
        name: str, figure: Figure, said: str, written: str) -> None:
    # A figure may end in any word - a unit's symbol, an instant's zone - and
    # no list of spellings holds them all: the word the figure ends in, said
    # again, is said once.
    Scenario() \
        .given(
            an_answer_saying_it_again := SubmittedPostmortem(root_cause=f"It was {said}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_saying_it_again, {name: figure})
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause=f"It was {written}."))
        )


@pytest.mark.unit
def test_a_word_after_a_figure_written_with_no_unit_is_the_writers_own() -> None:
    # A count a log group gives carries no unit, so the word after its name is
    # the one thing saying what it counts.
    Scenario() \
        .given(
            an_answer_saying_what_it_counts := SubmittedPostmortem(
                root_cause="It ran for {G46bc.2} minutes.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_saying_what_it_counts,
                                         SOME_FIGURES_WITH_UNITS)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(root_cause="It ran for 37 minutes."))
        )


@pytest.mark.unit
@pytest.mark.parametrize("at_least_as_written", [AT_LEAST, AT_LEAST.capitalize()],
                         ids=["within-a-sentence", "opening-one"])
def test_a_floor_the_sentence_already_qualifies_is_written_in_qualified_once(
        at_least_as_written: str) -> None:
    # Written in whole, "at least {duration}" read "at least at least 10
    # minutes". The sentence's own words are the ones kept, capital and all.
    a_sentence_qualifying_it = f"{at_least_as_written} {{{DURATION_FIGURE}}} went by."

    Scenario() \
        .given(
            figures := {DURATION_FIGURE: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(a_sentence_qualifying_it, figures)
        ) \
        .then(
            the_answer_was(f"{at_least_as_written} {SOME_SPAN} went by.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("floor", [
    NO_LESS_THAN, "not less than", "no fewer than", "a minimum of"
])
def test_a_floor_the_sentence_says_in_other_words_is_not_said_again(floor: str) -> None:
    # An overview put the lost takings "at no less than at least 6,370.09 USD":
    # two ways of saying one floor. The sentence's own words are the ones kept.
    Scenario() \
        .given(
            figures := {DURATION_FIGURE: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(f"It ran for {floor} {{{DURATION_FIGURE}}}.", figures)
        ) \
        .then(
            the_answer_was(f"It ran for {floor} {SOME_SPAN}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("said", "written"), [
    (f"It ran for more than {{{DURATION_FIGURE}}}.", f"It ran for {AT_LEAST} {SOME_SPAN}."),
    (f"More than {{{DURATION_FIGURE}}} went by.",
     f"{AT_LEAST.capitalize()} {SOME_SPAN} went by."),
    (f"It stood at more than {{{DURATION_FIGURE}}}.",
     f"It stood at {NO_LESS_THAN} {SOME_SPAN}.")
], ids=["within-a-sentence", "opening-one", "after-an-at"])
def test_a_floor_the_sentence_says_more_than_of_is_said_as_the_floor_it_is(
        said: str, written: str) -> None:
    # A floor says the figure may be exactly that, and "more than" says it is
    # not. The sentence's words give way, as they claim what nobody measured.
    Scenario() \
        .given(
            figures := {DURATION_FIGURE: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(said, figures)
        ) \
        .then(
            the_answer_was(written)
        )


@pytest.mark.unit
@pytest.mark.parametrize("qualifying_it", ["no", "not", "little", "much"])
def test_a_more_than_the_sentence_qualifies_is_left_as_it_was_written(
        qualifying_it: str) -> None:
    # "No more than" is no floor, and taking its "more than" out would leave
    # the "no" standing before the figure.
    Scenario() \
        .given(
            figures := {DURATION_FIGURE: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(
                f"It ran for {qualifying_it} more than {{{DURATION_FIGURE}}}.", figures)
        ) \
        .then(
            the_answer_was(f"It ran for {qualifying_it} more than {AT_LEAST} {SOME_SPAN}.")
        )
    
    
@pytest.mark.unit
@pytest.mark.parametrize("said", [
    f"It stood at {{{DURATION_FIGURE}}}.",
    f"It stood at {AT_LEAST} {{{DURATION_FIGURE}}}."
], ids=["at", "at-at-least"])
def test_a_floor_after_an_at_of_the_sentence_s_own_is_said_no_less_than(said: str) -> None:
    # The sentence's "at" kept before the floor's own "at least" reads "at at
    # least" - whether the floor or the sentence said the "at least".
    Scenario() \
        .given(
            figures := {DURATION_FIGURE: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(said, figures)
        ) \
        .then(
            the_answer_was(f"It stood at {NO_LESS_THAN} {SOME_SPAN}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("figure", "as_it_ends"), [
    (A_LOSS_STILL_ADDING_UP, SOME_LOSS),
    (Figure(given=SOME_SPAN, written=f"{SOME_SPAN} {SO_FAR}"), SOME_SPAN)
], ids=["in-a-unit-the-units-do-not-spell", "in-a-unit-they-spell"])
def test_a_figure_its_clause_already_says_so_far_of_is_not_said_so_far_again(
        figure: Figure, as_it_ends: str) -> None:
    # Two words before the name rather than just after it, and the clause said
    # it twice. Whatever follows the figure's unit is its qualifier, and a
    # currency's code is a unit as much as minutes are.
    Scenario() \
        .given(
            figures := {CUSTOMER_LOSS_FIGURE: figure}
        ) \
        .when(
            lambda: written_in(f"It came {SO_FAR} to {{{CUSTOMER_LOSS_FIGURE}}}.", figures)
        ) \
        .then(
            the_answer_was(f"It came {SO_FAR} to {as_it_ends}.")
        )


@pytest.mark.unit
def test_a_so_far_in_another_clause_leaves_the_figure_its_own() -> None:
    # Only the figure's own clause speaks for it: a "so far" a clause earlier
    # is about something else.
    Scenario() \
        .given(
            figures := {CUSTOMER_LOSS_FIGURE: A_LOSS_STILL_ADDING_UP}
        ) \
        .when(
            lambda: written_in(f"Nothing failed again {SO_FAR}; it came to "
                               f"{{{CUSTOMER_LOSS_FIGURE}}}.", figures)
        ) \
        .then(
            the_answer_was(f"Nothing failed again {SO_FAR}; it came to "
                           f"{A_LOSS_STILL_ADDING_UP.written}.")
        )


@pytest.mark.unit
def test_two_figures_so_far_in_one_clause_say_it_once_from_the_first() -> None:
    # One pass, left to right: the first meets a clause that has not said it
    # yet, and the second one that has.
    Scenario() \
        .given(
            figures := {CUSTOMER_LOSS_FIGURE: A_LOSS_STILL_ADDING_UP,
                        SOME_OTHER_LOSS_NAME: ANOTHER_LOSS_STILL_ADDING_UP}
        ) \
        .when(
            lambda: written_in(f"It came to {{{CUSTOMER_LOSS_FIGURE}}} and the refunds to "
                               f"{{{SOME_OTHER_LOSS_NAME}}}.", figures)
        ) \
        .then(
            the_answer_was(f"It came to {A_LOSS_STILL_ADDING_UP.written} and the refunds to "
                           f"{SOME_OTHER_LOSS}.")
        )


@pytest.mark.unit
def test_a_unit_of_two_words_is_never_read_as_a_qualifier() -> None:
    # "Points" said in the clause is not the "points" of "percentage points":
    # the unit is measured by its longest spelling, so nothing follows it.
    some_rise = "2.5 percentage points"

    Scenario() \
        .given(
            figures := {ERRORS_RISE_FIGURE: Figure(given=some_rise, written=some_rise)}
        ) \
        .when(
            lambda: written_in(f"The rise in points was {{{ERRORS_RISE_FIGURE}}}.", figures)
        ) \
        .then(
            the_answer_was(f"The rise in points was {some_rise}.")
        )


@pytest.mark.unit
def test_an_overview_s_working_is_worked_from_its_tiles_and_its_units_said_once() -> None:
    # An executive overview's model is shown each figure as its tile shows it,
    # "7m 12s", and a working is worked out from what the model was shown.
    # Read only as prose says a span, the tile's read as no time at all.
    dont_care_said = "dont care"
    figures = {HELD_FIGURE: Figure(given=SOME_LONGER_SPAN_ON_A_TILE, written=dont_care_said),
               DURATION_FIGURE: Figure(given=SOME_SHORTER_SPAN_ON_A_TILE, written=dont_care_said),
               SOME_OTHER_LOSS_NAME: Figure(given=SOME_OTHER_LOSS, written=SOME_OTHER_LOSS)}

    Scenario() \
        .given(
            an_overview := (f"It held for {{{HELD_FIGURE} - {DURATION_FIGURE}}} more, at a "
                            f"cost of {{{SOME_OTHER_LOSS_NAME}}} USD.")
        ) \
        .when(
            lambda: written_in(an_overview, figures)
        ) \
        .then(
            the_answer_was(f"It held for {THE_SPAN_BETWEEN_THEM} more, at a cost of "
                           f"{SOME_OTHER_LOSS}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("working", [
    "{series_while_broken - series_before}",
    "{series_at_worst / series_before}"
], ids=["infinity", "not-a-number"])
def test_a_working_from_a_level_that_is_no_number_is_left_for_the_check(working: str) -> None:
    # Prometheus answers +Inf or NaN for a ratio over nothing, and a level
    # averaged over such a minute is one too. Nothing can be worked out from
    # it, and working it out raised where it should have been sent back.
    Scenario() \
        .given(
            figures := figures_of(an_evidence_bundle(), a_measured_incident(
                rule_series=RuleSeriesLevels(baseline=200.0, while_broken=float("inf"),
                                             at_its_worst=float("nan"), worse_when="above"),
                rule_series_unit=Unit.MILLISECONDS)),
            an_answer_working_from_it := SubmittedPostmortem(root_cause=f"It was {working}.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_working_from_it, figures)
        ) \
        .then(
            the_answer_was(an_answer_working_from_it)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("said", "against"), [
    ("{series_before} seconds", "ms"),
    ("{held - duration} seconds", "minutes")
], ids=["a-figure", "a-working"])
def test_another_unit_of_what_a_figure_measures_is_found_against_it(said: str,
                                                                    against: str) -> None:
    # "215 ms seconds" misreads the figure's scale, and nothing can tell which
    # of the two the sentence meant - so it goes back to the model.
    Scenario() \
        .given(
            a_sentence_misreading_the_scale := f"The slowest took {said} at worst."
        ) \
        .when(
            lambda: units_against_their_figures(a_sentence_misreading_the_scale,
                                                SOME_FIGURES_WITH_UNITS)
        ) \
        .then(
            the_answer_was([(said, against)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("said", [
    "{series_before} ms",
    "{G46bc.2} minutes",
    "{errors_before} times"
], ids=["the-same-unit", "a-figure-with-no-unit", "a-unit-of-another-measure"])
def test_a_unit_that_does_not_misread_its_figure_is_not_found(said: str) -> None:
    # The same unit is written once; a figure with none leaves the word after
    # it to the writer; a unit of something else is no reading of its scale.
    nothing_found: list[tuple[str, str]] = []

    Scenario() \
        .given(
            a_sentence := f"It was {said}."
        ) \
        .when(
            lambda: units_against_their_figures(a_sentence, SOME_FIGURES_WITH_UNITS)
        ) \
        .then(
            the_answer_was(nothing_found)
        )


@pytest.mark.unit
def test_the_names_a_sentence_uses_in_the_order_it_uses_them() -> None:
    Scenario() \
        .given(
            some_prose := "short by {A3} after {duration}, and by {A3} again"
        ) \
        .when(
            lambda: names_in(some_prose)
        ) \
        .then(
            the_answer_was(["A3", "duration", "A3"])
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


@pytest.mark.unit
def test_a_span_said_in_days_and_hours_is_worked_with_in_full() -> None:
    # A span is shown in words, and worked with from them: a day or an hour
    # read as anything less would put the result out by as much.
    some_spans = {
        HELD_FIGURE: Figure(given="2 days 1 hour 30 minutes", written="dont care"),
        DURATION_FIGURE: Figure(given="1 hour 15 minutes 10 seconds", written="dont care")
    }

    Scenario() \
        .given(
            an_answer_naming_the_difference := SubmittedPostmortem(
                root_cause="It was held {held - duration} longer.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_naming_the_difference, some_spans)
        ) \
        .then(
            the_answer_was(SubmittedPostmortem(
                root_cause="It was held 2 days 14 minutes 50 seconds longer."))
        )


@pytest.mark.unit
def test_a_ratio_to_a_span_of_less_than_a_second_is_left_for_the_check() -> None:
    # Shown as "less than a second", it is nothing to divide by - and a
    # working with no result is the check's to send back, never a guess.
    some_spans = {
        HELD_FIGURE: Figure(given="30 minutes", written="dont care"),
        DURATION_FIGURE: Figure(given="less than a second", written="dont care")
    }

    Scenario() \
        .given(
            an_answer_dividing_by_it := SubmittedPostmortem(
                root_cause="It was held {held / duration} as long.")
        ) \
        .when(
            lambda: with_figures_written(an_answer_dividing_by_it, some_spans)
        ) \
        .then(
            the_answer_was(an_answer_dividing_by_it)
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
        contributing_factors=[SubmittedFactor(factor=said, addressed_by=["AI-1"])],
        action_items=[SubmittedItem(item=said, type=ActionItemType.PREVENT)],
        lessons=Lessons(went_well=[said], went_wrong=[said], got_lucky=[said])
    )
