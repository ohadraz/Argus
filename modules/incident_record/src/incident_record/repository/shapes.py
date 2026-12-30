"""The kinds of dump the record's tables hold, beside the events, and the steps
each has taken from its first shape (`core.stored`).

The account's rows are the events', and are written and read with
`incident_events.EVENT_SHAPES`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from core.stored import Shapes, Stored

# The alert an incident was opened for.
ALERT: Final = "alert"
# The evidence a candidate cause was formed on.
EVIDENCE: Final = "evidence"
# A change an action made or planned, as a put-back reads it - a plan and a
# change made are the one shape.
UNDO_DESCRIPTOR: Final = "undo-descriptor"
# The postmortem, every one of its columns together.
POSTMORTEM: Final = "postmortem"
# The executive synopsis, every one of its columns together.
EXECUTIVE_SYNOPSIS: Final = "executive-synopsis"
# The fix Code-Fix claimed before writing any of it.
FIX_CLAIM: Final = "fix-claim"


def of_no_recorded_service(raw: Stored) -> Stored:
    """A change stored before a flag's said whose the flag is. It is passed on as it
    stands: absent, the service is read as `None`, which is where every flag was
    when it was made. The step is for the reader of the release before, which would
    pass over the service of a newer one and look for the flag in the wrong place."""
    return raw


def narrowed_to_nothing(raw: Stored) -> Stored:
    """A postmortem stored before log reads could be narrowed: where it says
    what the logs show of a stretch the metrics missed, none of the reads
    behind it was narrowed. Anything it cannot read so is passed on as it
    stands, for the model it is read as to refuse."""
    if not isinstance(raw, dict):
        return raw

    impact = raw.get("impact")
    if not isinstance(impact, dict):
        return raw

    logs_in_the_gap = impact.get("logs_in_the_gap")
    if not isinstance(logs_in_the_gap, dict):
        return raw

    gap: Stored = {**logs_in_the_gap, "narrowed_to": []}

    return {**raw, "impact": {**impact, "logs_in_the_gap": gap}}


def with_no_record_unread(raw: Stored) -> Stored:
    """A postmortem stored before a step could be refused because a record had gone
    unread. It stands as it was written: every reason it gives is one still. The step
    is for the reader of the release before, which cannot read the new ones."""
    return raw


def with_no_metrics_unread(raw: Stored) -> Stored:
    """A postmortem stored before a step could be refused because the metrics had gone
    unread. It stands as it was written: every reason it gives is one still. The step
    is for the reader of the release before, which cannot read the new one."""
    return raw


# Every kind above, the ones that have taken no step among them. A table's
# writer and its readers take the shape from here alike.
RECORD_SHAPES: Final = Shapes(upcasters={
    ALERT: (),
    EVIDENCE: (),
    UNDO_DESCRIPTOR: (of_no_recorded_service,),
    POSTMORTEM: (narrowed_to_nothing, with_no_record_unread, with_no_metrics_unread),
    EXECUTIVE_SYNOPSIS: (),
    FIX_CLAIM: ()
})

# What each can hold, as one word that changes when that does (`argus_testkit.digests`),
# beside the shape it was written down at. A case compares both with the models as they
# are, so a kind that comes to hold something new cannot go out without its step.
HELD_AT: Final[Mapping[str, tuple[int, str]]] = {
    ALERT: (1, "416933662f94"),
    EVIDENCE: (1, "28e32a4597a3"),
    UNDO_DESCRIPTOR: (2, "55a5742f6c78"),
    POSTMORTEM: (4, "cd300a4690f9"),
    EXECUTIVE_SYNOPSIS: (1, "55d5a18a4419"),
    FIX_CLAIM: (1, "a63010f6f5a1")
}
