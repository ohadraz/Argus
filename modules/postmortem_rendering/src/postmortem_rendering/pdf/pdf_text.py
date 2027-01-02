"""Text set on a sheet: the masthead every file Argus prints opens with,
headings, labelled terms, paragraphs, notes and bulleted items - and runs
written inline, each in what its role looks like, a word never cut where a
line runs out unless it is wider than a whole line.

Internal to rendering: the postmortem's PDF, the executive synopsis's and the
tables set in them are written with it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from itertools import accumulate
from pathlib import Path
from typing import Final, NamedTuple

from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.pdf.look import BODY, CLOAK, DISPLAY, INK, LINK, MONO, MUTED
from postmortem_rendering.pdf.pdf_sheet import (
    BELOW_THE_HEADER,
    LINE,
    SIDE,
    SMALL_PT,
    TABLE_PT,
    TEXT_PT,
    TOP,
    WIDTH,
    Sheet,
)

_PACKAGE: Final = Path(__file__).parent
_LOGO: Final = _PACKAGE / "assets" / "argus.jpg"
_LOGO_SIDE: Final = 32.0

# Type sizes in points, each the mock's pixel size at 96 to the inch.
_TITLE_PT: Final = 18.0
_HEADING_PT: Final = 11.25
# A note set beside the figures, and the height of each of its lines.
_QUIET_PT: Final = 7.9
_QUIET_LINE: Final = 4.0

_BULLET: Final = "•"


def a_masthead(pdf: Sheet, kind: str, incident_id: str, title: str,
               beside: Sequence[tuple[str, Line]] = (), *,
               under_the_rule: float = 2.0) -> None:
    """What the document is and which incident, the title, and Argus's mark in
    the corner - the head every file Argus prints opens with. `beside` are
    terms set under the title, in the column beside the mark; a teal rule
    closes the head, and what follows it is set `under_the_rule` millimetres
    under it."""
    left_width = WIDTH - _LOGO_SIDE - 5.3
    logo_x = SIDE + WIDTH - _LOGO_SIDE

    pdf.image(str(_LOGO), x=logo_x, y=TOP, w=_LOGO_SIDE, h=_LOGO_SIDE)
    pdf.set_draw_color(*CLOAK)
    pdf.set_line_width(0.4)
    pdf.rect(logo_x, TOP, _LOGO_SIDE, _LOGO_SIDE, round_corners=True, corner_radius=0.8)

    pdf.set_right_margin(SIDE + WIDTH - left_width)
    pdf.set_xy(SIDE, TOP + 1)
    _furniture(pdf, kind, 1.0)
    pdf.ln(7)
    _furniture(pdf, "INCIDENT", 0.6)
    pdf.set_font(MONO, "", TABLE_PT)
    pdf.set_text_color(*INK)
    pdf.cell(0, 4, f" {incident_id}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font(DISPLAY, "", _TITLE_PT)
    pdf.multi_cell(left_width, 8, title, align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4.5)
    for label, line in beside:
        a_term(pdf, label, line)
    pdf.set_right_margin(SIDE)

    rule_y = max(pdf.get_y(), TOP + _LOGO_SIDE) + 6
    pdf.set_draw_color(*CLOAK)
    pdf.set_line_width(0.4)
    pdf.line(SIDE, rule_y, SIDE + WIDTH, rule_y)
    pdf.set_y(rule_y + under_the_rule)


def _furniture(pdf: Sheet, text: str, spacing: float) -> None:
    """A small capitalised label the layout prints, not the document."""
    pdf.set_font(BODY, "B", SMALL_PT)
    pdf.set_text_color(*MUTED)
    pdf.set_char_spacing(spacing)
    written(pdf, 4, [a_label(text, SMALL_PT)])
    pdf.set_char_spacing(0)


def a_term(pdf: Sheet, label: str, line: Line, label_width: float = 19.0) -> None:
    """A labelled row: the label in its column, the line wrapping beside it."""
    left = pdf.l_margin
    pdf.set_x(left)
    pdf.set_font(BODY, "", TABLE_PT)
    pdf.set_text_color(*MUTED)
    pdf.cell(label_width, 4.6, label)
    pdf.set_left_margin(left + label_width)
    inline(pdf, line.runs, TABLE_PT, 4.6)
    pdf.ln(5.6)
    pdf.set_left_margin(left)


# A section's heading: the space above it, the height of its line, and the space under it.
_ABOVE_A_HEADING: Final = 6.0
_A_HEADING_S_LINE: Final = 5.2
_UNDER_A_HEADING: Final = 2.0
# How tall it is set, all three.
A_HEADING: Final = _ABOVE_A_HEADING + _A_HEADING_S_LINE + _UNDER_A_HEADING


def a_heading(pdf: Sheet, heading: str, keep_with: float = 0.0) -> None:
    """A section's heading, a teal square before it, kept with what follows -
    at least the start of it, or `keep_with` millimetres of it where the
    section cannot break before then - and with no space above it where it
    opens a page."""
    if pdf.will_page_break(max(26.0, A_HEADING + keep_with)):
        pdf.add_page()
    if pdf.get_y() > BELOW_THE_HEADER + 0.5:
        pdf.ln(_ABOVE_A_HEADING)
    y = pdf.get_y()
    pdf.set_fill_color(*CLOAK)
    pdf.rect(SIDE, y + 1.5, 2.1, 2.1, style="F")
    pdf.set_x(SIDE + 4.2)
    pdf.set_font(DISPLAY, "", _HEADING_PT)
    pdf.set_text_color(*INK)
    pdf.cell(0, _A_HEADING_S_LINE, heading, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(_UNDER_A_HEADING)


def fits_a_page_under_its_heading(pdf: Sheet, tall: float, heading: float = A_HEADING) -> bool:
    """Whether a section `tall` fits a fresh page under a heading `heading`
    tall - the one test both where the heading breaks and how the lessons are
    set rest on, so the lessons are set across the page exactly where their
    heading could not be kept with them."""
    return tall <= pdf.h - pdf.b_margin - BELOW_THE_HEADER - heading


def a_subheading(pdf: Sheet, heading: str, space_above: float = 3.6,
                 keep_with: float = 0.0) -> None:
    """A heading inside a section, set at the body's size so it is never
    smaller than what it introduces, and kept close to it - on a fresh page
    where `keep_with` millimetres of what it heads would not follow it on this
    one, and would on a whole one, and with no space above it where it opens
    a page. Nothing kept where `keep_with` is nothing: a lessons column is set
    beside others, and its heading cannot leave them."""
    tall = a_subheading_s_height(space_above) + keep_with
    if keep_with and pdf.will_page_break(tall) and fits_a_page_under_its_heading(pdf, tall, 0.0):
        pdf.add_page()
    if pdf.get_y() > BELOW_THE_HEADER + 0.5:
        pdf.ln(space_above)
    pdf.set_x(pdf.l_margin)
    pdf.set_font(BODY, "B", TEXT_PT)
    pdf.set_text_color(*INK)
    pdf.cell(0, LINE, heading, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1.0)


def a_subheading_s_height(space_above: float = 3.6) -> float:
    """How tall a subheading is set: the space above it, its line, and the
    space under it - worked out from the space its call gives it, so what is
    kept with it and the table under it measure the one heading."""
    return space_above + LINE + 1.0


def cited_runs(pdf: Sheet, runs: Sequence[Run]) -> Iterator[Run]:
    """The runs with every label the prose cites cut out as a citation of the
    row it names, and every revision it names - and the proposed fix - as a
    link to where it opens."""
    for run in runs:
        yield from (run.with_references(pdf.labels, pdf.addresses) if run.role is Role.PROSE
                    else (run,))


def where_it_leads(pdf: Sheet, run: Run) -> str | int:
    """Where a run leads: a citation to its row, a link to its address, and
    anything else nowhere."""
    if run.role is Role.CITATION and run.address:
        return pdf.citation(run.address)
    return run.address or ""


def inline(pdf: Sheet, runs: Sequence[Run], size: float, height: float) -> None:
    """Runs written inline, wrapping at the margins in force, each set in what
    its role looks like."""
    written(pdf, height, [(run, _the_look_of(run, size)) for run in cited_runs(pdf, runs)])
    pdf.set_text_color(*INK)


class Look(NamedTuple):
    """How a run is set inline: its face, style, size and colour, and its
    words as they are written."""

    family: str
    style: str
    size: float
    colour: tuple[int, int, int]
    text: str


def _the_look_of(run: Run, size: float) -> Look:
    """A run of body text as its role looks at `size` points."""
    match run.role:
        case Role.CODE:
            return Look(MONO, "", size * 0.9, INK, run.text)
        case Role.STRONG | Role.EMPHASIS | Role.TO_STATE | Role.STATUS:
            return Look(BODY, "B", size, INK, run.text)
        case Role.FROM_STATE:
            return Look(BODY, "S", size, MUTED, run.text)
        case Role.QUOTE:
            return Look(BODY, "", size, INK, f"“{run.text}”")
        case Role.LINK | Role.CITATION:
            return Look(BODY, "", size, LINK, run.text)
        case Role.PLAIN | Role.PROSE | Role.NARRATION | Role.MOMENT:
            return Look(BODY, "", size, INK, run.text)


def written(pdf: Sheet, height: float, runs: Sequence[tuple[Run, Look]]) -> None:
    """Runs written inline, wrapping at the margins in force, each in its own
    look - and a word that does not fit what is left of a line starting the
    next one, whole.

    fpdf2 wraps a run at the spaces in it, and a word it cannot break before -
    the first of a run, or one going on into the next run - it cuts wherever
    the line runs out: "(A" on one line and "I-2)" on the next. So each such
    word is measured where it begins, across every run it goes on into and
    each in its own face, as a table's cell measures a word: a soft hyphen
    takes no room and a non-breaking space joins rather than parts.

    A word wider than a whole line is cut, and only after a joint in it - a
    path's "/", an id's "-", a code name's "_" (`_where_each_piece_ends`) -
    whose parts each still read as one: so each part is measured as a word
    is, the joint ending it. A part wider than a whole line is left to fpdf2
    to cut.

    The one place inline text is written, a label of the layout's own
    included: a caller writing a run itself writes it with nothing measuring
    its first word, which is how a label under a check came to be cut."""
    said = "".join(look.text for _, look in runs)
    begins = list(accumulate((len(look.text) for _, look in runs), initial=0))
    ends = _where_each_piece_ends(pdf, runs, begins, said)

    for place, (run, look) in enumerate(runs):
        start, end = begins[place], begins[place + 1]
        # Where a word fpdf2 cannot break before begins in this run: at its
        # start, and after its last break where the word goes on past it -
        # and each part of a word too wide for a line.
        last = max(said.rfind(each, start, end) for each in BREAKS) + 1
        checks = {at for at in {start, last}
                  if start <= at < end and _a_word_begins_at(said, at)
                  and (at == start or _the_end_of_the_word(said, at) > end)}
        checks |= {at for at in ends if start <= at < end}

        so_far = start
        for at in [*sorted(checks), end]:
            if at > so_far:
                _set_as(pdf, look)
                pdf.write(height, said[so_far:at], link=where_it_leads(pdf, run))
            if at < end:
                _room_for(pdf, height,
                          _how_wide(pdf, runs, begins, at,
                                    ends.get(at, _the_end_of_the_word(said, at))))
            so_far = at


def _where_each_piece_ends(pdf: Sheet, runs: Sequence[tuple[Run, Look]],
                           begins: Sequence[int], said: str) -> dict[int, int]:
    """Where each part of a word too wide for a whole line begins in `said`,
    and where it ends: just after a joint in the word, or where the word does.
    The word is parted at the first of `JOINTS` it holds - a path at its
    "/"s, so the file's name stays whole - and a part still too wide at the
    next. A word that fits a line has no parts."""
    room = pdf.w - pdf.l_margin - pdf.r_margin - 2 * pdf.c_margin
    parts: dict[int, int] = {}
    for word in re.finditer(r"[^ \n]+", said):
        starts = _where_the_parts_begin(pdf, runs, begins, said, *word.span(), room, JOINTS)
        if len(starts) > 1:
            parts |= dict(zip(starts, [*starts[1:], word.end()], strict=True))
    return parts


def _where_the_parts_begin(pdf: Sheet, runs: Sequence[tuple[Run, Look]],
                           begins: Sequence[int], said: str, start: int, end: int,
                           room: float, joints: Sequence[str]) -> list[int]:
    """Where each part of `said` from `start` to `end` begins: the whole of it
    where it fits `room` or no joint is left to part it at, and otherwise its
    pieces after each of the first of `joints` in it, each parted again at the
    joints after that one."""
    if not joints or _how_wide(pdf, runs, begins, start, end) <= room:
        return [start]

    piece_starts = [start, *(start + found.end()
                             for found in re.finditer(re.escape(joints[0]), said[start:end])
                             if start + found.end() < end)]
    if len(piece_starts) == 1:
        return _where_the_parts_begin(pdf, runs, begins, said, start, end, room, joints[1:])

    return [part
            for piece_start, piece_end in zip(piece_starts, [*piece_starts[1:], end], strict=True)
            for part in _where_the_parts_begin(pdf, runs, begins, said, piece_start, piece_end,
                                               room, joints[1:])]


def a_label(text: str, size: float) -> tuple[Run, Look]:
    """A label the layout prints, in small bold and muted."""
    return Run(text=text), Look(BODY, "B", size, MUTED, text)


def _a_word_begins_at(said: str, at: int) -> bool:
    return said[at] not in BREAKS and (at == 0 or said[at - 1] in BREAKS)


def _the_end_of_the_word(said: str, at: int) -> int:
    """Where the word beginning at `at` ends: at the next break, or the end."""
    ends = [found for each in BREAKS if (found := said.find(each, at)) != -1]
    return min(ends, default=len(said))


def _how_wide(pdf: Sheet, runs: Sequence[tuple[Run, Look]], begins: Sequence[int],
              start: int, end: int) -> float:
    """How wide the words from `start` to `end` are set, each piece in the
    look of the run it is in, a soft hyphen taking no room - and a run the
    words do not reach taking none either."""
    wide = 0.0
    for place, (_, look) in enumerate(runs):
        lo, hi = max(start, begins[place]), min(end, begins[place + 1])
        if lo >= hi:
            continue
        _set_as(pdf, look)
        wide += pdf.get_string_width(look.text[lo - begins[place]:hi - begins[place]]
                                     .replace(SOFT_HYPHEN, ""))
    return wide


def _room_for(pdf: Sheet, height: float, wide: float) -> None:
    """A new line where a word `wide` does not fit what is left of this one
    and would fit a whole one - each measured inside the margin fpdf2 keeps at
    either side of what it writes, since that is the room it breaks a line in."""
    left, right = pdf.l_margin, pdf.w - pdf.r_margin
    kept = 2 * pdf.c_margin
    if (pdf.get_x() > left + _LEEWAY and wide > right - pdf.get_x() - kept
            and wide <= right - left - kept):
        pdf.ln(height)


# How far into a line the writing has to be before a word is moved off it:
# less, and it is at the line's start already, where moving it gains nothing.
_LEEWAY: Final = 0.01


def _set_as(pdf: Sheet, look: Look) -> None:
    pdf.set_font(look.family, look.style, look.size)
    pdf.set_text_color(*look.colour)


# Where a word or a cell is broken between lines: a space or a line break, and
# never a non-breaking space, which is there to say its two sides stay together.
BREAKS: Final = (" ", "\n")

# Where a word may be broken, and otherwise nothing. The font draws it as a
# hyphen, so a line written character by character leaves it out.
SOFT_HYPHEN: Final = "\u00ad"

# Where a word wider than its line is cut, after the last that fits, in the
# order tried: a path's separator, an id's or a slug's hyphen, a code name's
# underscore. A path is tried first because its directories may hold hyphens
# and underscores too, and cut there the file's name would go in two.
JOINTS: Final = ("/", "-", "_")


def a_paragraph(pdf: Sheet, line: Line, size: float = TEXT_PT, height: float = LINE) -> None:
    pdf.set_x(pdf.l_margin)
    inline(pdf, line.runs, size, height)
    pdf.ln(height + 1)


def quiet(pdf: Sheet, said: str) -> None:
    """A note set small and muted - a sentence said in place of something
    absent, or one beside the figures."""
    pdf.set_font(BODY, "", _QUIET_PT)
    pdf.set_text_color(*MUTED)
    pdf.multi_cell(0, _QUIET_LINE, said, align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(*INK)


def a_quiet_line(pdf: Sheet, line: Line) -> None:
    """A note set as `quiet` sets one, but run by run - so a label in it
    still leads to its row, in a link's colour, and the rest is muted."""
    pdf.set_x(pdf.l_margin)
    written(pdf, _QUIET_LINE,
            [(run, look._replace(colour=MUTED) if look.colour == INK else look)
             for run in cited_runs(pdf, line.runs)
             for look in (_the_look_of(run, _QUIET_PT),)])
    pdf.set_text_color(*INK)
    pdf.ln(_QUIET_LINE)


