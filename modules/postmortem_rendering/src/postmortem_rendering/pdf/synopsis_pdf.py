"""The executive synopsis printed: the file its Slack message links to.

Printed in the postmortem's own look, by the same layout code, so the two
files read as one set - the same masthead and mark, headings, figure tiles and
ruled tables.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from fpdf.fonts import FontFace

from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.pdf.look import BODY
from postmortem_rendering.pdf.pdf_sheet import Sheet, a_sheet
from postmortem_rendering.pdf.pdf_tables import NUMBER, TIME, Cell, a_table
from postmortem_rendering.pdf.pdf_text import (
    a_heading,
    a_masthead,
    a_paragraph,
    a_term,
    an_item,
    quiet,
)
from postmortem_rendering.pdf.pdf_tiles import tiles
from postmortem_rendering.section_keys import SynopsisPartKey
from postmortem_rendering.synopsis import HumanCost, SynopsisLines

_STRONG: Final = FontFace(family=BODY, emphasis="BOLD")


def synopsis_as_pdf(synopsis: SynopsisLines) -> bytes:
    """The executive synopsis as a PDF in the postmortem's own look - its
    masthead and mark, its headings, its figure tiles and its ruled tables -
    each part in the order the synopsis reads, then the full postmortem's
    address, printed as well as linked."""
    pdf = a_sheet(Sheet(synopsis.title.said, synopsis.incident_id,
                        "Argus executive synopsis"))

    a_masthead(pdf, "EXECUTIVE SYNOPSIS", synopsis.incident_id, synopsis.title.said)

    for key, heading in synopsis.headings.items():
        a_heading(pdf, heading)
        _PARTS[key](pdf, synopsis)

    if synopsis.postmortem_at is not None:
        pdf.ln(3)
        a_term(pdf, "Full postmortem",
               Line(runs=(Run(text=synopsis.postmortem_at, role=Role.LINK,
                              address=synopsis.postmortem_at),)),
               label_width=28.0)

    return bytes(pdf.output())


def _the_human_cost(pdf: Sheet, cost: HumanCost) -> None:
    """Each title's people, minutes and cost at its band's midpoint with the
    range, the total under them in bold, and what the figures rest on beneath -
    or only what is said in place of a cost, where there is none."""
    rows: list[list[Cell]] = [
        [(row.title, None, None), (str(row.people), TIME, None), (row.minutes, TIME, None),
         (row.midpoint or "not priced", TIME, None), (row.range or "", TIME, None)]
        for row in cost.rows]
    if cost.total is not None:
        total = cost.total
        rows.append([(total.title, _STRONG, None), (str(total.people), NUMBER, None),
                     (total.minutes, NUMBER, None),
                     (total.midpoint or "not priced", NUMBER, None),
                     (total.range or "", NUMBER, None)])
    if rows:
        a_table(pdf, ["Title", "People", "Minutes", "Cost (midpoint)", "Range"], rows,
                widths=(58, 18, 22, 32, 44), align=["L", "R", "R", "R", "R"])
    for note in cost.notes:
        quiet(pdf, note)


def _the_synopsis_overview(pdf: Sheet, synopsis: SynopsisLines) -> None:
    a_paragraph(pdf, synopsis.overview)


def _the_synopsis_window(pdf: Sheet, synopsis: SynopsisLines) -> None:
    a_paragraph(pdf, synopsis.window)


def _the_synopsis_impact(pdf: Sheet, synopsis: SynopsisLines) -> None:
    tiles(pdf, synopsis.impact)


def _the_synopsis_resolution(pdf: Sheet, synopsis: SynopsisLines) -> None:
    for said in synopsis.resolution:
        an_item(pdf, [Run(text=said)])


def _the_synopsis_human_cost(pdf: Sheet, synopsis: SynopsisLines) -> None:
    _the_human_cost(pdf, synopsis.human_cost)


# How each part of the synopsis is printed, by the key `the_synopsis` names it
# by - each its own, so no part is printed as another's.
_PARTS: Final[dict[SynopsisPartKey, Callable[[Sheet, SynopsisLines], None]]] = {
    SynopsisPartKey.OVERVIEW: _the_synopsis_overview,
    SynopsisPartKey.WHEN: _the_synopsis_window,
    SynopsisPartKey.IMPACT: _the_synopsis_impact,
    SynopsisPartKey.RESOLUTION: _the_synopsis_resolution,
    SynopsisPartKey.HUMAN_COST: _the_synopsis_human_cost
}

# A part with no way to be printed would be a KeyError when a synopsis is
# made: refused as this module is imported instead.
if set(_PARTS) != set(SynopsisPartKey):
    raise TypeError(f"the PDF has no way to print the synopsis's parts "
                    f"{sorted(str(key) for key in set(SynopsisPartKey) - set(_PARTS))}")
