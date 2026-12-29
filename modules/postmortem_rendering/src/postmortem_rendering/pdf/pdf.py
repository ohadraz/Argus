"""The postmortem printed: the same words as the page, in the same order, in a
file a reader keeps, forwards and attaches.

Nothing here decides what the document says - every word is in the values
`render` worked out. What is decided here is how it looks on paper, and that
follows the layout agreed for it - a mock drawn as an HTML page (artifact
3Jp9XdPuqg9YTBmajDTHnA), whose pixel sizes the figures here and in
`pdf_sheet`, `pdf_text` and `pdf_tiles` convert: Argus's mark on the first
page's masthead, the teal of its cloak for the rules, the section markers and
the links, a serif for the title and headings, figures in tiles, tables ruled
across rather than boxed, and a running header and footer so any one page can
be traced to its incident. Times are UTC alone, as the values say them: a file
has no reader's clock to say them again on.

The typefaces ship with the module: Source Serif 4 for headings, Public Sans
for the body and JetBrains Mono for anything a reader might copy. DejaVu Sans
stands behind them for what they lack - Cyrillic in Public Sans, the review
checklist's ticks - and a character none of them carries is left out of its
line while fpdf2 logs it, so the file is still made.

The page, the text set on it, its tables and its tiles are the layout's own
(`pdf_sheet`, `pdf_text`, `pdf_tables`, `pdf_tiles`); what is here is the
postmortem's: its masthead, and how each of its sections is set.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Final

from fpdf.fonts import FontFace

from postmortem_rendering.cause import RuledOutLine
from postmortem_rendering.lessons import LessonList
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.pdf.look import BODY, FALLBACK, INK, LINK, MONO, MUTED
from postmortem_rendering.pdf.pdf_sheet import (
    BELOW_THE_HEADER,
    LINE,
    PAGE_WIDTH,
    SIDE,
    SMALL_PT,
    TABLE_PT,
    TEXT_PT,
    TINY_PT,
    WIDTH,
    Sheet,
    a_sheet,
)
from postmortem_rendering.pdf.pdf_tables import (
    NUMBER,
    TIME,
    Cell,
    Table,
    a_table,
    how_much_of_a_table_starts,
)
from postmortem_rendering.pdf.pdf_text import (
    A_HEADING,
    Look,
    a_heading,
    a_label,
    a_masthead,
    a_paragraph,
    a_quiet_line,
    a_subheading,
    a_subheading_s_height,
    a_term,
    an_item,
    beneath,
    cited_runs,
    fits_a_page_under_its_heading,
    inline,
    quiet,
    written,
)
from postmortem_rendering.pdf.pdf_tiles import tiles
from postmortem_rendering.rendering import RenderedPostmortem
from postmortem_rendering.review import Met, ReviewRow
from postmortem_rendering.section_keys import SectionKey

# A label's type size in points, the mock's pixel size at 96 to the inch.
_LABEL_PT: Final = 7.9

_RED: Final = (179, 38, 30)
_GREEN: Final = (46, 125, 79)

# The colour a check's own words are in, by whether it is met.
_MARKED_IN: Final[Mapping[Met, tuple[int, int, int]]] = {
    "yes": _GREEN, "no": _RED, "left": MUTED
}

_MARKER: Final = FontFace(family=MONO, emphasis="BOLD", size_pt=TINY_PT, color=_RED)
_UNOWNED: Final = FontFace(family=BODY, emphasis="BOLD", color=_RED)
_DONE: Final = FontFace(family=BODY, emphasis="BOLD", color=_GREEN)
_LINKED: Final = FontFace(family=BODY, color=LINK)


def as_pdf(rendered: RenderedPostmortem) -> bytes:
    """The document as a PDF, section by section in the order `rendered`
    names them."""
    moment = next((run.text for run in rendered.head.written_by.runs
                   if run.role is Role.MOMENT), "")
    pdf = a_sheet(Sheet(rendered.title.said, rendered.incident_id,
                        f"Argus postmortem · written {moment}",
                        rendered.labels, rendered.supporting.prose_addresses))

    _the_masthead(pdf, rendered)

    for key, heading in rendered.headings.items():
        kept = _KEPT_WITH_ITS_HEADING[key](pdf, rendered) if key in _KEPT_WITH_ITS_HEADING else 0.0
        a_heading(pdf,
                  f"{heading} {rendered.timeline.zone}" if key is SectionKey.TIMELINE
                  else heading,
                  keep_with=kept)
        _SECTIONS[key](pdf, rendered)

    return bytes(pdf.output())


def _the_masthead(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    """The first page's head: what the document is and which incident, the
    title, the incident's and the document's times, and Argus's mark in the
    corner - then a teal rule, and how finished it is and who ended it."""
    head = rendered.head
    # The two times a reader most easily takes for each other sit together under
    # the title, each labelled; how finished it is, when people were first told
    # and who ended it go below the rule.
    told = (head.first_told,) if head.first_told is not None else ()
    rows = dict(zip(head.labels, (head.incident, head.date, head.status, head.written_by,
                                  *told, head.ended_by), strict=True))
    incident, date, status, written_by, *after = head.labels
    a_masthead(pdf, "INCIDENT POSTMORTEM", rendered.incident_id, rendered.title.said,
               [(label, rows[label]) for label in (incident, date, written_by)],
               under_the_rule=8.0)
    for label in (status, *after):
        a_term(pdf, label, rows[label])


# How much of the text under a subheading it is kept with: the first line of
# a claim, a factor or a lesson under it, and the line after.
_TEXT_KEPT_WITH_A_SUBHEADING: Final = 2 * LINE


def _the_summary(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    if rendered.summary is not None:
        a_paragraph(pdf, rendered.summary)
    elif rendered.summary_absent:
        quiet(pdf, rendered.summary_absent)


def _the_impact(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    impact = rendered.impact
    tiles(pdf, impact.cards)
    if impact.finding and impact.finding_label:
        # What the alert said is said here alone, so its citations land here.
        pdf.lands_at(impact.finding_label, pdf.page_no(), pdf.get_y())
    for said in (impact.finding, impact.metrics_missing):
        if said:
            quiet(pdf, said)
    if impact.logs_in_the_gap is not None:
        a_quiet_line(pdf, impact.logs_in_the_gap)


def _the_cause(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    cause = rendered.cause
    if cause.root_cause is not None:
        a_paragraph(pdf, cause.root_cause)

    a_subheading(pdf, cause.chain_heading, keep_with=_TEXT_KEPT_WITH_A_SUBHEADING)
    if cause.chain_absent:
        quiet(pdf, cause.chain_absent)
    for link in cause.chain:
        _a_link_in_the_chain(pdf, link.place, link.claim.runs,
                             cause.evidence_label, link.evidence,
                             cause.ruled_out_label, link.ruled_out)

    a_subheading(pdf, cause.factors_heading, keep_with=_TEXT_KEPT_WITH_A_SUBHEADING)
    if cause.factors_absent:
        quiet(pdf, cause.factors_absent)
    for factor in cause.factors:
        _a_factor(pdf, factor.text.runs, factor.addressed_by)


def _a_link_in_the_chain(pdf: Sheet, place: str, claim: Sequence[Run], evidence_label: str,
                         evidence: Sequence[Line], ruled_out_label: str,
                         ruled_out: Sequence[RuledOutLine]) -> None:
    """One step: its place in a quiet column of its own, the claim beside it,
    and what it rests on under the claim, each item on a line of its own as
    the page sets them - each item's label leading to its row, and whatever
    its row links, linked. What else was ruled out there follows, each with
    what ruled it out, as the page sets it."""
    left, label_width = pdf.l_margin, 16.0
    pdf.set_x(left)
    pdf.set_font(BODY, "", TABLE_PT)
    pdf.set_text_color(*MUTED)
    pdf.cell(label_width, LINE, place)
    pdf.set_left_margin(left + label_width)
    inline(pdf, claim, TEXT_PT, LINE)
    pdf.ln(LINE)
    if evidence:
        _a_quiet_list(pdf, left + label_width, evidence_label, evidence)
    if ruled_out:
        _a_label_kept_with_its_first_line(pdf)
        pdf.ln(0.4)
        pdf.set_x(left + label_width)
        written(pdf, 3.8, [a_label(ruled_out_label, SMALL_PT)])
        pdf.ln(3.8)
        for ruled in ruled_out:
            pdf.set_x(left + label_width)
            inline(pdf, ruled.claim.runs, SMALL_PT, 3.8)
            pdf.ln(3.8)
            for cited in ruled.evidence:
                _a_cited_line(pdf, cited)
                pdf.ln(3.8)
    pdf.ln(2.2)
    pdf.set_left_margin(left)
    pdf.set_text_color(*INK)


def _a_quiet_list(pdf: Sheet, left: float, label: str, cited_lines: Sequence[Line]) -> None:
    """A label in small bold, and each cited item under it on a line of its
    own - its label leading to its row."""
    _a_label_kept_with_its_first_line(pdf)
    pdf.ln(0.4)
    pdf.set_x(left)
    written(pdf, 3.8, [a_label(label, SMALL_PT)])
    for cited in cited_lines:
        pdf.ln(3.8)
        _a_cited_line(pdf, cited)
    pdf.ln(3.8)


def _a_label_kept_with_its_first_line(pdf: Sheet) -> None:
    """Begins a fresh page where a small label above a list and the list's
    first line would not both fit on this one: set where it stands, the label
    is left alone at the foot of a page, over nothing."""
    if pdf.will_page_break(_A_LABEL_AND_ITS_FIRST_LINE):
        pdf.add_page()


# How tall a small label above a list is set with the list's first line: the
# space above it, its line, and the line under it.
_A_LABEL_AND_ITS_FIRST_LINE: Final = 0.4 + 3.8 + 3.8


def _a_cited_line(pdf: Sheet, cited: Line) -> None:
    """One cited item, small and quiet, its links in the link colour."""
    written(pdf, 3.8, [(run, Look(BODY, "", SMALL_PT,
                                  LINK if run.role in (Role.CITATION, Role.LINK)
                                  else MUTED, run.text))
                       for run in cited_runs(pdf, cited.runs)])


def _a_factor(pdf: Sheet, text: Sequence[Run], addressed_by: Line | None) -> None:
    """A contributing factor as a bulleted item, the items that answer it set
    after it in the face the action-items table names them in - each a link to
    its row there."""
    an_item(pdf, text, then=None if addressed_by is None else [
        (run, Look(MONO, "", SMALL_PT, LINK if run.role is Role.CITATION else MUTED, run.text))
        for run in cited_runs(pdf, addressed_by.runs)])


def _the_hypotheses(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    """Each candidate under the label the prose cites it by, then what it
    said - written run by run, so a revision it names opens its commit - how
    confident the ranking was and what became of it."""
    hypotheses = rendered.hypotheses
    if hypotheses.absent:
        quiet(pdf, hypotheses.absent)
        return

    a_table(pdf, *_the_hypotheses_table(rendered))


def _the_hypotheses_table(rendered: RenderedPostmortem) -> Table:
    hypotheses = rendered.hypotheses
    return Table(hypotheses.headings,
                 [[(", ".join(row.labels), NUMBER, None), row.summary,
                   (row.confidence, TIME, None), row.result]
                  for row in hypotheses.rows],
                 widths=(18, 86, 26, 44), landings=[row.labels for row in hypotheses.rows])


def _the_trigger(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    trigger = rendered.trigger
    if trigger.line is not None:
        a_paragraph(pdf, trigger.line)
    elif trigger.unestablished is not None:
        a_paragraph(pdf, trigger.unestablished)
    elif trigger.absent:
        quiet(pdf, trigger.absent)


def _the_resolution(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    taken = rendered.actions_taken
    if taken.person is not None:
        a_paragraph(pdf, taken.person)

    table = _the_resolution_table(rendered)
    if table.rows:
        a_table(pdf, *table)
    elif taken.absent:
        quiet(pdf, taken.absent)


def _the_resolution_table(rendered: RenderedPostmortem) -> Table:
    taken = rendered.actions_taken
    steps = [*taken.steps, *([taken.fix] if taken.fix else [])]
    # The action as its line says it, so only what the line links is a link -
    # the fix's name, not the words saying what was done.
    return Table(taken.headings,
                 [[(step.label or "", NUMBER, None), (step.at, TIME, None), step.action,
                   (step.by, None, None), (step.kind, None, None),
                   (step.outcome_in_the_table, None, None)]
                  for step in steps],
                 # The time column as wide as a time with its day, since a step
                 # off the head's day says its day as a timeline row does; who as
                 # wide as "Code-Fix Agent", and the outcome as "not judged,
                 # still in place" - the action, which wraps anyway, gives way,
                 # though no further than "Reverted the feature flag".
                 widths=(10, 29, 40, 27, 31, 37),
                 landings=[(step.label,) if step.label else () for step in steps],
                 under_a_heading=A_HEADING if taken.person is None else 0.0)


def _the_detection(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    detection = rendered.detection
    if detection.line is not None:
        a_paragraph(pdf, detection.line)
    elif detection.absent:
        quiet(pdf, detection.absent)

    # What the alert said, a row as the supporting rows are, for a citation of
    # it to land on.
    if detection.said is not None:
        _a_table_under_a_subheading(pdf, detection.said_heading, Table(
            None, [[(detection.said.label, NUMBER, None), detection.said.said]],
            widths=(16, 158), landings=[(detection.said.label,)],
            under_a_heading=a_subheading_s_height()))


def _a_table_under_a_subheading(pdf: Sheet, heading: str, table: Table) -> None:
    """A subheading and the table it heads, the heading kept with the table's
    start as a section's heading is (`how_much_of_a_table_starts`)."""
    a_subheading(pdf, heading, keep_with=how_much_of_a_table_starts(pdf, table))
    a_table(pdf, *table)


