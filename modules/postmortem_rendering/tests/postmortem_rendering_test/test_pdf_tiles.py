"""Figures set on a sheet in tiles: each figure whole on one line, and every
part of a card inside its tile.

Each case sets one row of tiles and reads the file's text back - and where
the claim is where text is set, where each piece of it is.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario
from postmortem_rendering.impact import Card
from postmortem_rendering.pdf.pdf_tiles import tiles

from postmortem_rendering_test.framework.assertions import (
    a_cell_reads,
    everything_set_inside_the_margins,
    it_reads_in_order,
    nothing_set_over_other_text,
    on_paper,
    set_on_one_line,
)
from postmortem_rendering_test.framework.builders import a_blank_sheet

# The series the alert watches, got worse - its figure, what it is and its
# note, as `impact` words a series that fell from 0.8994 to 0.45943 against a
# line of 0.8.
THE_SERIES_FIGURE = "0.899 to 0.459"
THE_SERIES_LABEL = "what the alert watches, before onset and while broken on average"
THE_SERIES_NOTE = "worst minute 0.391; the rule's line is 0.8"


@pytest.mark.unit
def test_a_card_prints_its_figure_its_label_and_its_note_inside_the_card() -> None:
    # The figure is the comparison that makes it harm, and what supports it
    # is a note of its own under the label, rather than more figures in it.
    # The five cards an impact sets when the series alone was measured.
    some_cards = [Card(value="29m 0s", label="onset until back to normal"),
                  Card(value="not measured by the metrics", label="peak error rate"),
                  Card(value="not counted by the metrics", label="requests failed"),
                  Card(value=THE_SERIES_FIGURE, label=THE_SERIES_LABEL, note=THE_SERIES_NOTE),
                  Card(value="not estimated", label="customer loss (estimated)")]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: tiles(some_sheet, some_cards)
        ) \
        .then(
            on_paper(some_sheet,
                     it_reads_in_order(THE_SERIES_FIGURE, "what the alert watches",
                                       THE_SERIES_NOTE),
                     nothing_set_over_other_text(),
                     everything_set_inside_the_margins()))


@pytest.mark.unit
def test_a_card_s_figure_is_printed_whole_on_one_line_however_many_cards_share_the_row() -> None:
    # Five cards - errors rose, and the series the alert watches got worse too
    # - leave each too narrow for "0.899 to 0.459" at the figures' own size,
    # and a figure broken after "to" reads as two.
    some_cards = [Card(value="29m 0s", label="onset until back to normal"),
                  Card(value="33.9%", label="peak error rate"),
                  Card(value="4,210", label="requests failed"),
                  Card(value=THE_SERIES_FIGURE, label=THE_SERIES_LABEL,
                       note="worst minute 0.391"),
                  Card(value="1,736.68 USD", label="customer loss (estimated)")]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: tiles(some_sheet, some_cards)
        ) \
        .then(
            on_paper(some_sheet, set_on_one_line(THE_SERIES_FIGURE)))


@pytest.mark.unit
def test_a_span_too_wide_for_its_tile_beside_at_least_breaks_after_at_least() -> None:
    # "at least 7d 0h 0m 33s" was too wide for the first of five tiles at the
    # figures' smallest size, and broke before its seconds: "at least 7d 0h 0m"
    # over "33s" reads as two spans.
    some_cards = [Card(value="at least 7d 0h 0m 33s",
                       label="since onset, still not back to normal"),
                  Card(value="33.9%", label="peak error rate"),
                  Card(value="4,210", label="requests failed"),
                  Card(value=THE_SERIES_FIGURE, label=THE_SERIES_LABEL,
                       note="worst minute 0.391"),
                  Card(value="at least 1,736.68 USD", label="customer loss (estimated)")]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: tiles(some_sheet, some_cards)
        ) \
        .then(
            on_paper(some_sheet, a_cell_reads("7d 0h 0m 33s")))
