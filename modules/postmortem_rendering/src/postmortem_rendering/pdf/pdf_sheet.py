"""The page every file Argus prints is set on: A4 with the agreed layout's
margins and type sizes, a running header from the second page on, and a footer
on every page carrying the document's own line - the postmortem's says when it
was written - and the page's number.

Internal to rendering, as are the text layout, the tables and the tiles set on
it: the postmortem's PDF and the executive synopsis's are made of them.
"""

from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from typing import Final, override

from fpdf import FPDF

from postmortem_rendering.pdf.look import BODY, CLOAK, INK, MONO, MUTED, RULE, with_the_typefaces

# A4, in millimetres, with the mock's margins.
PAGE_WIDTH: Final = 210.0
SIDE: Final = 18.0
TOP: Final = 17.0
WIDTH: Final = PAGE_WIDTH - 2 * SIDE
# Where a later page's content starts: under the running header's rule, with
# the mock's 8px of padding and 16px of gap.
BELOW_THE_HEADER: Final = TOP + 5.5 + 4.2

# Type sizes in points, each the mock's pixel size at 96 to the inch.
TEXT_PT: Final = 9.4
TABLE_PT: Final = 8.25
SMALL_PT: Final = 7.5
TINY_PT: Final = 6.75
LINE: Final = 5.0


class Sheet(FPDF):
    """A4 with the running header from the second page on, and a footer on
    every page carrying `foot` - the document's own line, which for the
    postmortem says when it was written - and the page's number.

    It also keeps the links inside the file: one per label a row goes by,
    which every citation of that label leads to and which lands where the row
    is drawn.
    """

    def __init__(self,
                 title: str,
                 incident_id: str,
                 foot: str,
                 labels: frozenset[str] = frozenset(),
                 addresses: Mapping[str, str] | None = None) -> None:
        super().__init__(format="A4")
        self.title_said = title
        self._title = title
        self._incident_id = incident_id
        self._foot = foot
        self.labels = labels
        self.addresses = dict(addresses or {})
        self._citations: dict[str, int] = {}

    def citation(self, label: str) -> int:
        """The link every citation of `label` goes by."""
        if label not in self._citations:
            self._citations[label] = self.add_link()
        return self._citations[label]

    def lands_at(self, label: str, page: int, y: float) -> None:
        """Lands the links citing `label` at `y` on `page`."""
        self.set_link(self.citation(label), y=y, page=page)

    @override
    def header(self) -> None:
        if self.page_no() == 1:
            return

        with self._from_the_side():
            self.set_y(TOP)
            self.set_text_color(*INK)
            self.set_font(BODY, "B", SMALL_PT)
            self.set_char_spacing(1.6)
            self.cell(16, 4, "ARGUS")
            self.set_char_spacing(0)
            self.set_font(MONO, "", SMALL_PT)
            id_width = self.get_string_width(self._incident_id)
            self.set_font(BODY, "", SMALL_PT)
            self.set_text_color(*MUTED)
            title_width = WIDTH - 16 - id_width - 3
            self.cell(title_width, 4, self._shortened(self._title, title_width - 3))
            self.set_font(MONO, "", SMALL_PT)
            self.cell(id_width, 4, self._incident_id, align="R")
            self._rule(TOP + 5.5, CLOAK, 0.3)
        # Under the header at the body's own margin, so a block the page broke
        # inside goes on at its indent.
        self.set_y(BELOW_THE_HEADER)

    @override
    def footer(self) -> None:
        with self._from_the_side():
            self.set_y(-15)
            self._rule(self.get_y(), RULE, 0.26)
            self.set_y(-13.5)
            self.set_font(BODY, "", 7.1)
            self.set_text_color(*MUTED)
            self.cell(WIDTH / 2, 4, self._foot)
            self.cell(WIDTH / 2, 4, f"Page {self.page_no()} of {{nb}}", align="R")

    @contextmanager
    def _from_the_side(self) -> Generator[None]:
        """Sets what is written inside it from the page's side margin. A page
        breaks wherever the body is, and the footer closing it and the header
        opening the next are written then - with the body's margin in force,
        which inside an indented block is the indent."""
        left = self.l_margin
        self.set_left_margin(SIDE)
        try:
            yield
        finally:
            self.set_left_margin(left)

    def _rule(self, y: float, colour: tuple[int, int, int], width: float) -> None:
        self.set_draw_color(*colour)
        self.set_line_width(width)
        self.line(SIDE, y, SIDE + WIDTH, y)

    def _shortened(self, text: str, width: float) -> str:
        if self.get_string_width(text) <= width:
            return text
        while text and self.get_string_width(f"{text}…") > width:
            text = text[:-1]
        return f"{text.rstrip()}…"


def a_sheet(pdf: Sheet) -> Sheet:
    """`pdf` set up as every file Argus prints is: A4 with its margins, its
    typefaces, Argus as its creator, English as its language, and its first page
    begun."""
    pdf.set_margins(SIDE, TOP, SIDE)
    pdf.set_auto_page_break(auto=True, margin=20)
    with_the_typefaces(pdf)
    pdf.set_title(pdf.title_said)
    # What a screen reader picks its voice by.
    pdf.set_lang("en")
    pdf.set_creator("Argus")
    pdf.add_page()

    return pdf
