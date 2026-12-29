"""Tables set on a sheet: every word and link a row held, wherever the pages
cut it; a citation in a cell a link that lands on its row; a word too wide
for its cell cut only at a joint of its own.

Each case sets one table and reads the file's text back, whitespace collapsed -
a line the PDF wrapped is still the line it was - and, where a link is the
claim, where it goes or lands.
"""

from __future__ import annotations

import io

import pytest
from argus_testkit import Assertion, Scenario, calling
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.pdf.look import CLOAK
from postmortem_rendering.pdf.pdf_tables import (
    NUMBER,
    Cell,
    Table,
    a_table,
    how_much_of_a_table_starts,
)
from postmortem_rendering.pdf.pdf_text import a_heading
from pypdf import PdfReader
from pypdf.generic import ContentStream

from postmortem_rendering_test.framework.assertions import (
    a_link_lands_on,
    cut_only_after,
    it_says,
    it_says_all,
    on_one_page,
    on_paper,
    set_lower_than,
)
from postmortem_rendering_test.framework.builders import (
    SOME_DEPLOYED_REVISION,
    SOME_REPOSITORY_ADDRESS,
    a_blank_sheet,
)
from postmortem_rendering_test.framework.paper import links_out, pages_of, text_of

# A label's column and a row's words beside it, as the rows of Supporting
# information are set.
A_LABEL_AND_ITS_ROW = (16, 158)
# A label's column and an action item's beside it, as the action items are set.
A_LABEL_AND_AN_ITEM = (13, 48)
# The action items' label column, as `pdf.py` sets it, and the rest of the
# page's width in two columns.
AN_ITEM_S_LABEL_AND_TWO_COLUMNS = (13, 100, 61)
# The hypotheses' label and summary columns, as `pdf.py` sets them, and their
# confidence and result as one column beside them.
THE_HYPOTHESES_COLUMNS = (18, 86, 70)

# How far down the first page a heading is set when a masthead is above it.
PART_WAY_DOWN_A_PAGE = 80.0


@pytest.mark.unit
def test_a_row_taller_than_a_page_goes_on_onto_the_next_and_still_lands() -> None:
    # What Code-Fix read in the source has run to thirteen thousand characters:
    # a row no page holds. It goes on onto the next, and a citation of it still
    # lands where it begins.
    some_reading = Line(runs=(Run(text="The categoriser does not lowercase. "
                                       + "It reads the vocabulary as written. " * 400),))

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, [_a_row_citing("F1"),
                                               [("F1", NUMBER, None), some_reading]],
                            widths=A_LABEL_AND_ITS_ROW, landings=[(), ("F1",)])
        ) \
        .then(
            on_paper(some_sheet, a_link_lands_on("F1 The categoriser does not lowercase.")))


@pytest.mark.unit
def test_a_plain_cell_taller_than_a_page_goes_on_onto_the_next_and_still_lands() -> None:
    # A cell of plain text, under headings repeated on the page it goes on to.
    some_summary = "A flag change on account pages. " + "It divided by zero. " * 700

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, ["Label", "Summary"],
                            [_a_row_citing("C1"),
                             [("C1", NUMBER, None), (some_summary, None, None)]],
                            widths=A_LABEL_AND_ITS_ROW, landings=[(), ("C1",)])
        ) \
        .then(
            on_paper(some_sheet, a_link_lands_on("C1 A flag change on account pages.")))


@pytest.mark.unit
def test_a_row_taller_than_a_page_keeps_every_line_and_every_link_it_had() -> None:
    # A deployment's diff, its revision named in its first line and its last -
    # a page apart. Each line is still there, and the revision opens from both.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"
    some_diff = Line(runs=(
        Run(text="Deployment of revision "),
        Run(text=SOME_DEPLOYED_REVISION, role=Role.LINK, address=commit),
        Run(text=".\n" + "\n".join(f"  +  key{line}: value" for line in range(150)) + "\nEnd of "),
        Run(text=SOME_DEPLOYED_REVISION, role=Role.LINK, address=commit),
        Run(text=".")))

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, [[("D1", NUMBER, None), some_diff]],
                            widths=A_LABEL_AND_ITS_ROW)
        ) \
        .then(
            on_paper(some_sheet, it_says_all("key0: value", "key75: value", "key149: value"),
                     _links_out_to(commit, times=2)))


