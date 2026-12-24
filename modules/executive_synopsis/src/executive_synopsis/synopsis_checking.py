"""What is wrong with the executive synopsis's overview, said in words the
model can act on.

The postmortem's figure rules, run by the same code (`figure_faults`,
`units_against_their_figures`), and four of the synopsis's own: an overview with
nothing in it; one with anything in braces but one figure's name; one leaving out a
figure the record holds and a reader of it is owed - how long it lasted, what it
cost the business, what it cost the people who responded; and one speaking as
"we". Asked to write a summary, a model once left out how long the incident ran,
and both first overviews said "we" - once crediting a team with Argus's revert.

A postmortem may name a working of two figures, `{a - b}`, and code works it out.
An overview may not: of its figures only how long it lasted is of a kind anything
is worked out from, so a working of any two comes to nothing - and what comes to
nothing goes out as the model wrote it, braces and all, to the people who lead.

Each fault comes back under the rule that found it, so the conversation can
send each rule's faults back once.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

from grounded_writing import (
    A_FIGURE_NAME,
    Figure,
    Instead,
    figure_faults,
    in_braces,
    units_against_their_figures,
)

from executive_synopsis.synopsis_prompting import required_figures

# The first person plural, as a word of its own: "US" dollars and "Argus" are
# not it.
_WE: Final = re.compile(r"\b(?:[Ww]e|[Oo]ur(?:s|selves)?|[Uu]s)\b")

# Words in quotation marks, straight or curly: a person's own, as the
# Resolution list quotes whoever ended the incident - their "we" is theirs.
_QUOTED: Final = re.compile("\"[^\"]*\"|“[^”]*”")

# What an overview is told to write instead of a figure it wrote itself, and of a
# name no figure has. No other way to say a size, as a postmortem is given: its ask
# bars a word that sizes a figure (`NO_SIZE_IN_WORDS`), so there is none.
_NAME_ONE_FIGURE: Final = Instead(
    of_a_figure="write a figure the incident gave as the name shown after it, braces and "
                "all, and leave any other size out",
    of_a_name="write a figure's name exactly as it is shown after the figure, or leave the "
              "size out"
)


def overview_faults(overview: str,
                    figures: Mapping[str, str],
                    *,
                    said: Mapping[str, str]) -> dict[str, list[str]]:
    """Everything about the overview that has to be put right, under the rule
    that found it - only the rules that found something.

    `figures` are as their tiles write them, which the model was shown, and `said`
    as prose says them, which is what goes in."""
    if not overview.strip():
        return {"an_empty_overview": ["your overview is empty - write the paragraph"]}

    found = figure_faults([overview],
                          {name: Figure(given=written, written=written)
                           for name, written in figures.items()},
                          instead=_NAME_ONE_FIGURE)

    no_name = [f"your overview writes [{written}] - only one figure's name goes in braces, "
               f"exactly as it is shown after the figure: name one figure, or leave the size out"
               for written in in_braces(overview)
               if A_FIGURE_NAME.fullmatch(written) is None]
    if no_name:
        found["braces_around_no_name"] = no_name

    misread = [f"your overview writes [{written}], but the synopsis writes that figure in "
               f"with its unit - write the name alone"
               for written in _units_misread(overview, said)]
    if misread:
        found["units_against_their_figures"] = misread

    named = set(A_FIGURE_NAME.findall(overview))
    unnamed = [f"your overview does not name [{{{name}}}] - name it where it goes"
               for name in required_figures(figures) if name not in named]
    if unnamed:
        found["figures_left_unnamed"] = unnamed

    as_we = [f'you wrote [{word}] - say "Argus", or who did it, never "we", "our" or "us"'
             for word in dict.fromkeys(_WE.findall(_QUOTED.sub("", overview)))]
    if as_we:
        found["speaking_as_we"] = as_we

    return found


def _units_misread(overview: str, said: Mapping[str, str]) -> list[str]:
    """Each figure's name the overview follows with another unit of what the
    figure measures: "{duration} hours" would go out as "7 minutes 12 seconds hours".

    Read against the figure as prose says it, which is what goes in: its tile's "7m
    12s" ends in no unit."""
    return [written for written, _ in units_against_their_figures(
        overview,
        {name: Figure(given=figure, written=figure) for name, figure in said.items()},
        kinds={},
        day=None)]
