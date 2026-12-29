"""Runs written inline on a sheet: a word fpdf2 cannot break before is never
cut where a line runs out, and a word wider than a whole line is cut only at a
joint of its own.

Each case writes items one under another - each ending its line, so a word in
it lands at every place along one - and reads the file's text back.
"""

from __future__ import annotations

import io
from collections.abc import Sequence

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from postmortem_rendering.lines import Run
from postmortem_rendering.pdf.look import BODY, INK
from postmortem_rendering.pdf.pdf_sheet import LINE, PAGE_WIDTH, SIDE, TABLE_PT, TEXT_PT, WIDTH
from postmortem_rendering.pdf.pdf_text import Look, written
from pypdf import PdfReader

from postmortem_rendering_test.framework.assertions import (
    cut_only_after,
    never_cut_across_lines,
    on_paper,
)
from postmortem_rendering_test.framework.builders import a_blank_sheet
from postmortem_rendering_test.framework.paper import LEEWAY, baselines_on

# A column narrower than every word too wide for it below, and wide enough for
# all of a case's items to fit one page: a word cut across a page break reads,
# in the file's text, with the footer and the header between its pieces.
A_COLUMN = WIDTH / 2

# Ends an item: the next begins a line of its own.
_THE_LINE_ENDS = "\n"


@pytest.mark.unit
def test_a_label_that_does_not_fit_the_end_of_a_line_starts_the_next() -> None:
    # Each piece of a line is written apart, and one with no space in it - a
    # label, a time - was cut wherever the line ran out: "(A" on one line and
    # "I-1)" on the next. An item of every length puts the label at every
    # place along a line.
    some_items = [[Run(text=" ".join(["word"] * length) + " "), Run(text="AI-1"),
                   Run(text=_THE_LINE_ENDS)]
                  for length in range(1, 40)]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: written(some_sheet, LINE, _in_body(some_items, TEXT_PT))
        ) \
        .then(
            on_paper(some_sheet, never_cut_across_lines("AI-1")))


@pytest.mark.unit
def test_a_word_running_into_a_label_through_a_non_breaking_space_goes_on_with_it() -> None:
    # A non-breaking space is there to keep its two sides on one line, so the
    # word a line is measured to end on runs through it and into the label.
    some_items = [[Run(text=" ".join(["word"] * length) + " see\u00a0"), Run(text="AI-1"),
                   Run(text=" now" + _THE_LINE_ENDS)]
                  for length in range(1, 40)]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: written(some_sheet, LINE, _in_body(some_items, TEXT_PT))
        ) \
        .then(
            on_paper(some_sheet, never_cut_across_lines("see\u00a0AI-1")))


@pytest.mark.unit
def test_a_label_that_fits_the_end_of_a_line_only_in_its_margins_starts_the_next() -> None:
    # fpdf2 keeps a margin inside each side of what it writes, so a label with
    # room left for it and less than those two margins over was cut: "P" at
    # the end of a line and "R #1" on the next. Words a letter wide put the
    # label at every place along a line, finer than the margins.
    some_items = [[Run(text=" ".join(["word"] * length) + " " + "i" * narrow + " "),
                   Run(text="AI-1"), Run(text=_THE_LINE_ENDS)]
                  for length in range(1, 30) for narrow in range(1, 8)]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: written(some_sheet, LINE, _in_body(some_items, TEXT_PT))
        ) \
        .then(
            on_paper(some_sheet, never_cut_across_lines("AI-1")))


@pytest.mark.unit
def test_a_word_going_on_into_the_next_piece_breaks_a_line_only_where_it_does_not_fit() -> None:
    # The word is measured to see whether it fits what is left of the line,
    # and every piece after it was measured with it: "Agent:" came out 131 mm
    # wide and broke a line with room for it. An item of every length puts
    # the word at every place along the line.
    some_lengths = range(1, 15)
    some_items = [[Run(text=f"Before{length:02d} " + " ".join(["zed"] * length) + " "),
                   Run(text="AI-1"), Run(text=", "), Run(text="AI-1"),
                   Run(text=" " + " ".join(["zed"] * 24) + _THE_LINE_ENDS)]
                  for length in some_lengths]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: written(some_sheet, LINE, _in_body(some_items, TEXT_PT))
        ) \
        .then(
            on_paper(some_sheet, all_of(*(_set_level_with("AI-1", f"Before{length:02d}")
                                          for length in some_lengths))))


