"""Tables set on a sheet: ruled across between their rows, their headings
repeated on every page they run onto, a cell that cites a label written into
it run by run so the citation is a link - and a row no page holds cut into
rows that go on from one another, between the lines it is written in.

Internal to rendering: the postmortem's PDF and the executive synopsis's set
their tables with it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from itertools import accumulate, pairwise
from typing import Final, NamedTuple, override

from fpdf.enums import TableBordersLayout, TableBorderStyle, TableCellStyle
from fpdf.fonts import FontFace
from fpdf.util import Padding

from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.pdf.look import BODY, INK, LINK, MONO, MUTED, RULE
from postmortem_rendering.pdf.pdf_sheet import BELOW_THE_HEADER, TABLE_PT, TINY_PT, Sheet
from postmortem_rendering.pdf.pdf_text import (
    A_HEADING,
    BREAKS,
    JOINTS,
    SOFT_HYPHEN,
    cited_runs,
    fits_a_page_under_its_heading,
    where_it_leads,
)
from postmortem_rendering.wrapping import the_lines_wrapped

# A cell's text, how it is set, and where it links - `None` for each of the
# last two where it is plain body text going nowhere. Or a line of body text
# that may cite a label, which a table cell cannot set a part of as a link -
# so the table leaves the cell empty, and the line is written into it after.
type Cell = tuple[str, FontFace | None, str | None] | Line


class Table(NamedTuple):
    """A table as `a_table` sets it, worked out from the document both for
    what sets it and for the heading kept with its start. `under_a_heading` is
    how tall the heading it is set straight under is - a section's, unless it
    says otherwise, and nothing where something else comes between."""

    headings: Sequence[str] | None
    rows: Sequence[Sequence[Cell]]
    widths: Sequence[float]
    align: Sequence[str] | None = None
    landings: Sequence[tuple[str, ...]] = ()
    under_a_heading: float = A_HEADING


_CELL_LINE: Final = 4.2
_CELL_PADDING: Final = Padding(top=1.2, right=2.1, bottom=1.2, left=0)

TIME: Final = FontFace(family=MONO, size_pt=TABLE_PT * 0.95)
NUMBER: Final = FontFace(family=MONO, emphasis="BOLD", size_pt=TABLE_PT * 0.95)


class _RuledAcross(TableBordersLayout):
    """Rules between rows only, the one under the headings in ink as the agreed
    layout draws it, the rest in the light rule colour.

    Asked for each cell's borders as the cell is drawn, with the page at its
    row's top and its left edge, it is also the one place that knows where a
    cell is. So it keeps where each row under the headings was drawn - `tops`,
    its page and top by its place among them - and writes each line in `lines`
    into its cell there and then, so the line is read in its cell's place.

    A row that goes on from the one above it (`going_on`) - the rest of a row
    no page holds - has no rule between it and that one.
    """

    def __init__(self, pdf: Sheet, lines: dict[tuple[int, int], tuple[Line, float]],
                 going_on: frozenset[int] = frozenset()) -> None:
        self._pdf = pdf
        self._lines = lines
        self._going_on = going_on
        self.tops: dict[int, tuple[int, float]] = {}

    @override
    def cell_style_getter(self, row_idx: int, col_idx: int, col_pos: int,
                          num_heading_rows: int, num_rows: int, num_col_idx: int,
                          num_col_pos: int) -> TableCellStyle:
        if row_idx >= num_heading_rows:
            body_row = row_idx - num_heading_rows
            if col_idx == 0:
                self.tops[body_row] = (self._pdf.page, self._pdf.y)
            if (body_row, col_idx) in self._lines:
                line, width = self._lines[body_row, col_idx]
                _a_line_in_a_cell(self._pdf, line, width)

        under_the_headings = num_heading_rows > 0 and row_idx == num_heading_rows - 1
        body_row = row_idx - num_heading_rows
        return TableCellStyle(
            left=False,
            right=False,
            top=row_idx > 0 and row_idx != num_heading_rows and body_row not in self._going_on,
            bottom=(TableBorderStyle(thickness=0.26, color=INK) if under_the_headings
                    else row_idx < num_rows - 1 and body_row + 1 not in self._going_on))


def a_table(pdf: Sheet, headings: Sequence[str] | None, rows: Sequence[Sequence[Cell]],
            widths: Sequence[float], align: Sequence[str] | None = None,
            landings: Sequence[tuple[str, ...]] = (), under_a_heading: float = 0.0) -> None:
    """A table ruled across between its rows, its headings small and
    capitalised over an ink rule and repeated on every page it runs onto - or
    a table with no headings where `headings` is `None`. `widths` are in
    millimetres; `align` sets each column, left where it is not given;
    `landings` are the labels each row goes by, none for a row without one;
    `under_a_heading` how tall the heading it is set straight under is, which
    its first row has to fit under to be set whole - nothing for none.

    A cell given as a line is left empty, as tall as the line needs, and the
    line written into it as its row is drawn.

    The fill colour is put back to the default first, because the table fills
    every cell in any other: it takes the colour in force as its own, and the
    fill comes after the line written into the cell, painting it out.

    A table draws no row across two pages, and refuses one taller than a page,
    so a row that tall is set as rows that go on from one another
    (`_as_the_pages_hold_them`), its labels landing on the first."""
    pdf.set_font(BODY, "", TABLE_PT)
    pdf.set_text_color(*INK)
    pdf.set_draw_color(*RULE)
    pdf.set_fill_color(pdf.DEFAULT_FILL_COLOR)
    pdf.set_line_width(0.26)
    aligned = list(align) if align else ["L"] * len(widths)
    rows = [_cited_cells(pdf, cells) for cells in rows]
    pieces = _as_the_pages_hold_them(pdf, rows, widths, under_headings=headings is not None,
                                     under_a_heading=under_a_heading)
    starts = list(accumulate((len(each) for each in pieces[:-1]), initial=0))
    rows = [piece for each in pieces for piece in each]
    layout = _RuledAcross(pdf, {(place, column): (cell, widths[column])
                                for place, cells in enumerate(rows)
                                for column, cell in enumerate(cells)
                                if isinstance(cell, Line)},
                          going_on=frozenset(start + later
                                             for start, each in zip(starts, pieces, strict=True)
                                             for later in range(1, len(each))))
    with pdf.table(col_widths=tuple(widths), width=sum(widths), align="LEFT",
                   text_align="LEFT", v_align="TOP", line_height=_CELL_LINE,
                   borders_layout=layout, padding=_CELL_PADDING,
                   first_row_as_headings=headings is not None,
                   headings_style=FontFace(family=BODY, emphasis="BOLD", size_pt=TINY_PT,
                                           color=MUTED)) as table:
        if headings is not None:
            heading_row = table.row()
            for heading, side in zip(headings, aligned, strict=True):
                heading_row.cell(heading.upper(), align=side)
        for cells in rows:
            row = table.row(min_height=max(
                (_A_ROW + _CELL_LINE * _how_many_lines(pdf, cell, width)
                 for cell, width in zip(cells, widths, strict=True) if isinstance(cell, Line)),
                default=None))
            for cell, side in zip(cells, aligned, strict=True):
                if isinstance(cell, Line):
                    row.cell("", align=side)
                else:
                    text, style, address = cell
                    row.cell(text, style=style, link=address, align=side)

    for place, labels in enumerate(landings):
        for label in labels:
            pdf.lands_at(label, *layout.tops[starts[place]])
    pdf.ln(1.5)


def how_much_of_a_table_starts(pdf: Sheet, table: Table) -> float:
    """How much of a table the heading it is set straight under is kept with:
    its headings and its first row whole, where they fit a page under that
    heading, and otherwise its headings and the fewest lines a row cut across
    pages begins with, and a line to spare - and nothing for a table under no
    heading of its own.

    Measured in the face the table is set in, which `a_table` puts in force
    before it measures and whatever was set before it may have left
    otherwise."""
    if not table.rows or not table.under_a_heading:
        return 0.0
    pdf.set_font(BODY, "", TABLE_PT)
    headings = _A_ROW + _CELL_LINE if table.headings is not None else 0.0
    whole = headings + _how_tall_a_row_is(pdf, _cited_cells(pdf, table.rows[0]), table.widths)
    if fits_a_page_under_its_heading(pdf, whole, table.under_a_heading):
        return whole
    return headings + _A_ROW + _CELL_LINE * (_FEWEST_LINES_BEGUN + 1)


def _as_the_pages_hold_them(pdf: Sheet, rows: Sequence[Sequence[Cell]],
                            widths: Sequence[float],
                            *,
                            under_headings: bool,
                            under_a_heading: float = 0.0) -> list[list[list[Cell]]]:
    """Each row as the rows the pages hold it in: itself, where it fits on the
    page it begins on or on a fresh one, and otherwise cut - its first piece
    as many lines as the room left where it begins, so whatever is set above
    it is not left alone at the foot of a page, and each piece after it as
    many as a fresh page holds below the running header and the headings the
    table repeats there.

    Where each row begins is followed down the pages as the table will set
    them, a row going to a fresh page where it does not fit the room left. A
    first piece with room for too few lines is not begun there: the row
    starts on the next page instead.

    The first row of a table set straight under a heading `under_a_heading`
    tall goes to a fresh page only where it would fit one under that heading -
    the test the heading was kept with it by (`how_much_of_a_table_starts`).
    Sent to a fresh page it could not follow its heading on, it would leave
    the heading over nothing."""
    headings = _A_ROW + _CELL_LINE if under_headings else 0.0
    bottom = pdf.h - pdf.b_margin
    fresh = BELOW_THE_HEADER + headings
    most = _lines_in(bottom - fresh)
    at = pdf.y + headings
    placed = []

    for place, cells in enumerate(rows):
        tall = _how_tall_a_row_is(pdf, cells, widths)
        if at + tall <= bottom:
            at += tall
            placed.append([list(cells)])
            continue
        if (fits_a_page_under_its_heading(pdf, headings + tall, under_a_heading)
                if under_a_heading and place == 0 else tall <= bottom - fresh):
            at = fresh + tall
            placed.append([list(cells)])
            continue

        room = _lines_in(bottom - at)
        first = room if room >= _FEWEST_LINES_BEGUN else most
        cut = [_cut(pdf, cell, width, first, most)
               for cell, width in zip(cells, widths, strict=True)]
        pieces = [[parts[place] if place < len(parts) else _NOTHING for parts in cut]
                  for place in range(max(len(parts) for parts in cut))]
        last = max(_how_many_lines(pdf, cell, width)
                   for cell, width in zip(pieces[-1], widths, strict=True))
        at = fresh + _A_ROW + _CELL_LINE * last
        placed.append(pieces)

    return placed


def _how_tall_a_row_is(pdf: Sheet, cells: Sequence[Cell], widths: Sequence[float]) -> float:
    """How tall a row is set whole: its tallest cell's lines, in the font in
    force, and the row's own padding."""
    return _A_ROW + _CELL_LINE * max((_how_many_lines(pdf, cell, width)
                                      for cell, width in zip(cells, widths, strict=True)),
                                     default=1)