@pytest.mark.unit
def test_a_row_taller_than_a_page_keeps_each_word_once_however_it_is_spaced() -> None:
    # A model can write a non-breaking space or a soft hyphen, which the PDF
    # prints as a plain space or not at all. A row cut across pages still keeps
    # every word it held, once each.
    some_words = [f"w{number:04d}" for number in range(700)]
    some_reading = Line(runs=(Run(text=" ".join(f"{word}\u00a0ok hy\u00adphen"
                                                for word in some_words)),))

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, [[("F1", NUMBER, None), some_reading]],
                            widths=A_LABEL_AND_ITS_ROW)
        ) \
        .then(
            on_paper(some_sheet, _it_says_each_once(*some_words)))


@pytest.mark.unit
def test_a_soft_hyphen_in_a_cited_line_is_not_printed() -> None:
    # A soft hyphen only says where a word may break. The font draws it as a
    # hyphen, so a line written into its cell character by character would
    # print one in the middle of the word.
    some_reading = Line(runs=(Run(text="The two services co\u00adoperate."),))

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, [[("F1", NUMBER, None), some_reading]],
                            widths=A_LABEL_AND_ITS_ROW)
        ) \
        .then(
            on_paper(some_sheet, it_says("The two services cooperate.")))


@pytest.mark.unit
def test_a_line_too_long_for_one_line_of_its_cell_wraps_inside_it() -> None:
    # Written in by hand rather than by the table, so it has to break where the
    # table would have - with its citation, on the last line, still a link.
    some_item = Line(runs=(
        Run(text="Add a deploy-time check that every scrape selector still names a port the "
                 "service exposes, so a rename fails the rollout instead of silently blinding "
                 "monitoring, as "),
        Run(text="C7", role=Role.CITATION, address="C7"),
        Run(text=" warned.")))
    some_candidate: list[Cell] = [("C7", NUMBER, None),
                                  ("A flag change on account pages", None, None)]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, [[("AI-1", NUMBER, None), some_item],
                                               some_candidate],
                            widths=A_LABEL_AND_AN_ITEM, landings=[(), ("C7",)])
        ) \
        .then(
            on_paper(some_sheet, set_lower_than("warned.", "Add a deploy-time check"),
                     a_link_lands_on("C7 A flag change on account pages")))


@pytest.mark.unit
def test_a_line_quoting_code_is_printed_whole_without_its_backticks() -> None:
    # The quote is set apart as code with its backticks left out, and the line
    # is measured and written from those words - measured with the backticks
    # still in, each one cost a character off the line's end.
    some_item = Line(runs=(Run(text="Pin `categoriser.model` to v1 until purchases recover.",
                               role=Role.PROSE),))

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, [[("AI-1", NUMBER, None), some_item]],
                            widths=A_LABEL_AND_AN_ITEM)
        ) \
        .then(
            on_paper(some_sheet,
                     it_says("AI-1 Pin categoriser.model to v1 until purchases recover.")))


@pytest.mark.unit
def test_no_cell_is_painted_over_the_words_written_into_it() -> None:
    # A line is written into the cell the table leaves for it; a table that
    # then fills the cell paints the words out, and the column reads empty
    # while the file still holds every word of it. A section's heading leaves
    # the fill colour its own.
    Scenario() \
        .given(
            some_sheet := a_blank_sheet(),
            calling(lambda: some_sheet.set_fill_color(*CLOAK))
        ) \
        .when(
            lambda: a_table(some_sheet, ["Number", "Item"],
                            [[("AI-1", NUMBER, None),
                              Line(runs=(Run(text="Guard the divisor."),))]],
                            widths=A_LABEL_AND_AN_ITEM)
        ) \
        .then(
            on_paper(some_sheet, _nothing_set_is_painted_over()))


