"""An answer with every figure it names written in.

One sentence is written in by the engine the executive synopsis's overview is
written in by too (`grounded_writing.written_in`). What the postmortem adds is
here: every sentence of the answer it submits, the paragraph said off the page
with every instant dated, and what the engine is handed beside the figures -
what each name measures (`MEASURED_FIGURE_KINDS`), and the day the incident
began (`the_day_shown`), which an instant worked out is said against.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from core import parse_iso
from grounded_writing import Figure, written_in

from postmortem_writing.answer import SubmittedPostmortem
from postmortem_writing.figures import (
    ALERT_RAISED_FIGURE,
    MEASURED_FIGURE_KINDS,
    the_day_shown,
    with_every_day_said,
    with_the_day_said,
)


def a_span_from_the_alert(instant: str, figures: Mapping[str, Figure]) -> str:
    """How long after the alert - or before it - the instant named `instant`
    came, as a working of the two for `with_figures_written` to write in:
    "{T13.1 - alert_raised} after the alert was raised". The larger first, as
    every span is worked out: a message a person wrote before the alert is
    before it."""
    if parse_iso(figures[instant].given) < parse_iso(figures[ALERT_RAISED_FIGURE].given):
        return f"{{{ALERT_RAISED_FIGURE} - {instant}}} before the alert was raised"

    return f"{{{instant} - {ALERT_RAISED_FIGURE}}} after the alert was raised"


def with_figures_written(answer: SubmittedPostmortem,
                         figures: dict[str, Figure]) -> SubmittedPostmortem:
    """The answer with every figure it names written in, sentence by sentence.

    A name no figure has is left as written, for the check to send back to the
    model (`checking`), and so is a working that cannot be worked out.
    """
    return answer.with_each_sentence(lambda prose: a_sentence_written_in(prose, figures))


def a_sentence_written_in(prose: str, figures: Mapping[str, Figure]) -> str:
    """`prose` with every figure it names written in, as
    `with_figures_written` writes each of an answer's sentences."""
    return written_in(prose, figures, kinds=MEASURED_FIGURE_KINDS, day=the_day_shown(figures))


def with_figures_written_with_every_day(answer: SubmittedPostmortem,
                                        figures: dict[str, Figure],
                                        day: date) -> SubmittedPostmortem:
    """The answer written in as `with_figures_written` writes it, with every
    instant it names dated against `day` (`with_every_day_said`) - a working's
    too: worked out from the figures as the model was shown them, an instant
    after the onset came out bare beside figures that said their day."""
    return answer.with_each_sentence(lambda prose: written_in_with_every_day(prose, figures, day))


def written_in_with_every_day(prose: str, figures: Mapping[str, Figure], day: date) -> str:
    """`prose` written in as `a_sentence_written_in` writes it, with every
    instant it names dated against `day` - one sentence as
    `with_figures_written_with_every_day` writes each of an answer's."""
    return written_in(prose, with_every_day_said(figures, day),
                      kinds=MEASURED_FIGURE_KINDS,
                      day=the_day_shown(figures),
                      dated=lambda result: with_the_day_said(Figure(given=result, written=result),
                                                             day))