# A row's own height besides its lines: the cell's padding above and below.
_A_ROW: Final = _CELL_PADDING.top + _CELL_PADDING.bottom

# The fewest lines a row taller than a page begins with at the foot of one.
_FEWEST_LINES_BEGUN: Final = 3

# What a cell holds below its last piece, in a row that goes on from its own.
_NOTHING: Final[Cell] = ("", None, None)


def _lines_in(room: float) -> int:
    """How many lines of a cell fit in `room` millimetres, with one to spare."""
    return max(1, int((room - _A_ROW - _CELL_LINE) // _CELL_LINE))


def _how_many_lines(pdf: Sheet, cell: Cell, width: float) -> int:
    """How many lines a cell `width` wide holds its text in: a line as it is
    written into its cell (`_where_the_lines_lie`), any other as the table sets
    it, in the face it is set in."""
    if isinstance(cell, Line):
        return len(_where_the_lines_lie(pdf, cell.said, width))

    text, style, _ = cell
    _set_in(pdf, style)
    lines = len(_cell_lines(pdf, text, width))
    pdf.set_font(BODY, "", TABLE_PT)
    return lines


def _cut(pdf: Sheet, cell: Cell, width: float, first: int, most: int) -> list[Cell]:
    """A cell `width` wide as pieces: the first of at most `first` lines, each
    after of at most `most` - or itself, where it fits in the first. A run cut
    in two is two runs going where the one went.

    A line is cut between the lines it is written in. Any other cell the table
    sets itself, so each piece of it is the longest the table is measured to
    set in its lines, ending where a line may break - and the pieces put back
    together are the cell less the one space or line break between each two,
    whatever the table's lines make of the characters in them."""
    if isinstance(cell, Line):
        spans = _where_the_lines_lie(pdf, cell.said, width)
        if len(spans) <= first:
            return [cell]

        bounds = [0, *range(first, len(spans), most), len(spans)]
        return [_a_piece_of(cell, spans[start][0], spans[end - 1][1])
                for start, end in pairwise(bounds)]

    text = cell[0]
    pieces: list[Cell] = []
    begins, fits = 0, first

    while _how_many_lines(pdf, rest := _a_piece_of(cell, begins, len(text)), width) > fits:
        ends = _the_most_that_fits(text, begins, len(text),
                                   _fitting(pdf, cell, width, begins, fits))
        pieces.append(_a_piece_of(cell, begins, ends))
        begins = ends + 1 if text[ends:ends + 1] in BREAKS else ends
        fits = most

    return [*pieces, rest]


def _fitting(pdf: Sheet, cell: Cell, width: float, begins: int,
             fits: int) -> Callable[[int], bool]:
    """Whether the piece of a cell from `begins` to a place in it is set in
    `fits` lines or fewer."""
    return lambda ends: _how_many_lines(pdf, _a_piece_of(cell, begins, ends), width) <= fits


def _where_the_lines_lie(pdf: Sheet, text: str, width: float) -> list[tuple[int, int]]:
    """Where in `text` each line a cell `width` wide writes it in, in body
    text, begins and ends: a line break ends one, and otherwise each is the
    longest measured to fit across the cell, ending before a space where one
    leaves it fitting.

    Measured rather than looked for: the lines fpdf2 hands back are not the
    text's own characters - a non-breaking space comes back a plain one, a
    soft hyphen dropped or a hyphen - and a line looked for by its characters
    is a line not found. Measured as wide as it is written, each piece its
    characters' widths added up. A line's height, where it is cut and what is
    written on each of its lines all come from here, so the three agree."""
    pdf.set_font(BODY, "", TABLE_PT)
    # The room across the cell as the table leaves it: less its padding, and
    # the cell margin on the left, the side with none.
    room = width - _CELL_PADDING.left - _CELL_PADDING.right - pdf.c_margin
    # How far across each place in the text is from its start: each character
    # measured once, so a piece is measured without being read again. A soft
    # hyphen takes no room, being left out where the line is written.
    wide = {character: 0.0 if character == SOFT_HYPHEN else pdf.get_string_width(character)
            for character in set(text)}
    across = list(accumulate((wide[character] for character in text), initial=0.0))

    def fitting(begins: int) -> Callable[[int], bool]:
        return lambda ends: across[ends] - across[begins] <= room

    spans: list[tuple[int, int]] = []
    paragraph = 0
    for said in text.split("\n"):
        begins, ends_by = paragraph, paragraph + len(said)
        while not fitting(begins)(ends_by):
            ends = _the_most_that_fits(text, begins, ends_by, fitting(begins))
            spans.append((begins, ends))
            begins = ends + 1 if text[ends:ends + 1] == " " else ends
        spans.append((begins, ends_by))
        paragraph = ends_by + 1

    return spans


def _the_most_that_fits(text: str, begins: int, ends_by: int,
                        fitting: Callable[[int], bool]) -> int:
    """Where the longest piece of `text` from `begins`, and ending by
    `ends_by`, that is `fitting` ends: before the last space or line break
    that leaves it fitting, or - where a word alone is wider than the cell -
    just after the last joint in it that does (`JOINTS`, in the order they
    are preferred): a path at a "/", so the file's name stays whole; an id or
    a slug at a "-", between its groups; a name in code at a "_", as inline
    text cuts one. Each part still reads as one, and a reader copying it puts
    the two back together where they visibly join. Only a part still wider
    than the cell is cut wherever the measure says.

    The longest is found by doubling a reach until it no longer fits and then
    halving between the two, so a cell many pages long is measured in pieces
    near the size of one rather than whole at every step."""
    shortest, reach = begins + 1, _A_FIRST_REACH
    while begins + reach < ends_by and fitting(begins + reach):
        shortest, reach = begins + reach, reach * 2

    longest = min(begins + reach, ends_by)
    while shortest < longest:
        middle = (shortest + longest + 1) // 2
        if fitting(middle):
            shortest = middle
        else:
            longest = middle - 1

    if text[shortest:shortest + 1] in BREAKS:
        return shortest

    space = max(text.rfind(each, begins, shortest) for each in BREAKS)
    if space > begins:
        return space

    for joint in JOINTS:
        # Past the piece's first character, so no piece is a joint alone.
        at = text.rfind(joint, begins, shortest)
        if at > begins:
            return at + 1

    return shortest


# How far a piece is first reached for, in characters, before the reach doubles.
_A_FIRST_REACH: Final = 256


def _set_in(pdf: Sheet, style: FontFace | None) -> None:
    """The face a plain cell is set in: its own style's, over the table's body."""
    if style is None:
        pdf.set_font(BODY, "", TABLE_PT)
        return

    pdf.set_font(style.family or BODY,
                 style.emphasis.style if style.emphasis else "",
                 style.size_pt or TABLE_PT)


def _a_piece_of(cell: Cell, begins: int, ends: int) -> Cell:
    """The part of a cell between two places in its text - a line's runs each
    kept with its role and address, and only where it has any of that part."""
    if not isinstance(cell, Line):
        text, style, address = cell
        return text[begins:ends], style, address

    runs = []
    at = 0
    for run in cell.runs:
        piece = run.text[max(begins - at, 0):max(ends - at, 0)]
        if piece:
            runs.append(run.model_copy(update={"text": piece}))
        at += len(run.text)

    return Line(runs=tuple(runs))


def _cell_lines(pdf: Sheet, text: str, width: float) -> list[str]:
    """`text` broken into the lines a table cell `width` wide breaks it into,
    in the font in force."""
    return the_lines_wrapped(
        pdf.multi_cell(width, _CELL_LINE, text, max_line_height=_CELL_LINE,
                       padding=_CELL_PADDING, dry_run=True, output="LINES"))


def _cited_cells(pdf: Sheet, cells: Sequence[Cell]) -> list[Cell]:
    """A row's cells, each line among them as `cited_runs` gives its runs - so
    a line is measured, cut and written as the one text, and a quote's
    backticks, left out of what is written, are left out of what is measured."""
    return [Line(runs=tuple(cited_runs(pdf, cell.runs))) if isinstance(cell, Line) else cell
            for cell in cells]


def _a_line_in_a_cell(pdf: Sheet, line: Line, width: float) -> None:
    """A line written in body text into the cell the table left for it, from
    the cell's top left corner where the page is now: broken where the table
    would have broken it, and set run by run, so a citation in it is a link -
    its runs already cited, as the table measured them (`_cited_cells`). The
    page is left where it was found."""
    x, top = pdf.x, pdf.y
    pdf.set_font(BODY, "", TABLE_PT)
    text = line.said
    spans = _where_the_lines_lie(pdf, text, width)
    runs: list[tuple[int, Run]] = []
    start = 0
    for run in line.runs:
        runs.append((start, run))
        start += len(run.text)

    # The table sets a cell's text in from the left by the cell margin, there
    # being no padding on that side; each piece here is set flush against the
    # one before it.
    left, margin = x + pdf.c_margin, pdf.c_margin
    pdf.c_margin = 0
    for place, (begins, ends) in enumerate(spans):
        pdf.set_xy(left, top + _CELL_PADDING.top + place * _CELL_LINE)
        for at, run in runs:
            piece = text[max(at, begins):min(at + len(run.text), ends)].replace(SOFT_HYPHEN, "")
            if not piece:
                continue
            # Code in the body face, as the line was measured in, and set apart
            # by its colour alone.
            pdf.set_text_color(*(LINK if run.role in (Role.CITATION, Role.LINK)
                                 else MUTED if run.role is Role.CODE else INK))
            pdf.cell(pdf.get_string_width(piece), _CELL_LINE, piece,
                     link=where_it_leads(pdf, run))
    pdf.c_margin = margin
    pdf.set_text_color(*INK)
    pdf.set_xy(x, top)