@pytest.mark.unit
def test_a_name_too_wide_for_its_column_breaks_only_after_an_underscore() -> None:
    # A lessons column is a third of the page wide, and a name wider than it
    # was cut wherever the line ran out: "record_purchase_deriving_the_mon" /
    # "th". Words of every length before it put the name at every place along
    # a line.
    some_name = "record_purchase_deriving_the_month_from_every_account_history"
    some_lengths = range(1, 12)
    some_items = [[Run(text=" ".join(["word"] * length) + f" {some_name} now" + _THE_LINE_ENDS)]
                  for length in some_lengths]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet(),
            calling(lambda: some_sheet.set_right_margin(PAGE_WIDTH - SIDE - A_COLUMN))
        ) \
        .when(
            lambda: written(some_sheet, LINE, _in_body(some_items, TABLE_PT))
        ) \
        .then(
            on_paper(some_sheet, cut_only_after(some_name, "_", times=len(some_lengths))))


@pytest.mark.unit
@pytest.mark.parametrize("some_word, joints", [
    ("src/" + "/".join(["io_shop_reconciliation"] * 4) + "/spend_summary.py:47", ("/",)),
    ("-".join(["9c1d4e7a"] * 10), ("-",)),
    ("tests/io_shop/test_" + "_".join(["spend_summary"] * 9) + ".py", ("/", "_"))
], ids=["path", "id", "path-whose-file-is-too-wide"])
def test_a_path_or_an_id_too_wide_for_its_column_breaks_only_at_its_own_joint(
        some_word: str, joints: tuple[str, ...]) -> None:
    # As a cell does. A path cut after an underscore splits a directory's or a
    # file's name, and an id cut wherever the line ran out splits a group - and
    # a reader copying either gets a token nobody has. A file's name wider than
    # a whole line is cut again, at the next joint it holds.
    some_lengths = range(1, 12)
    some_items = [[Run(text=" ".join(["word"] * length) + f" {some_word} now" + _THE_LINE_ENDS)]
                  for length in some_lengths]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet(),
            calling(lambda: some_sheet.set_right_margin(PAGE_WIDTH - SIDE - A_COLUMN))
        ) \
        .when(
            lambda: written(some_sheet, LINE, _in_body(some_items, TABLE_PT))
        ) \
        .then(
            on_paper(some_sheet, cut_only_after(some_word, *joints, times=len(some_lengths))))


def _in_body(items: Sequence[Sequence[Run]], size: float) -> list[tuple[Run, Look]]:
    """Every item's runs one after another, each set as body text is at
    `size` points."""
    return [(run, Look(BODY, "", size, INK, run.text)) for runs in items for run in runs]


def _set_level_with(later: str, earlier: str) -> Assertion[bytes]:
    """The first `later` set after `earlier` is set on the line `earlier` is on
    - so nothing broke the line between them."""
    def assertion(pdf: bytes) -> bool:
        set_at = [(text, number, baseline)
                  for number, page in enumerate(PdfReader(io.BytesIO(pdf)).pages)
                  for text, baseline in baselines_on(page)]
        first = next((place for place, (text, _, _) in enumerate(set_at) if earlier in text),
                     None)
        then = None if first is None else next(
            (place for place in range(first, len(set_at)) if later in set_at[place][0]), None)

        if first is None or then is None:
            raise AssertionError(f"Expected [{later}] set after [{earlier}], and the PDF sets "
                                 f"{[text for text, _, _ in set_at]}.")
        (_, page, baseline), (_, then_page, then_baseline) = set_at[first], set_at[then]
        if page != then_page or abs(baseline - then_baseline) > LEEWAY:
            raise AssertionError(f"Expected [{later}] on the line [{earlier}] is on, and it is "
                                 f"set on page {then_page + 1} at {then_baseline:.1f} points up, "
                                 f"against page {page + 1} at {baseline:.1f}.")

        return True

    return assertion