@pytest.mark.unit
def test_a_table_running_onto_another_page_names_its_columns_there_too() -> None:
    some_headings = ["Number", "Item", "Tracking"]
    some_numbers = range(1, 81)
    some_rows: list[list[Cell]] = [[(f"AI-{number}", NUMBER, None), ("dont care", None, None),
                                    ("dont care", None, None)]
                                   for number in some_numbers]

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, some_headings, some_rows,
                            widths=AN_ITEM_S_LABEL_AND_TWO_COLUMNS)
        ) \
        .then(
            on_paper(some_sheet, _the_page_with(f"AI-{some_numbers[-1]}",
                                                also_says=some_headings[-1])))


@pytest.mark.unit
def test_a_first_row_too_tall_to_follow_its_heading_on_any_page_begins_under_it() -> None:
    # Fifty-six lines: too many to sit under a section heading even at the top
    # of a page, and too few for the table to cut the row - so it went whole
    # to a page after its heading's, wherever the heading was set.
    some_heading = "Hypotheses considered"
    some_headings = ["Label", "Summary", "Result"]
    some_table = Table(some_headings,
                       [[("C1", NUMBER, None), ("Zband", None, None),
                         ("\n".join(f"step{line}" for line in range(56)), None, None)]],
                       widths=THE_HYPOTHESES_COLUMNS)

    Scenario() \
        .given(
            some_sheet := a_blank_sheet(),
            calling(lambda: some_sheet.set_y(PART_WAY_DOWN_A_PAGE)),
            calling(lambda: a_heading(some_sheet, some_heading,
                                      keep_with=how_much_of_a_table_starts(some_sheet,
                                                                           some_table)))
        ) \
        .when(
            lambda: a_table(some_sheet, *some_table)
        ) \
        .then(
            on_paper(some_sheet, on_one_page(some_heading, "Zband")))


@pytest.mark.unit
def test_a_name_too_wide_for_its_cell_breaks_only_at_its_joints() -> None:
    # As one in running text does. A table's cell cut a name wherever its line
    # ran out: "tests/io_shop/test_spend_summ" / "ary.py against the merged fix".
    # Words of every length before it put the name at every place along a line.
    some_name = "tests/io_shop/test_" + "_".join(["spend_summary"] * 9) + ".py"
    some_lengths = range(1, 12)

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, _rows_naming(some_name, some_lengths),
                            widths=A_LABEL_AND_AN_ITEM)
        ) \
        .then(
            on_paper(some_sheet, cut_only_after(some_name, "/", "_", times=len(some_lengths))))


@pytest.mark.unit
def test_a_path_too_wide_for_its_cell_keeps_its_file_s_name_whole() -> None:
    # A cell cut "src/io_shop/spend_summary.py:47" after "spend_", and a reader
    # copying it got a file nobody has. Cut after a "/", the file's name stays
    # whole and the two pieces join where they visibly do.
    some_path = "src/" + "/".join(["io_shop_reconciliation"] * 4) + "/spend_summary.py:47"
    some_lengths = range(1, 12)

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, _rows_naming(some_path, some_lengths),
                            widths=A_LABEL_AND_AN_ITEM)
        ) \
        .then(
            on_paper(some_sheet, cut_only_after(some_path, "/", times=len(some_lengths))))


@pytest.mark.unit
def test_an_id_too_wide_for_its_cell_is_cut_between_its_groups() -> None:
    # A cell cut an incident's id inside its last group: "...-8000-000" /
    # "00000fee1". Cut at a hyphen, each group stays whole.
    some_id = "-".join(["9c1d4e7a"] * 14)
    some_lengths = range(1, 12)

    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: a_table(some_sheet, None, _rows_naming(some_id, some_lengths),
                            widths=A_LABEL_AND_AN_ITEM)
        ) \
        .then(
            on_paper(some_sheet, cut_only_after(some_id, "-", times=len(some_lengths))))


