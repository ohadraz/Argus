"""Figures set on a sheet in bordered tiles across the page, each above what
it is and the note under that.

Internal to rendering: the postmortem's impact and response effort, and the
executive synopsis's impact, are set in them.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Final

from postmortem_rendering.impact import Card
from postmortem_rendering.pdf.look import BODY, INK, MONO, MUTED, RULE
from postmortem_rendering.pdf.pdf_sheet import SIDE, WIDTH, Sheet
from postmortem_rendering.wrapping import the_lines_wrapped

# Type sizes in points, each the mock's pixel size at 96 to the inch.
_FIGURE_PT: Final = 10.5
# The smallest a row of figures is set at to keep each on one line.
_SMALLEST_FIGURE_PT: Final = 8.0


def tiles(pdf: Sheet, cards: Sequence[Card]) -> None:
    """The figures across in bordered tiles, each above what it is, and under
    that, quieter, its note - every tile as tall as the tallest, each part
    wrapping inside it."""
    gap, pad_x, pad_y = 2.1, 2.4, 1.9
    width = (WIDTH - gap * (len(cards) - 1)) / len(cards)
    inside = width - 2 * pad_x
    # Each part's face, size, leading and colour, in the order a card says them.
    looks = ((MONO, _figures_size(pdf, cards, inside), 5.6, INK), (BODY, 7.1, 3.4, MUTED),
             (BODY, 6.4, 3.1, MUTED))
    said = [(_A_SPAN_S_BREAKS.sub(_NO_BREAK, card.value), card.label, card.note or "")
            for card in cards]

    depths = []
    for part, (face, size, leading, _) in enumerate(looks):
        pdf.set_font(face, "", size)
        depths.append(max(_lines_needed(pdf, inside, parts[part], leading) for parts in said)
                      * leading)
    height = 2 * pad_y + sum(depths)
    if pdf.will_page_break(height + 2):
        pdf.add_page()

    top = pdf.get_y()
    pdf.set_draw_color(*RULE)
    pdf.set_line_width(0.26)
    for place, parts in enumerate(said):
        x = SIDE + place * (width + gap)
        pdf.rect(x, top, width, height)
        y = top + pad_y
        for text, (face, size, leading, colour), depth in zip(parts, looks, depths, strict=True):
            if text:
                pdf.set_xy(x + pad_x, y)
                pdf.set_font(face, "", size)
                pdf.set_text_color(*colour)
                pdf.multi_cell(inside, leading, text, align="L")
            y += depth
    pdf.set_text_color(*INK)
    pdf.set_xy(SIDE, top + height + 2)


# The spaces between a span's parts - "7d 0h 0m 33s" - which a tile too narrow
# for "at least" and the span breaks after "at least" rather than at: "7d 0h 0m"
# over "33s" reads as two spans.
_A_SPAN_S_BREAKS: Final = re.compile(r"(?<=\d[dhm]) (?=\d)")

# A space no line breaks at.
_NO_BREAK: Final = "\u00a0"


def _figures_size(pdf: Sheet, cards: Sequence[Card], width: float) -> float:
    """The largest size, down to a floor, at which every card's figure fits
    `width` on one line - one size for the row, so the figures read as a set,
    and each whole, since "0.899 to" over "0.459" reads as two figures. Past
    the floor a figure wraps rather than shrinking out of reading."""
    # The width a cell sets text in, inside the margin fpdf keeps at each side.
    room = width - 2 * pdf.c_margin
    size = _FIGURE_PT
    while size > _SMALLEST_FIGURE_PT:
        pdf.set_font(MONO, "", size)
        if all(pdf.get_string_width(card.value) <= room for card in cards):
            break
        size -= 0.25
    return max(size, _SMALLEST_FIGURE_PT)


def _lines_needed(pdf: Sheet, width: float, text: str, leading: float) -> int:
    """How many lines `text` wraps to at `width` in the font in force - none
    for no text."""
    if not text:
        return 0
    return len(the_lines_wrapped(
        pdf.multi_cell(width, leading, text, dry_run=True, output="LINES")))
