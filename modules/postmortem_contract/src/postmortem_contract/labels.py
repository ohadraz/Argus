"""The labels the executive summary leads to a row of the document by, and the
summary said where there are no rows.

The writer puts a label in the summary it stores, and the walk publishes that
summary to destinations that have none of the document's rows. So the label and
the rule that leaves it out are together here, where both install them.
"""

from __future__ import annotations

import re
from typing import Final

# How an action item is named in conversation: `AI-1`, `AI-2`.
ACTION_ITEM_PREFIX: Final = "AI-"

# How a candidate is labelled: `C1`, `C2`.
CANDIDATE_PREFIX: Final = "C"

# A candidate's label as the summary writes it after the candidate's place, and
# an action item's after what it is about.
_A_ROW_S_LABEL: Final = re.compile(rf" \((?:{CANDIDATE_PREFIX}\d+|{ACTION_ITEM_PREFIX}\d+)\)")
# An action item named as what is left to do - "writing it again is AI-3" - and
# what it says where there is no such row: every item the summary names so is
# open, and nobody's.
_IS_AN_ITEM: Final = re.compile(rf" is {ACTION_ITEM_PREFIX}\d+")
_IS_LEFT_TO_A_PERSON: Final = " is left to a person"


def said_off_the_page(summary: str) -> str:
    """The summary as said where the document's rows are not: without the
    label after each candidate's place or an action item's subject, which leads
    to its row on the page and to nothing anywhere else. What comes before it
    still says which it was. Where an item's label is what the sentence ends on,
    it says what the item is instead: left to a person."""
    return _IS_AN_ITEM.sub(_IS_LEFT_TO_A_PERSON, _A_ROW_S_LABEL.sub("", summary))