def _a_row_citing(label: str) -> list[Cell]:
    """A row whose one line is a citation of `label`, and nothing else - so
    some link in the file leads to the row `label` names."""
    return [("dont care", None, None),
            Line(runs=(Run(text=label, role=Role.CITATION, address=label),))]


def _rows_naming(word: str, lengths: range) -> list[list[Cell]]:
    """Rows whose lines each name `word` after a different number of words, so
    it lands at every place along a cell's line."""
    return [[(f"AI-{length}", NUMBER, None),
             Line(runs=(Run(text=" ".join(["word"] * length) + f" {word} now"),))]
            for length in lengths]


def _links_out_to(address: str, times: int) -> Assertion[bytes]:
    """The file links out to `address` `times` times, and no more."""
    def assertion(pdf: bytes) -> bool:
        found = links_out(pdf).count(address)

        if found != times:
            raise AssertionError(f"Expected {times} links out to {address}, and the PDF "
                                 f"has {found}.")

        return True

    return assertion


def _it_says_each_once(*expected: str) -> Assertion[bytes]:
    """Each is said exactly once - none lost, none said twice."""
    def assertion(pdf: bytes) -> bool:
        text = text_of(pdf)
        wrong = {said: text.count(said) for said in expected if text.count(said) != 1}

        if wrong:
            raise AssertionError(f"Expected each of {len(expected)} words said once, and "
                                 f"{len(wrong)} are not, by how often each is: {wrong}")

        return True

    return assertion


def _nothing_set_is_painted_over() -> Assertion[bytes]:
    """No filled shape is drawn, later in a page, over where a piece of text
    was set on it - which the text read back cannot show, since words painted
    out are still in the file.

    Where each piece of text is set is where `Td` moves to; a filled shape is
    each rectangle `re` lays out before the fill that paints them."""
    def assertion(pdf: bytes) -> bool:
        reader = PdfReader(io.BytesIO(pdf))
        covered: list[tuple[int, float, float]] = []

        for number, page in enumerate(reader.pages, start=1):
            texts: list[tuple[float, float]] = []
            rectangles: list[tuple[float, float, float, float]] = []
            for operands, operator in ContentStream(page.get_contents(), reader).operations:
                if operator == b"Td":
                    texts.append((float(operands[0]), float(operands[1])))
                elif operator == b"re":
                    x, y, width, height = (float(each) for each in operands)
                    rectangles.append((min(x, x + width), max(x, x + width),
                                       min(y, y + height), max(y, y + height)))
                elif operator in (b"f", b"F", b"f*", b"B", b"B*"):
                    covered += [(number, x, y) for x, y in texts
                                for left, right, bottom, top in rectangles
                                if left <= x <= right and bottom <= y <= top]
                    rectangles = []
                elif operator in (b"S", b"n"):
                    rectangles = []

        if covered:
            raise AssertionError(f"Expected no text painted over once set, and text set at "
                                 f"(page, x, y) {covered} is.")

        return True

    return assertion


def _the_page_with(marker: str, also_says: str) -> Assertion[bytes]:
    """Whichever case the layout sets it in: a table's headings are set in
    capitals, and the words are what is asked after."""
    def assertion(pdf: bytes) -> bool:
        pages = pages_of(pdf)
        holding = [page for page in pages if marker in page]

        if len(pages) < 2:
            raise AssertionError(f"Expected the table to run onto another page, "
                                 f"and the PDF has {len(pages)}.")

        if not holding or also_says.casefold() not in holding[-1].casefold():
            raise AssertionError(f"Expected the page with [{marker}] to say [{also_says}], "
                                 f"and it reads: {holding[-1] if holding else 'no such page'}")

        return True

    return assertion
