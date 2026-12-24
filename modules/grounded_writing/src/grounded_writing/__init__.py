"""How a model's prose is held to the record it was written from, for every writer
Argus has: the postmortem's and the executive synopsis's alike.

A model asked to write about an incident writes no figure and proves no claim of
its own. It names each figure, and code writes it in (`figures_written`, over
the figures of `figures`); prose that writes one itself is refused
(`figure_rules`); a pull request it names is the one the record holds
(`pull_requests`); and a second model reads what it wrote against the record,
claim by claim (`grounding`).

What is here is what the writers share, so it names no one writer's fields. A
writer hands in its figures, what each of their names measures and the day an
instant is said against, and the judge's brief is made for the one field a
writer has judged for where a sentence sits (`the_judge_brief`).
"""

from __future__ import annotations

from grounded_writing.figure_rules import (
    Instead,
    figure_faults,
    figures_nobody_gave,
    figures_said_in_a_word,
    figures_spelled_out,
    numbers_in_digits,
)
from grounded_writing.figures import (
    A_NUMBER_LOGGED,
    AROUND_A_WORD,
    WHERE_IT_VARIED,
    Figure,
    FigureKind,
    as_a_reader_says,
    is_a_figure,
    is_an_instant,
    kind_of,
    said_with_its_day,
)
from grounded_writing.figures_written import (
    A_FIGURE_NAME,
    braces_nobody_gave,
    in_braces,
    names_in,
    quotes_what_was_shown,
    units_against_their_figures,
    workings_that_make_no_sense,
    written_in,
)
from grounded_writing.grounding import (
    DID_NOT_ANSWER,
    Flagging,
    Grounding,
    GroundingFor,
    faults_of,
    flags_on,
    the_judge_brief,
)
from grounded_writing.pull_requests import the_pull_request_named

__all__ = [
    "AROUND_A_WORD",
    "A_FIGURE_NAME",
    "A_NUMBER_LOGGED",
    "DID_NOT_ANSWER",
    "Figure",
    "FigureKind",
    "Flagging",
    "Grounding",
    "GroundingFor",
    "Instead",
    "WHERE_IT_VARIED",
    "as_a_reader_says",
    "braces_nobody_gave",
    "faults_of",
    "figure_faults",
    "figures_nobody_gave",
    "figures_said_in_a_word",
    "figures_spelled_out",
    "flags_on",
    "in_braces",
    "is_a_figure",
    "is_an_instant",
    "kind_of",
    "names_in",
    "numbers_in_digits",
    "quotes_what_was_shown",
    "said_with_its_day",
    "the_judge_brief",
    "the_pull_request_named",
    "units_against_their_figures",
    "workings_that_make_no_sense",
    "written_in"
]