def an_item(pdf: Sheet, runs: Sequence[Run], size: float = TEXT_PT, after: float = 1.0,
            indent: float = 4.2, mark: str = _BULLET,
            then: Sequence[tuple[Run, Look]] | None = None) -> None:
    """A bulleted item: a muted bullet - or `mark`, where the item goes by a
    label - at the body's size in its own column, then the runs with a
    hanging indent, and `then` after them on their last line, a little apart,
    each in its own look."""
    left = pdf.l_margin
    pdf.set_x(left)
    pdf.set_font(BODY, "", TEXT_PT)
    pdf.set_text_color(*MUTED)
    pdf.cell(indent, LINE, mark)
    pdf.set_left_margin(left + indent)
    inline(pdf, runs, size, LINE)
    if then is not None:
        pdf.set_x(pdf.get_x() + 1.5)
        written(pdf, LINE, then)
    pdf.ln(LINE + after)
    pdf.set_left_margin(left)
    pdf.set_text_color(*INK)


def beneath(pdf: Sheet, runs: Sequence[Run], indent: float, colour: tuple[int, int, int],
            height: float = 4.2, size: float = TABLE_PT, after: float = 0.6) -> None:
    """A smaller line under an item, at the item's indent."""
    left = pdf.l_margin
    pdf.set_left_margin(left + indent)
    pdf.set_x(left + indent)
    written(pdf, height, [(run, Look(BODY, "B" if run.role is Role.STATUS else "", size,
                                     LINK if run.role in (Role.CITATION, Role.LINK)
                                     else colour, run.text))
                          for run in cited_runs(pdf, runs)])
    pdf.ln(height + after)
    pdf.set_left_margin(left)
    pdf.set_text_color(*INK)