def _the_action_items(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    items = rendered.action_items
    if items.absent:
        quiet(pdf, items.absent)
    else:
        a_table(pdf, *_the_action_items_table(rendered))

    if items.recommended is not None:
        a_paragraph(pdf, items.recommended)


def _the_action_items_table(rendered: RenderedPostmortem) -> Table:
    items = rendered.action_items
    rows: list[list[Cell]] = []
    for row in items.rows:
        address = row.tracking.runs[0].address
        rows.append([(row.number, NUMBER, None), row.text,
                     (row.type, None, None),
                     (row.owner, _UNOWNED if row.unassigned else None, None),
                     (row.tracking.said, _LINKED if address else None, address),
                     (row.status, _DONE if row.done else None, None)])
    return Table(items.headings, rows, widths=(13, 48, 17, 21, 62, 13),
                 landings=[(row.number,) for row in items.rows])


def _the_lessons(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    """The three lists side by side, so what went well is weighed against what
    went wrong at a glance - on one page, side by side only while they can be.

    A column that runs onto the next page leaves the one beside it to begin
    there at the height it began at on the page before, so the columns are
    measured before any is set: where the tallest does not fit the room left,
    they begin on the next page, and where it does not fit a page at all, the
    lists are set one under another, across the page, breaking as they need."""
    lefts, width = _the_lessons_columns(len(rendered.lessons))
    tall = _how_tall(pdf, rendered.lessons, lefts, width)

    if not fits_a_page_under_its_heading(pdf, tall):
        for lessons in rendered.lessons:
            _a_lessons_column(pdf, lessons, SIDE, pdf.get_y(), WIDTH,
                              keep_with=_TEXT_KEPT_WITH_A_SUBHEADING)
            pdf.ln(1.0)
        bottom = pdf.get_y()
    else:
        if pdf.will_page_break(tall):
            pdf.add_page()
        top = pdf.get_y()
        bottom = max((_a_lessons_column(pdf, lessons, left, top, width)
                      for lessons, left in zip(rendered.lessons, lefts, strict=True)),
                     default=top)

    pdf.set_left_margin(SIDE)
    pdf.set_right_margin(SIDE)
    pdf.set_xy(SIDE, bottom)


def _the_lessons_columns(lists: int) -> tuple[list[float], float]:
    """Where each of the lessons' columns begins across the page, and how wide
    each is: three to the page's width, a gap between each two."""
    gap = 3.2
    width = (WIDTH - 2 * gap) / 3
    return [SIDE + place * (width + gap) for place in range(lists)], width


def _the_lessons_kept_together(pdf: Sheet, rendered: RenderedPostmortem) -> float:
    """How much of the lessons their heading is kept with: the columns whole,
    which cannot break, where they fit a page under it - and where they do
    not, being set one under another then, breaking as they need, the first
    list's heading and what that is kept with, so it cannot go on to a fresh
    page without this one."""
    lefts, width = _the_lessons_columns(len(rendered.lessons))
    tall = _how_tall(pdf, rendered.lessons, lefts, width)
    if fits_a_page_under_its_heading(pdf, tall):
        return tall
    return a_subheading_s_height(space_above=0) + _TEXT_KEPT_WITH_A_SUBHEADING


def _the_start_of(table_of: Callable[[RenderedPostmortem], Table]
                  ) -> Callable[[Sheet, RenderedPostmortem], float]:
    """How much of a section opening with a table its heading is kept with:
    the table's start, as `how_much_of_a_table_starts` measures it. A section
    whose table comes after something else - a resolution opening with the
    person who reported it - is kept with that start alone."""
    def kept(pdf: Sheet, rendered: RenderedPostmortem) -> float:
        return how_much_of_a_table_starts(pdf, table_of(rendered))

    return kept


def _how_tall(pdf: Sheet, lists: Sequence[LessonList], lefts: Sequence[float],
              width: float) -> float:
    """How tall the tallest of the lists is set in columns `width` wide, from
    where the page is now: each set and the document then put back as it was
    (`offset_rendering`), all in one go, since putting it back is a copy of
    the whole document. Set with no page breaks, so a list taller than the
    room left measures as tall as it is."""
    top = pdf.get_y()
    with pdf.offset_rendering():
        pdf.set_auto_page_break(False, margin=pdf.b_margin)
        bottom = max((_a_lessons_column(pdf, lessons, left, top, width)
                      for lessons, left in zip(lists, lefts, strict=True)),
                     default=top)
    return bottom - top


def _a_lessons_column(pdf: Sheet, lessons: LessonList, left: float, top: float,
                      width: float, keep_with: float = 0.0) -> float:
    """One list under its heading, `width` wide from `left` and `top`, with the
    margins set to it - and where it ends. Its heading is kept with `keep_with`
    of the list where the lists are set one under another, and with nothing
    where they are set beside each other, which a heading cannot leave."""
    pdf.set_left_margin(left)
    pdf.set_right_margin(PAGE_WIDTH - left - width)
    pdf.set_xy(left, top)
    a_subheading(pdf, lessons.heading, space_above=0, keep_with=keep_with)
    if lessons.absent:
        quiet(pdf, lessons.absent)
    for lesson in lessons.items:
        an_item(pdf, lesson.runs, size=TABLE_PT, indent=3.4)
    return pdf.get_y()


def _the_timeline(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    """Each line in a row: the label a citation of it names, when, its marker,
    and who said what - written run by run, so a candidate the line names
    leads to its row."""
    timeline = rendered.timeline
    if timeline.absent:
        quiet(pdf, timeline.absent)
        return

    a_table(pdf, *_the_timeline_table(rendered))


def _the_timeline_table(rendered: RenderedPostmortem) -> Table:
    timeline = rendered.timeline
    return Table(None,
                 [[(row.label or "", NUMBER, None), (row.at, TIME, None),
                   (row.marker or "", _MARKER, None),
                   Line(runs=(*((Run(text=f"{row.who} "),) if row.who else ()),
                              *row.text.runs))]
                  for row in timeline.rows],
                 widths=(14, 31, 29, 100), align=("L", "R", "L", "L"),
                 landings=[(row.label,) if row.label else () for row in timeline.rows])


def _the_leads(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    """Each lead as an item under the label the prose cites it by, what the
    investigation made of it and what it changed close under it.

    Kept off the foot of a page before its landing is set, so a citation never
    lands on the page before the lead it names."""
    indent = 7.0
    for lead in rendered.leads:
        if pdf.will_page_break(2 * LINE):
            pdf.add_page()
        pdf.lands_at(lead.label, pdf.page, pdf.get_y())
        an_item(pdf, lead.said.runs, after=0.6, indent=indent, mark=lead.label)
        beneath(pdf, lead.weighing.runs, indent=indent, colour=INK)
        if lead.effect is not None:
            beneath(pdf, lead.effect.runs, indent=indent, colour=MUTED)
        pdf.ln(3.0)


def _the_response_effort(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    tiles(pdf, rendered.cost)


def _the_supporting_information(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    """A reference list, as the agreed layout sets it: what each source is in a quiet
    column, and the source beside it - an address in a face a reader can
    copy from paper. Each line's words up to its first colon are its label,
    and the assumptions are the list's last entry.

    Between the two, the changes and the log messages read, what each
    deployment looked into changed, what Code-Fix read in the source and each
    file it names as it ran, each a table of rows under the labels the prose
    cites them by - the last three only where there is any - and beneath each,
    what is said of what it does not list."""
    supporting = rendered.supporting
    for line in supporting.links:
        opening, *rest = line.runs
        label, _, remainder = opening.text.partition(": ")
        value = [Run(text=remainder), *rest] if remainder else rest
        _a_reference(pdf, label, [value])

    for heading, rows, absent in (
        (supporting.changes_heading, supporting.changes, supporting.changes_absent),
        (supporting.log_messages_heading, supporting.log_messages, supporting.log_messages_absent),
        (supporting.deployment_changes_heading, supporting.deployment_changes, None),
        (supporting.code_read_heading, supporting.code_read, None),
        (supporting.as_it_ran_heading, supporting.as_it_ran, None),
        (supporting.uses_outside_heading, supporting.uses_outside, None),
        (supporting.cause_measured_heading, supporting.cause_measured, None)
    ):
        if not rows and absent is None:
            continue
        if rows:
            _a_table_under_a_subheading(pdf, heading, Table(
                None, [[(row.label, NUMBER, None), row.said] for row in rows],
                widths=(16, 158), landings=[(row.label,) for row in rows],
                under_a_heading=a_subheading_s_height()))
        else:
            a_subheading(pdf, heading, keep_with=_TEXT_KEPT_WITH_A_SUBHEADING)
        if absent:
            quiet(pdf, absent)
    pdf.ln(2.0)

    assumptions = [[*assumption.runs] for assumption in supporting.assumptions]
    if supporting.assumptions_absent:
        assumptions = [[Run(text=supporting.assumptions_absent)]]
    _a_reference(pdf, supporting.assumptions_heading, assumptions)


def _a_reference(pdf: Sheet, label: str, values: Sequence[Sequence[Run]]) -> None:
    """A labelled entry of the reference list, its values one under another -
    begun on a fresh page where they do not fit what is left of this one and
    would fit a whole one, since a value carried over alone is set under no
    label at all. Measured only where there are several, the measure being a
    copy of the whole document (`offset_rendering`)."""
    if len(values) > 1:
        tall = _how_tall_a_reference_is(pdf, label, values)
        if pdf.will_page_break(tall) and tall <= pdf.h - pdf.b_margin - BELOW_THE_HEADER:
            pdf.add_page()
    _the_reference(pdf, label, values)


def _how_tall_a_reference_is(pdf: Sheet, label: str, values: Sequence[Sequence[Run]]) -> float:
    """How tall a reference is set from where the page is now, set with no page
    breaks and the document then put back as it was."""
    top = pdf.get_y()
    with pdf.offset_rendering():
        pdf.set_auto_page_break(False, margin=pdf.b_margin)
        _the_reference(pdf, label, values)
        bottom = pdf.get_y()
    return bottom - top


def _the_reference(pdf: Sheet, label: str, values: Sequence[Sequence[Run]]) -> None:
    left, label_width, height = pdf.l_margin, 32.0, 4.4
    pdf.set_x(left)
    pdf.set_font(BODY, "", TABLE_PT)
    pdf.set_text_color(*MUTED)
    pdf.cell(label_width, height, label)
    pdf.set_left_margin(left + label_width)
    for place, runs in enumerate(values):
        if place:
            pdf.ln(height + 1.0)
            pdf.set_x(left + label_width)
        written(pdf, height, [(run, _the_look_in_a_reference(run))
                              for run in cited_runs(pdf, runs)])
    pdf.ln(height + 1.1)
    pdf.set_left_margin(left)
    pdf.set_text_color(*INK)


def _the_look_in_a_reference(run: Run) -> Look:
    """A link set as the address it is, in a monospaced face; anything else at
    the table's size, a citation in the link colour."""
    if run.role is Role.LINK:
        return Look(MONO, "", 7.1, LINK, run.text)

    return Look(BODY, "B" if run.role is Role.STATUS else "", TABLE_PT,
                LINK if run.role is Role.CITATION else INK, run.text)


def _the_review(pdf: Sheet, rendered: RenderedPostmortem) -> None:
    """Each check: its mark in a column of its own, the criterion at the body's
    size, and what the mark means set quiet at the right margin, read as a
    status rather than as part of the criterion. What a person would do to
    meet it is a sentence, set quiet under the criterion in the criterion's
    own column, where it wraps rather than running into the status - written
    run by run, so a label it cites leads to its row.

    A row begun on a fresh page where it does not fit what is left of this
    one and would fit a whole one: set where it stands, its status broke the
    page and its mark, set back at the row's height, broke the next - a page
    holding the status alone, and the row on the one after."""
    review = rendered.review
    if review.absent:
        quiet(pdf, review.absent)
    for row in review.rows:
        tall = _how_tall_a_review_row_is(pdf, row)
        if pdf.will_page_break(tall) and tall <= pdf.h - pdf.b_margin - BELOW_THE_HEADER:
            pdf.add_page()
        _a_review_row(pdf, row)


def _a_review_row(pdf: Sheet, row: ReviewRow) -> None:
    width = WIDTH - 5 - 42
    right = pdf.r_margin
    y = pdf.get_y()
    pdf.set_font(BODY, "", _LABEL_PT)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(SIDE + WIDTH - 40, y)
    pdf.cell(40, LINE, row.meaning, align="R")
    pdf.set_xy(SIDE, y)
    pdf.set_font(FALLBACK, "B", TEXT_PT)
    pdf.set_text_color(*_MARKED_IN[row.met])
    pdf.cell(5, LINE, row.mark)
    pdf.set_font(BODY, "", TEXT_PT)
    pdf.set_text_color(*INK)
    pdf.multi_cell(width, LINE, row.criterion, align="L", new_x="LEFT", new_y="NEXT")
    if row.because:
        pdf.set_right_margin(right + 42)
        beneath(pdf, row.because.runs, indent=5, colour=MUTED, height=4.0,
                size=_LABEL_PT, after=0)
        pdf.set_right_margin(right)
    pdf.ln(1.2)


def _how_tall_a_review_row_is(pdf: Sheet, row: ReviewRow) -> float:
    """How tall a review row is set from where the page is now, set with no
    page breaks and the document then put back as it was."""
    top = pdf.get_y()
    with pdf.offset_rendering():
        pdf.set_auto_page_break(False, margin=pdf.b_margin)
        _a_review_row(pdf, row)
        bottom = pdf.get_y()
    return bottom - top


# How each section is printed, by the key `render` names it by.
_SECTIONS: Final[dict[SectionKey, Callable[[Sheet, RenderedPostmortem], None]]] = {
    SectionKey.SUMMARY: _the_summary,
    SectionKey.IMPACT: _the_impact,
    SectionKey.CAUSE: _the_cause,
    SectionKey.HYPOTHESES: _the_hypotheses,
    SectionKey.TRIGGER: _the_trigger,
    SectionKey.RESOLUTION: _the_resolution,
    SectionKey.DETECTION: _the_detection,
    SectionKey.ACTION_ITEMS: _the_action_items,
    SectionKey.LESSONS: _the_lessons,
    SectionKey.TIMELINE: _the_timeline,
    SectionKey.LEADS: _the_leads,
    SectionKey.RESPONSE_EFFORT: _the_response_effort,
    SectionKey.SUPPORTING: _the_supporting_information,
    SectionKey.REVIEW: _the_review
}

# How much of a section its heading is kept with, for a section whose start
# cannot break - its columns, or a table's first row - by the same key. Every
# other heading is kept with the start of its section alone.
_KEPT_WITH_ITS_HEADING: Final[dict[SectionKey, Callable[[Sheet, RenderedPostmortem], float]]] = {
    SectionKey.HYPOTHESES: _the_start_of(_the_hypotheses_table),
    SectionKey.RESOLUTION: _the_start_of(_the_resolution_table),
    SectionKey.ACTION_ITEMS: _the_start_of(_the_action_items_table),
    SectionKey.LESSONS: _the_lessons_kept_together,
    SectionKey.TIMELINE: _the_start_of(_the_timeline_table)
}


# A section with no way to be printed would be a KeyError when a document is
# made: refused as this module is imported instead.
if set(_SECTIONS) != set(SectionKey):
    raise TypeError(f"the PDF has no way to print the sections "
                    f"{sorted(str(key) for key in set(SectionKey) - set(_SECTIONS))}")
