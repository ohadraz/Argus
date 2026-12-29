"""How a value is said in words, once for everybody who says one.

A list of names, a day, a time of day, a span, a level, a revision, and the first letter
of a sentence. An agent's brief, the account's lines, a page and the postmortem each
say these, and a value said two ways reads as two values.

Plain values in and plain values out: nothing here knows an incident, an event or
any type of Argus's. What needs one to be said is said beside it - an action in
`mitigation_contract`, an event in `narration`.
"""

from __future__ import annotations

from wording.days import A_DAY_SAID, said_as_a_day, said_as_a_time, the_day_said
from wording.levels import said_as_a_level, said_exactly
from wording.lists import said_as_a_list
from wording.revisions import A_REVISION, said_short, short_form, the_revision_named
from wording.sentences import as_a_sentence_goes_on, as_a_sentence_opens
from wording.spans import said_as_a_span

__all__ = [
    "A_DAY_SAID",
    "A_REVISION",
    "as_a_sentence_goes_on",
    "as_a_sentence_opens",
    "said_as_a_day",
    "said_as_a_level",
    "said_as_a_list",
    "said_as_a_span",
    "said_as_a_time",
    "said_exactly",
    "said_short",
    "short_form",
    "the_day_said",
    "the_revision_named"
]
