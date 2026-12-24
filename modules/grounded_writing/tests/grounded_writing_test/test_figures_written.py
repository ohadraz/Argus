"""One sentence with every figure it names written in, and the checks on how a
sentence names them.

The model writes the name where the figure goes, and code writes the figure
in, in digits, as the incident gave it - a working of two figures worked out
from them as the model was shown them, and a unit or a qualifier the sentence
says already said once. What each name measures, and the day an instant is said
against, are handed in beside the figures by whoever writes.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from grounded_writing.figures import Figure, FigureKind
from grounded_writing.figures_written import (
    braces_nobody_gave,
    in_braces,
    names_in,
    quotes_what_was_shown,
    units_against_their_figures,
    workings_that_make_no_sense,
    written_in,
)

# A writer's figures, by names of its own: two of each kind a working can be of,
# and what the writer says each name measures.
BEGAN = "began"
ENDED = "ended"
LONGER = "longer"
SHORTER = "shorter"
FAILING_BEFORE = "failing_before"
FAILING_AFTER = "failing_after"
LEVEL_BEFORE = "level_before"
LEVEL_AFTER = "level_after"
SOME_KINDS: Mapping[str, FigureKind] = {
    BEGAN: FigureKind.INSTANT,
    ENDED: FigureKind.INSTANT,
    LONGER: FigureKind.SPAN,
    SHORTER: FigureKind.SPAN,
    FAILING_BEFORE: FigureKind.SHARE,
    FAILING_AFTER: FigureKind.SHARE,
    LEVEL_BEFORE: FigureKind.LEVEL,
    LEVEL_AFTER: FigureKind.LEVEL
}

# A figure its writer says nothing of the kind of: a count a log group gives.
SOME_COUNT_NAME = "G46bc.2"
SOME_COUNT = Figure(given="37", written="37")

# How a figure is written where a working is what is read: a working is of the
# figures as the model was shown them, never as they are written.
DONT_CARE_WRITTEN = "dont care"

# The day the incident began, which an instant on it leaves unsaid.
SOME_DAY = date(2026, 9, 2)
# And for the cases that say no instant.
DONT_CARE_DAY = SOME_DAY

SOME_FIGURES = {
    BEGAN: Figure(given="2026-09-02T12:00:00Z", written=DONT_CARE_WRITTEN),
    ENDED: Figure(given="2026-09-02T12:10:00Z", written=DONT_CARE_WRITTEN),
    LONGER: Figure(given="30 minutes", written=DONT_CARE_WRITTEN),
    SHORTER: Figure(given="10 minutes", written=DONT_CARE_WRITTEN),
    FAILING_BEFORE: Figure(given="1.2%", written=DONT_CARE_WRITTEN),
    FAILING_AFTER: Figure(given="33.9%", written=DONT_CARE_WRITTEN),
    LEVEL_BEFORE: Figure(given="0.12", written=DONT_CARE_WRITTEN),
    LEVEL_AFTER: Figure(given="0.92", written=DONT_CARE_WRITTEN)
}

# Figures written in with their units - a level, a share and two spans - and
# one a log group gives with none.
SOME_FIGURES_WITH_UNITS = {
    LEVEL_BEFORE: Figure(given="215.13 ms", written="215 ms"),
    FAILING_BEFORE: Figure(given="1.2%", written="1.2%"),
    LONGER: Figure(given="30 minutes", written="30 minutes"),
    SHORTER: Figure(given="10 minutes", written="10 minutes"),
    SOME_COUNT_NAME: SOME_COUNT
}

# What prose puts around a figure that is a floor: before a stretch still going,
# and after a loss still adding up.
AT_LEAST = "at least"
SO_FAR = "so far"
# The same floor, said after an "at" of the prose's own.
NO_LESS_THAN = "no less than"

# A stretch still going, and a loss still adding up - one in a unit the engine
# spells and one in a currency's code, which it spells none of.
SOME_SPAN = "10 minutes"
SOME_LOSS_NAME = "takings"
SOME_LOSS = "1,840.01 USD"
SOME_OTHER_LOSS_NAME = "refunds"
SOME_OTHER_LOSS = "31.50 USD"
A_SPAN_STILL_GOING = Figure(given=f"{AT_LEAST} {SOME_SPAN}", written=f"{AT_LEAST} {SOME_SPAN}")
A_LOSS_STILL_ADDING_UP = Figure(given=SOME_LOSS, written=f"{SOME_LOSS} {SO_FAR}")
ANOTHER_LOSS_STILL_ADDING_UP = Figure(given=SOME_OTHER_LOSS, written=f"{SOME_OTHER_LOSS} {SO_FAR}")

# Every working two kinds allow, as the fault about one they do not lists them.
# MIRRORED FROM THE FAULT - NOT ARBITRARY VALUES.
WHAT_CAN_BE_WORKED_OUT = (
    "an instant minus an instant, an instant plus a span, an instant minus a span, "
    "a span plus a span, a span minus a span, a span divided by a span, "
    "a share minus a share, a share divided by a share, "
    "a level minus a level, a level divided by a level"
)


@pytest.mark.unit
def test_a_figure_the_prose_names_is_written_in() -> None:
    Scenario() \
        .given(
            some_prose := f"The widest was short by {{{SOME_COUNT_NAME}}}."
        ) \
        .when(
            lambda: written_in(some_prose, {SOME_COUNT_NAME: SOME_COUNT},
                               kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"The widest was short by {SOME_COUNT.written}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("naming", ["{A9}", f"{{A9 - {BEGAN}}}", f"{{{ENDED} - A9}}"],
                         ids=["alone", "first-in-a-working", "second-in-a-working"])
def test_a_name_no_figure_was_given_is_left_for_the_check(naming: str) -> None:
    # Nothing here can know which figure it meant, and a guess written in as
    # the figure is a number nobody measured.
    Scenario() \
        .given(
            some_prose := f"It was short by {naming}."
        ) \
        .when(
            lambda: written_in(some_prose, SOME_FIGURES, kinds=SOME_KINDS, day=SOME_DAY)
        ) \
        .then(
            the_answer_was(some_prose)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("working", "written"), [
    (f"{{{ENDED} - {BEGAN}}}", "10 minutes"),
    (f"{{{BEGAN} + {LONGER}}}", "12:30 UTC"),
    (f"{{{ENDED} - {SHORTER}}}", "12:00 UTC"),
    (f"{{{LONGER} + {SHORTER}}}", "40 minutes"),
    (f"{{{LONGER} - {SHORTER}}}", "20 minutes"),
    (f"{{{LONGER} / {SHORTER}}}", "3.0 times"),
    (f"{{{FAILING_AFTER} - {FAILING_BEFORE}}}", "32.7 percentage points"),
    (f"{{{FAILING_AFTER} / {FAILING_BEFORE}}}", "28.3 times"),
    (f"{{{LEVEL_AFTER} - {LEVEL_BEFORE}}}", "0.8"),
    (f"{{{LEVEL_AFTER} / {LEVEL_BEFORE}}}", "7.7 times")
], ids=["an-instant-less-an-instant", "an-instant-and-a-span", "an-instant-less-a-span",
        "a-span-and-a-span", "a-span-less-a-span", "a-span-over-a-span",
        "a-share-less-a-share", "a-share-over-a-share", "a-level-less-a-level",
        "a-level-over-a-level"])
def test_every_working_the_kinds_allow_is_written_in(working: str, written: str) -> None:
    # An instant moved by a span is an instant, two spans add to a span, and a
    # level less a level is a level in the rule's own unit. Two shares differ by
    # points, because "rose by 32.7%" reads as a share of where it started. Two
    # of a kind divide into how many times, to a tenth: 28.25 is 28.3.
    Scenario() \
        .given(
            some_prose := f"It was {working}."
        ) \
        .when(
            lambda: written_in(some_prose, SOME_FIGURES, kinds=SOME_KINDS, day=SOME_DAY)
        ) \
        .then(
            the_answer_was(f"It was {written}.")
        )


@pytest.mark.unit
def test_a_working_of_names_the_writer_says_no_kind_of_is_left_for_the_check() -> None:
    # What a name measures is the writer's to say, and a span is shown in words
    # like any other: nothing here takes one for a span by its name or its look.
    nothing_said: Mapping[str, FigureKind] = {}

    Scenario() \
        .given(
            some_prose := f"It was {{{LONGER} - {SHORTER}}} longer."
        ) \
        .when(
            lambda: written_in(some_prose, SOME_FIGURES, kinds=nothing_said, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(some_prose)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("day", "written"), [
    (date(2026, 9, 1), "Sep 02, 12:30 UTC"),
    (None, "Sep 02, 2026, 12:30 UTC")
], ids=["another-day", "no-day"])
def test_an_instant_worked_out_is_said_against_the_day_the_writer_hands(
        day: date | None, written: str) -> None:
    # The page dates the incident once, in its head: an instant on that day is
    # said as a time, one off it says which day it fell on, and where the
    # reader was told no day a time alone would say none at all.
    Scenario() \
        .given(
            some_prose := f"It was {{{BEGAN} + {LONGER}}}."
        ) \
        .when(
            lambda: written_in(some_prose, SOME_FIGURES, kinds=SOME_KINDS, day=day)
        ) \
        .then(
            the_answer_was(f"It was {written}.")
        )


@pytest.mark.unit
def test_a_working_s_result_alone_is_passed_through_what_dates_it() -> None:
    # A figure comes written as its writer wants it; what is worked out here is
    # the one thing its writer has not written yet.
    some_count = {SOME_COUNT_NAME: SOME_COUNT}

    Scenario() \
        .given(
            some_prose := f"It was {{{SOME_COUNT_NAME}}} by {{{BEGAN} + {LONGER}}}."
        ) \
        .when(
            lambda: written_in(some_prose, SOME_FIGURES | some_count, kinds=SOME_KINDS,
                               day=SOME_DAY, dated=lambda result: f"<{result}>")
        ) \
        .then(
            the_answer_was(f"It was {SOME_COUNT.written} by <12:30 UTC>.")
        )


@pytest.mark.unit
def test_a_sentence_opening_with_a_working_opens_with_a_capital_once_written_in() -> None:
    # A span of no figure is written in words, lower case: "less than a second".
    Scenario() \
        .given(
            some_prose := f"{{{BEGAN} - {BEGAN}}} after the alert, it was taken up."
        ) \
        .when(
            lambda: written_in(some_prose, SOME_FIGURES, kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was("Less than a second after the alert, it was taken up.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("before", "after", "working", "written"), [
    ("900 ms", "300 ms", f"{{{LEVEL_BEFORE} - {LEVEL_AFTER}}}", "600 ms"),
    ("89.9%", "44.6%", f"{{{LEVEL_BEFORE} - {LEVEL_AFTER}}}", "45.3 percentage points"),
    ("900 ms", "300 ms", f"{{{LEVEL_BEFORE} / {LEVEL_AFTER}}}", "3.0 times")
], ids=["a-difference-in-milliseconds", "a-difference-of-two-percentages", "a-ratio"])
def test_a_working_of_two_levels_is_written_in_their_unit(before: str, after: str, working: str,
                                                          written: str) -> None:
    # A level less a level is a level in the same unit - and two percentages
    # differ by points, as two shares of traffic do. How many times is no unit.
    some_levels = {LEVEL_BEFORE: Figure(given=before, written=DONT_CARE_WRITTEN),
                   LEVEL_AFTER: Figure(given=after, written=DONT_CARE_WRITTEN)}

    Scenario() \
        .given(
            some_prose := f"It was {working}."
        ) \
        .when(
            lambda: written_in(some_prose, some_levels, kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"It was {written}.")
        )


@pytest.mark.unit
def test_a_span_is_worked_with_in_full() -> None:
    # A day or an hour read as anything less would put the result out by as
    # much.
    some_spans = {LONGER: Figure(given="2 days 1 hour 30 minutes", written=DONT_CARE_WRITTEN),
                  SHORTER: Figure(given="1 hour 15 minutes 10 seconds", written=DONT_CARE_WRITTEN)}

    Scenario() \
        .given(
            some_prose := f"It was held {{{LONGER} - {SHORTER}}} longer."
        ) \
        .when(
            lambda: written_in(some_prose, some_spans, kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was("It was held 2 days 14 minutes 50 seconds longer.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("said", "written"), [
    (f"{{{LEVEL_BEFORE}}} ms", "215 ms"),
    (f"{{{LEVEL_BEFORE}}} milliseconds", "215 ms"),
    (f"{{{LEVEL_BEFORE}}} MS", "215 ms"),
    (f"{{{FAILING_BEFORE}}} per  cent", "1.2%"),
    (f"{{{FAILING_BEFORE}}}%", "1.2%"),
    (f"{{{LONGER} / {SHORTER}}} times", "3.0 times"),
    (f"{{{SOME_COUNT_NAME}}} minutes", "37 minutes"),
    (f"{{{LEVEL_BEFORE}}} longer", "215 ms longer")
], ids=["the-same-spelling", "another-spelling", "in-capitals", "a-share-in-two-words",
        "a-share-in-a-sign", "a-working", "a-unit-after-a-figure-with-none",
        "a-word-that-is-no-unit"])
def test_a_unit_said_again_after_a_figure_written_with_it_is_written_once(said: str,
                                                                          written: str) -> None:
    # The model is shown a figure with its unit outside the name, "215.13 ms
    # {level_before}", so "{level_before} ms" is a fair reading of it. The
    # figure is written in with its unit already, and a bad-deployment write-up
    # reached the page as "1943 ms ms". Any other word is the writer's own, and
    # after a count the one thing saying what it counts.
    Scenario() \
        .given(
            some_prose := f"It was {said}."
        ) \
        .when(
            lambda: written_in(some_prose, SOME_FIGURES_WITH_UNITS, kinds=SOME_KINDS,
                               day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"It was {written}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("written", "said_again"), [
    ("1024 bytes", "bytes"),
    ("12:00 UTC", "UTC"),
    (SOME_OTHER_LOSS, "USD")
], ids=["a-unit-s-symbol", "an-instant-s-zone", "a-currency-s-code"])
def test_the_word_a_figure_is_written_ending_in_said_again_is_written_once(
        written: str, said_again: str) -> None:
    # A figure may end in any word - a unit's symbol, an instant's zone - and
    # no list of spellings holds them all: the word the figure ends in, said
    # again, is said once.
    Scenario() \
        .given(
            some_prose := f"It was {{{SOME_COUNT_NAME}}} {said_again}."
        ) \
        .when(
            lambda: written_in(some_prose,
                               {SOME_COUNT_NAME: Figure(given=written, written=written)},
                               kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"It was {written}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("said_again", ["minutes", "min"],
                         ids=["the-same-spelling", "another-spelling"])
def test_a_unit_said_again_after_a_figure_saying_what_it_counts_is_written_once(
        said_again: str) -> None:
    # The figure ends in what it counts and not in its unit, so an overview read
    # "14 minutes (from each responder taking the page) minutes".
    some_staff_time = "14 minutes (from each responder taking the page)"

    Scenario() \
        .given(
            figures := {SHORTER: Figure(given=some_staff_time, written=some_staff_time)}
        ) \
        .when(
            lambda: written_in(f"It took {{{SHORTER}}} {said_again} of their time.", figures,
                               kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"It took {some_staff_time} of their time.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("at_least_as_written", [AT_LEAST, AT_LEAST.capitalize()],
                         ids=["within-a-sentence", "opening-one"])
def test_a_floor_the_sentence_already_qualifies_is_written_in_qualified_once(
        at_least_as_written: str) -> None:
    # Written in whole, "at least {shorter}" read "at least at least 10
    # minutes". The sentence's own words are the ones kept, capital and all.
    a_sentence_qualifying_it = f"{at_least_as_written} {{{SHORTER}}} went by."

    Scenario() \
        .given(
            figures := {SHORTER: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(a_sentence_qualifying_it, figures, kinds=SOME_KINDS,
                               day=DONT_CARE_DAY)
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
            figures := {SHORTER: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(f"It ran for {floor} {{{SHORTER}}}.", figures, kinds=SOME_KINDS,
                               day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"It ran for {floor} {SOME_SPAN}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("said", "written"), [
    (f"It ran for more than {{{SHORTER}}}.", f"It ran for {AT_LEAST} {SOME_SPAN}."),
    (f"More than {{{SHORTER}}} went by.", f"{AT_LEAST.capitalize()} {SOME_SPAN} went by."),
    (f"It stood at more than {{{SHORTER}}}.", f"It stood at {NO_LESS_THAN} {SOME_SPAN}.")
], ids=["within-a-sentence", "opening-one", "after-an-at"])
def test_a_floor_the_sentence_says_more_than_of_is_said_as_the_floor_it_is(
        said: str, written: str) -> None:
    # A floor says the figure may be exactly that, and "more than" says it is
    # not. The sentence's words give way, as they claim what nobody measured.
    Scenario() \
        .given(
            figures := {SHORTER: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(said, figures, kinds=SOME_KINDS, day=DONT_CARE_DAY)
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
            figures := {SHORTER: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(f"It ran for {qualifying_it} more than {{{SHORTER}}}.", figures,
                               kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"It ran for {qualifying_it} more than {AT_LEAST} {SOME_SPAN}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("said", [
    f"It stood at {{{SHORTER}}}.",
    f"It stood at {AT_LEAST} {{{SHORTER}}}."
], ids=["at", "at-at-least"])
def test_a_floor_after_an_at_of_the_sentence_s_own_is_said_no_less_than(said: str) -> None:
    # The sentence's "at" kept before the floor's own "at least" reads "at at
    # least" - whether the floor or the sentence said the "at least".
    Scenario() \
        .given(
            figures := {SHORTER: A_SPAN_STILL_GOING}
        ) \
        .when(
            lambda: written_in(said, figures, kinds=SOME_KINDS, day=DONT_CARE_DAY)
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
            figures := {SOME_LOSS_NAME: figure}
        ) \
        .when(
            lambda: written_in(f"It came {SO_FAR} to {{{SOME_LOSS_NAME}}}.", figures,
                               kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"It came {SO_FAR} to {as_it_ends}.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("before", "after"), [
    (f"Nothing failed again {SO_FAR}; it came to ", "."),
    ("It came to ", f", and nothing failed again {SO_FAR}.")
], ids=["a-clause-earlier", "a-clause-later"])
def test_a_so_far_in_another_clause_leaves_the_figure_its_own(before: str, after: str) -> None:
    # Only the figure's own clause speaks for it: a "so far" a clause away is
    # about something else.
    Scenario() \
        .given(
            figures := {SOME_LOSS_NAME: A_LOSS_STILL_ADDING_UP}
        ) \
        .when(
            lambda: written_in(f"{before}{{{SOME_LOSS_NAME}}}{after}", figures,
                               kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"{before}{A_LOSS_STILL_ADDING_UP.written}{after}")
        )


@pytest.mark.unit
def test_two_figures_so_far_in_one_clause_say_it_once_from_the_first() -> None:
    # One pass, left to right: the first meets a clause that has not said it
    # yet, and the second one that has. The comma inside the first ends no
    # clause.
    Scenario() \
        .given(
            figures := {SOME_LOSS_NAME: A_LOSS_STILL_ADDING_UP,
                        SOME_OTHER_LOSS_NAME: ANOTHER_LOSS_STILL_ADDING_UP}
        ) \
        .when(
            lambda: written_in(f"It came to {{{SOME_LOSS_NAME}}} and the refunds to "
                               f"{{{SOME_OTHER_LOSS_NAME}}}.", figures, kinds=SOME_KINDS,
                               day=DONT_CARE_DAY)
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
            figures := {FAILING_AFTER: Figure(given=some_rise, written=some_rise)}
        ) \
        .when(
            lambda: written_in(f"The rise in points was {{{FAILING_AFTER}}}.", figures,
                               kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(f"The rise in points was {some_rise}.")
        )


@pytest.mark.unit
def test_how_many_times_one_span_is_another_is_worked_out_to_the_second() -> None:
    # Counted in whole minutes, a minute and a half would be one time a minute.
    some_spans = {LONGER: Figure(given="1 minute 30 seconds", written=DONT_CARE_WRITTEN),
                  SHORTER: Figure(given="1 minute", written=DONT_CARE_WRITTEN)}

    Scenario() \
        .given(
            some_prose := f"It took {{{LONGER} / {SHORTER}}} as long."
        ) \
        .when(
            lambda: written_in(some_prose, some_spans, kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was("It took 1.5 times as long.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("said", "against"), [
    (f"{{{LEVEL_BEFORE}}} seconds", "ms"),
    (f"{{{LONGER} - {SHORTER}}} seconds", "minutes")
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
                                                SOME_FIGURES_WITH_UNITS, kinds=SOME_KINDS,
                                                day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was([(said, against)])
        )


@pytest.mark.unit
def test_units_against_their_figures_are_found_in_the_order_the_sentence_says_them() -> None:
    a_figure_misread = f"{{{LEVEL_BEFORE}}} seconds"
    a_working_misread = f"{{{LONGER} - {SHORTER}}} hours"

    Scenario() \
        .given(
            a_sentence := f"It took {a_figure_misread}, then {a_working_misread} more."
        ) \
        .when(
            lambda: units_against_their_figures(a_sentence, SOME_FIGURES_WITH_UNITS,
                                                kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was([(a_figure_misread, "ms"), (a_working_misread, "minutes")])
        )


@pytest.mark.unit
@pytest.mark.parametrize("said", [
    f"{{{LEVEL_BEFORE}}} ms",
    f"{{{SOME_COUNT_NAME}}} minutes",
    f"{{{FAILING_BEFORE}}} times",
    "{A9} seconds"
], ids=["the-same-unit", "a-figure-with-no-unit", "a-unit-of-another-measure",
        "a-name-nobody-gave"])
def test_a_unit_that_does_not_misread_its_figure_is_not_found(said: str) -> None:
    # The same unit is written once; a figure with none leaves the word after
    # it to the writer; a unit of something else is no reading of its scale.
    nothing_found: list[tuple[str, str]] = []

    Scenario() \
        .given(
            a_sentence := f"It was {said}."
        ) \
        .when(
            lambda: units_against_their_figures(a_sentence, SOME_FIGURES_WITH_UNITS,
                                                kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(nothing_found)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("working", "said"), [
    (f"{{{BEGAN} + {ENDED}}}", "an instant plus an instant"),
    (f"{{{FAILING_AFTER} / {LEVEL_AFTER}}}", "a share divided by a level"),
    (f"{{{SOME_COUNT_NAME} - {SHORTER}}}",
     f"{{{SOME_COUNT_NAME}}}, which cannot be worked with, minus a span")
], ids=["two-of-a-kind", "two-of-two-kinds", "one-of-no-kind"])
def test_a_working_two_kinds_do_not_allow_is_found_with_every_one_that_can_be(
        working: str, said: str) -> None:
    # Two instants have a span between them and no sum. The model is told what
    # it could have asked for, since it is the one to ask again.
    Scenario() \
        .given(
            a_sentence := f"It ended at {working}."
        ) \
        .when(
            lambda: workings_that_make_no_sense(a_sentence, SOME_FIGURES, kinds=SOME_KINDS)
        ) \
        .then(
            the_answer_was([(working, f"{said} works out to nothing - what can be worked out "
                                      f"is {WHAT_CAN_BE_WORKED_OUT}")])
        )


@pytest.mark.unit
def test_a_working_of_a_name_this_run_measured_nothing_for_is_held_to_its_kind() -> None:
    # The name is refused by the check on names; that the working could never be
    # is said beside it, by what the writer says the name measures.
    nothing_measured: Mapping[str, Figure] = {}
    a_sum_of_instants = f"{{{BEGAN} + {ENDED}}}"

    Scenario() \
        .given(
            a_sentence := f"It ran {{{LONGER} - {SHORTER}}}, to {a_sum_of_instants}."
        ) \
        .when(
            lambda: workings_that_make_no_sense(a_sentence, nothing_measured, kinds=SOME_KINDS)
        ) \
        .then(
            _found_only(a_sum_of_instants, saying="an instant plus an instant")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("larger", "smaller"), [
    (ENDED, BEGAN), (LONGER, SHORTER), (FAILING_AFTER, FAILING_BEFORE), (LEVEL_AFTER, LEVEL_BEFORE)
], ids=["two-instants", "two-spans", "two-shares", "two-levels"])
def test_a_difference_the_wrong_way_round_is_found_and_the_right_way_round_is_not(
        larger: str, smaller: str) -> None:
    # Broken for less than no time is the two figures the wrong way round. The
    # prose says which way a thing went, and the working says by how much.
    backwards = f"{{{smaller} - {larger}}}"

    Scenario() \
        .given(
            a_sentence := f"It moved by {{{larger} - {smaller}}}, or by {backwards}."
        ) \
        .when(
            lambda: workings_that_make_no_sense(a_sentence, SOME_FIGURES, kinds=SOME_KINDS)
        ) \
        .then(
            _found_only(backwards, saying=f"{{{smaller}}} is less than {{{larger}}}, so it comes "
                                          f"out below nothing")
        )


@pytest.mark.unit
@pytest.mark.parametrize("given", ["+Inf ms", "NaN ms"], ids=["infinity", "not-a-number"])
def test_a_working_from_a_level_that_is_no_number_is_found(given: str) -> None:
    # Prometheus answers +Inf or NaN for a ratio over nothing, and a level
    # averaged over such a minute is one too. Nothing can be worked out from
    # it, and working it out raised where it should have been sent back.
    the_working = f"{{{LEVEL_AFTER} - {LEVEL_BEFORE}}}"

    Scenario() \
        .given(
            some_levels := SOME_FIGURES | {
                LEVEL_AFTER: Figure(given=given, written=DONT_CARE_WRITTEN)}
        ) \
        .when(
            lambda: workings_that_make_no_sense(f"It rose by {the_working}.", some_levels,
                                                kinds=SOME_KINDS)
        ) \
        .then(
            the_answer_was([(the_working, f"{{{LEVEL_AFTER}}} is no number, and nothing can be "
                                          f"worked out from it")])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("divided", "by", "nothing"), [
    (LONGER, SHORTER, "less than a second"),
    (FAILING_AFTER, FAILING_BEFORE, "0.0%"),
    (LEVEL_AFTER, LEVEL_BEFORE, "0")
], ids=["a-span", "a-share", "a-level"])
def test_a_ratio_to_nothing_is_found(divided: str, by: str, nothing: str) -> None:
    # A shop that failed nothing before has no "how many times" to compare the
    # incident with, and a span shown as "less than a second" is none either.
    the_working = f"{{{divided} / {by}}}"

    Scenario() \
        .given(
            some_figures := SOME_FIGURES | {by: Figure(given=nothing, written=DONT_CARE_WRITTEN)}
        ) \
        .when(
            lambda: workings_that_make_no_sense(f"It was {the_working} as much.", some_figures,
                                                kinds=SOME_KINDS)
        ) \
        .then(
            the_answer_was([(the_working, f"{{{by}}} is nothing, and nothing divides by it")])
        )


@pytest.mark.unit
@pytest.mark.parametrize("working", [
    f"{{{BEGAN} + {BEGAN}}}",
    f"{{{SHORTER} - {LONGER}}}",
    f"{{{LONGER} / {LEVEL_BEFORE}}}",
    f"{{{LEVEL_AFTER} / {LEVEL_BEFORE}}}",
    f"{{{ENDED} - {BEGAN}}}"
], ids=["two-kinds-that-do-not-allow-it", "below-nothing", "two-kinds-apart", "from-no-number",
        "of-a-figure-this-run-lacks"])
def test_a_working_that_comes_to_nothing_is_left_as_written(working: str) -> None:
    # The check's to send back, never a guess.
    some_figures = SOME_FIGURES | {LEVEL_BEFORE: Figure(given="+Inf", written=DONT_CARE_WRITTEN)}
    del some_figures[ENDED]

    Scenario() \
        .given(
            some_prose := f"It was {working}."
        ) \
        .when(
            lambda: written_in(some_prose, some_figures, kinds=SOME_KINDS, day=DONT_CARE_DAY)
        ) \
        .then(
            the_answer_was(some_prose)
        )


@pytest.mark.unit
def test_the_names_a_sentence_uses_in_the_order_it_uses_them() -> None:
    Scenario() \
        .given(
            some_prose := "short by {A3} after { longer - shorter }, and by {A3} again"
        ) \
        .when(
            lambda: names_in(some_prose)
        ) \
        .then(
            the_answer_was(["A3", "longer", "shorter", "A3"])
        )


@pytest.mark.unit
def test_whatever_a_sentence_has_in_braces_is_found_once_in_the_order_it_is_written() -> None:
    Scenario() \
        .given(
            some_prose := "{longer} is {longer - shorter} over {}, {longer} of { a kind } {{A3}}"
        ) \
        .when(
            lambda: in_braces(some_prose)
        ) \
        .then(
            the_answer_was(["{longer}", "{longer - shorter}", "{}", "{ a kind }", "{{A3}}"])
        )


@pytest.mark.unit
@pytest.mark.parametrize("half_in_braces", ["{longer", "longer}"],
                         ids=["never-closed", "never-opened"])
def test_a_brace_without_its_other_is_found_with_the_word_beside_it(half_in_braces: str) -> None:
    # A fault quoting the brace alone would say nothing of where it stands.
    Scenario() \
        .given(
            some_prose := f"It ran {half_in_braces} than before."
        ) \
        .when(
            lambda: in_braces(some_prose)
        ) \
        .then(
            the_answer_was([half_in_braces])
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_name_and_a_brace", [
    "{longer}}", "{longer} }", "{{longer}", "{ {longer}", "{ {longer} }"
], ids=["one-after", "one-after-a-space", "one-before", "one-before-a-space", "a-pair-around"])
def test_a_brace_beside_a_name_is_found_with_it(a_name_and_a_brace: str) -> None:
    # Found apart, the name was a name and the brace a brace the evidence has too.
    Scenario() \
        .given(
            some_prose := f"It ran {a_name_and_a_brace} than before."
        ) \
        .when(
            lambda: in_braces(some_prose)
        ) \
        .then(
            the_answer_was([a_name_and_a_brace])
        )


@pytest.mark.unit
def test_braces_in_braces_are_found_whole_from_the_outermost() -> None:
    some_line = '{"left":{longer},"sku":{"id":12}}'

    Scenario() \
        .given(
            some_prose := f"It logged {some_line} throughout."
        ) \
        .when(
            lambda: in_braces(some_prose)
        ) \
        .then(
            the_answer_was([some_line])
        )


@pytest.mark.unit
def test_two_names_with_nothing_between_them_are_found_apart() -> None:
    Scenario() \
        .given(
            some_prose := "It ran {longer}{shorter}."
        ) \
        .when(
            lambda: in_braces(some_prose)
        ) \
        .then(
            the_answer_was(["{longer}", "{shorter}"])
        )


@pytest.mark.unit
def test_what_is_in_braces_and_names_nothing_is_what_nobody_gave() -> None:
    # A name and a working of two are held to the figures by rules of their own.
    some_words = "{the time it lasted}"
    dont_care_shown = ""

    Scenario() \
        .given(
            some_prose := f"{{longer}}, or {{longer - shorter}}, or {some_words}."
        ) \
        .when(
            lambda: braces_nobody_gave(some_prose, dont_care_shown, SOME_FIGURES)
        ) \
        .then(
            the_answer_was([some_words])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("shown", "quoted"), [
    ('ERROR {"detail":"no stock"}', '{"detail":"no stock"}'),
    ('ERROR {"detail":\n    "no stock"}', '{"detail": "no stock"}'),
    (f'ERROR {{"left":37 {{{LONGER}}},"sku":12 {{{SHORTER}}}}}', '{"left":37,"sku":12}'),
    ('+    raise Refused(f"{type(error).__name__}")', "{type(error).__name__}")
], ids=["as-it-was-shown", "on-one-line", "without-its-figures-names", "a-line-of-source"])
def test_what_the_evidence_holds_in_braces_may_be_quoted_back(shown: str, quoted: str) -> None:
    # The line was shown with each figure's name written after the figure, which
    # is no part of what the log says.
    nothing_found: list[str] = []

    Scenario() \
        .given(
            a_sentence_quoting_it := f"It logged {quoted} throughout."
        ) \
        .when(
            lambda: braces_nobody_gave(a_sentence_quoting_it, shown, SOME_FIGURES)
        ) \
        .then(
            the_answer_was(nothing_found)
        )


@pytest.mark.unit
def test_what_the_evidence_holds_in_braces_said_otherwise_is_what_nobody_gave() -> None:
    some_shown = 'ERROR {"detail":"no stock"}'
    not_what_it_says = '{"detail":"no stock left"}'

    Scenario() \
        .given(
            some_prose := f"It logged {not_what_it_says} throughout."
        ) \
        .when(
            lambda: braces_nobody_gave(some_prose, some_shown, SOME_FIGURES)
        ) \
        .then(
            the_answer_was([not_what_it_says])
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_name_and_a_brace", ["{longer}}", "{ {longer} }", "{ {longer}"],
                         ids=["one-after", "a-pair-around", "one-before"])
def test_a_brace_beside_a_name_is_no_quote_though_the_evidence_holds_braces(
        a_name_and_a_brace: str) -> None:
    # The figure went out with a brace beside it wherever the evidence had one of its
    # own, as a rule's selector does.
    some_shown = 'rate(requests{code=~"5.."}[1m]) over { 10 minutes {shorter} }'

    Scenario() \
        .given(
            some_prose := f"It ran for {a_name_and_a_brace}."
        ) \
        .when(
            lambda: braces_nobody_gave(some_prose, some_shown, SOME_FIGURES)
        ) \
        .then(
            the_answer_was([a_name_and_a_brace])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("quoted", "nobody_gave"), [
    ('{"ran":{longer},"waited":{shorter}}', []),
    ('{"ran":{shorter},"waited":{longer}}', ['{"ran":{shorter},"waited":{longer}}'])
], ids=["each-where-it-was", "each-where-the-other-was"])
def test_a_line_quoted_with_its_figures_named_is_the_line_only_as_it_stood(
        quoted: str, nobody_gave: list[str]) -> None:
    # The figures are written in where they are named, so what a reader gets is what
    # has to be the evidence's.
    ran_for, waited_for = SOME_FIGURES[LONGER].given, SOME_FIGURES[SHORTER].given
    some_shown = f'INFO {{"ran":{ran_for} {{longer}},"waited":{waited_for} {{shorter}}}}'

    Scenario() \
        .given(
            some_prose := f"It logged {quoted} throughout."
        ) \
        .when(
            lambda: braces_nobody_gave(some_prose, some_shown, SOME_FIGURES)
        ) \
        .then(
            the_answer_was(nobody_gave)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_line", [
    "{value:{width}}",
    '{"url":"/cart/{shopper_id}","code":404}'
], ids=["a-format", "a-route"])
def test_a_line_with_a_name_of_its_own_in_braces_is_quoted_as_it_stands(a_line: str) -> None:
    # The name is the line's own and no figure's, so it is there to be quoted.
    Scenario() \
        .given(
            some_shown := f"ERROR {a_line}"
        ) \
        .when(
            lambda: quotes_what_was_shown(a_line, some_shown, SOME_FIGURES)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("shown", "written"), [
    ('WARN {"left":0}', f"{{{SOME_COUNT_NAME}}}}}"),
    ("WARN bucket {0,1} is full", f"{{{{{SOME_COUNT_NAME}}}"),
    ('WARN "no stock for {0}"', f"{{{{{SOME_COUNT_NAME}}}}}")
], ids=["a-brace-after", "a-brace-before", "a-pair-around"])
def test_a_figure_with_braces_alone_beside_it_is_no_quote_whatever_the_evidence_holds(
        shown: str, written: str) -> None:
    # A small number stands beside a brace somewhere in almost any log, and the
    # figure went out with the brace: "Only 0} were left."
    a_count_of_none = {SOME_COUNT_NAME: Figure(given="0", written="0")}

    Scenario() \
        .when(
            lambda: quotes_what_was_shown(written, shown, a_count_of_none)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("shown", "written"), [
    (f'WARN {{"left":{SOME_COUNT.given}5}}', f'{{"left":{{{SOME_COUNT_NAME}}}'),
    (f'WARN {{"left":{SOME_COUNT.given}.5}}', f'{{"left":{{{SOME_COUNT_NAME}}}'),
    (f'WARN {{"left":1{SOME_COUNT.given}}}', f'"left":1{{{SOME_COUNT_NAME}}}}}'),
    (f'WARN {{"left":0.{SOME_COUNT.given}}}', f'"left":0.{{{SOME_COUNT_NAME}}}}}')
], ids=["its-start", "its-whole-part", "its-end", "its-decimals"])
def test_a_figure_that_is_part_of_a_longer_number_is_not_the_line_s(
        shown: str, written: str) -> None:
    Scenario() \
        .when(
            lambda: quotes_what_was_shown(written, shown, {SOME_COUNT_NAME: SOME_COUNT})
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize("the_rest", [',"sku":12}', " 14 times}"],
                         ids=["a-word-next", "a-number-next"])
def test_a_line_cut_short_after_a_figure_it_names_is_still_the_line(the_rest: str) -> None:
    the_line_s_start = f'{{"left":{{{SOME_COUNT_NAME}}}'

    Scenario() \
        .given(
            some_shown := f'WARN {{"left":{SOME_COUNT.given} {{{SOME_COUNT_NAME}}}{the_rest}'
        ) \
        .when(
            lambda: quotes_what_was_shown(the_line_s_start, some_shown,
                                          {SOME_COUNT_NAME: SOME_COUNT})
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize("given", ["10.244.0.17", "1.2.3"], ids=["an-address", "a-release"])
def test_a_figure_with_points_of_its_own_is_the_line_s_where_it_stood(given: str) -> None:
    # What bounds a figure is asked at its two ends, not around each number in it.
    some_quote = f'{{"seen":"{{{SOME_COUNT_NAME}}}"}}'
    the_figure = {SOME_COUNT_NAME: Figure(given=given, written=DONT_CARE_WRITTEN)}

    Scenario() \
        .given(
            some_shown := f'WARN {{"seen":"{given} {{{SOME_COUNT_NAME}}}"}}'
        ) \
        .when(
            lambda: quotes_what_was_shown(some_quote, some_shown, the_figure)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("in_the_line", "given"), [
    ("#", "37"),
    ("#%", "36.50%"),
    ("7 minutes # seconds", "7 minutes 12 seconds")
], ids=["a-count", "with-its-unit", "one-number-of-its-two"])
def test_a_repeated_line_is_quoted_with_the_figure_that_varied_named(
        in_the_line: str, given: str) -> None:
    # Shown once for all the times it was logged, a line has a # for each number
    # that was not the same in all of them, and the figures of it stand after it.
    some_quote = f'{{"seen":"{{{SOME_COUNT_NAME}}}"}}'
    the_figure = {SOME_COUNT_NAME: Figure(given=given, written=DONT_CARE_WRITTEN)}

    Scenario() \
        .given(
            some_shown := f'WARN {{"seen":"{in_the_line}"}} 14 times, up to {given}'
        ) \
        .when(
            lambda: quotes_what_was_shown(some_quote, some_shown, the_figure)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("shown", "written"), [
    ('+    note = f"{total - paid}"', "{total - paid}"),
    ('+    note = f"{total-paid}"', "{total - paid}"),
    (f'+    note = f"{{{LONGER} - paid}}"', f"{{{LONGER} - paid}}"),
    ("+  refund: {{ total - paid }}", "{{ total - paid }}"),
    ("+  image: shop:{{version}}", "{{version}}")
], ids=["a-working", "a-working-spaced-otherwise", "a-working-of-one-figure-and-a-word",
        "a-template-s-working", "a-template-s-name"])
def test_source_the_evidence_holds_is_quoted_and_names_no_figure(shown: str, written: str) -> None:
    # A diff's own arithmetic reads as a working of two figures, and was sent
    # back as one nobody could work out.
    Scenario() \
        .when(
            lambda: quotes_what_was_shown(written, shown, SOME_FIGURES)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize("written", [
    f"{{{LONGER} - {SHORTER}}}",
    f"{{{BEGAN} + {ENDED}}}",
    f"{{{{{LONGER} - {SHORTER}}}}}",
    f"{{{{{LONGER}}}}}",
    f"{{ {LONGER} }}"
], ids=["a-working", "a-working-that-makes-no-sense", "a-working-doubled", "a-name-doubled",
        "a-name-in-spaces"])
def test_what_names_figures_the_incident_gave_is_no_quote_whatever_the_evidence_holds(
        written: str) -> None:
    # It is worked out, or sent back: kept as text, a reader would meet the names
    # where the figure goes, and in doubled braces the figure is written in.
    Scenario() \
        .given(
            the_same_in_the_evidence := f'+    note = f"{written}"'
        ) \
        .when(
            lambda: quotes_what_was_shown(written, the_same_in_the_evidence, SOME_FIGURES)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("shown", "written"), [
    ('+    note = f"{total - paid}"', "{paid - total}"),
    ("The total {total} less what was paid {paid}.", "{total - paid}")
], ids=["the-other-way-round", "its-two-names-apart"])
def test_what_the_evidence_does_not_hold_is_no_quote(shown: str, written: str) -> None:
    # The evidence has both names, and not what the sentence makes of them: a quote
    # is the evidence's text whole.
    dont_care_figures: Mapping[str, Figure] = {}

    Scenario() \
        .when(
            lambda: quotes_what_was_shown(written, shown, dont_care_figures)
        ) \
        .then(
            the_answer_was(expected=False)
        )


def _found_only(working: str, *, saying: str) -> Assertion[list[tuple[str, str]]]:
    """That one working was found, `working`, for a reason that says `saying`."""
    return all_of(_found_exactly([working]), _said_why(saying))


def _found_exactly(expected: list[str]) -> Assertion[list[tuple[str, str]]]:
    def assertion(found: list[tuple[str, str]]) -> bool:
        if [working for working, _ in found] != expected:
            raise AssertionError(f"Expected the workings {expected} found, got {found}.")

        return True

    return assertion


def _said_why(expected: str) -> Assertion[list[tuple[str, str]]]:
    def assertion(found: list[tuple[str, str]]) -> bool:
        if not any(expected in why for _, why in found):
            raise AssertionError(f"Expected a working found because [{expected}], got {found}.")

        return True

    return assertion
