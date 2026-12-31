"""The kinds of dump the record's tables hold, beside the events, and the steps
each has taken from its first shape (`core.stored`).

The account's rows are the events', and are written and read with
`incident_events.EVENT_SHAPES`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

from core.stored import Shapes, Stored
from incident_events import with_its_pages_apart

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
# A call Argus made out of its process: what was sent and what came back, together.
RECORDED_CALL: Final = "recorded-call"


def of_no_recorded_service(raw: Stored) -> Stored:
    """A change stored before a flag's said whose the flag is. It is passed on as it
    stands: absent, the service is read as `None`, which is where every flag was
    when it was made. The step is for the reader of the release before, which would
    pass over the service of a newer one and look for the flag in the wrong place."""
    return raw


def under_no_other_name(raw: Stored) -> Stored:
    """A change stored before one said what the platform calls its service. It is passed on
    as it stands: absent, the name is read as `None`, and the change is spoken of by the
    service's own. The step is for the reader of the release before, which would pass over
    the name in a newer one, and send whoever turns the sync back on to an application the
    platform does not have."""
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


# What a postmortem said among its assumptions of a page other incidents shared, before it
# was a field, and what sat between a file's path and the revision it ran at.
_A_SHARED_PAGE: Final = re.compile(r"Shared page: .* was also about (\d+) other incident")
_AT_THE_REVISION: Final = " at "


def with_its_facts_as_fields(raw: Stored) -> Stored:
    """A postmortem stored before it had a field for how many incidents shared its page,
    or for the path of a file as it ran: both are read, once, out of the sentences that
    said them. What says neither is passed on as it stands."""
    if not isinstance(raw, dict):
        return raw

    stepped = {**raw}
    shared = [found for said in _the_items_of(raw.get("assumptions")) if isinstance(said, str)
              and (found := _A_SHARED_PAGE.match(said)) is not None]

    if shared:
        stepped["shared_with"] = int(shared[0].group(1))

    if files := _the_items_of(raw.get("as_it_ran_read")):
        stepped["as_it_ran_read"] = [_with_its_path(cited) for cited in files]

    return stepped


def _the_items_of(stored: Stored) -> list[Stored]:
    return stored if isinstance(stored, list) else []


def _with_its_path(cited: Stored) -> Stored:
    if not isinstance(cited, dict) or not isinstance(said := cited.get("text"), str):
        return cited

    path, at, _ = said.split("\n", 1)[0].rpartition(_AT_THE_REVISION)

    return {**cited, "path": path} if at else cited


def with_the_memory_read(raw: Stored) -> Stored:
    """A postmortem stored before a minute could lack its memory. It stands as it was
    written: saying nothing of that is how one whose minutes all have it is written."""
    return raw


def with_no_flag_changed_only_since(raw: Stored) -> Stored:
    """A postmortem stored before a step could be refused because a flag had changed
    only since the incident began. It stands as it was written: every reason it gives
    is one still. The step is for the reader of the release before, which cannot read
    the new one."""
    return raw


def with_no_service_back_first(raw: Stored) -> Stored:
    """A postmortem stored before a step could be refused because the service had come
    back first. It stands as it was written: every reason it gives is one still. The
    step is for the reader of the release before, which cannot read the new one."""
    return raw


def from_before_a_newer_deploy_refused(raw: Stored) -> Stored:
    """A postmortem stored before a rollback could be refused for a revision deployed
    since the incident began. It stands as it was written: every reason it gives is one
    still. The step is for the reader of the release before, which cannot read the new
    one."""
    return raw


def with_no_action_tried_too_often(raw: Stored) -> Stored:
    """A postmortem stored while one of the reasons for refusing was that an action had been
    tried often enough. None holds it: a candidate whose action was taken was always
    passed over before anything could refuse it. As it was."""
    return raw


def from_before_a_blamed_deploy_was_compared(raw: Stored) -> Stored:
    """A postmortem stored before a rollback could be refused because the newest deployment
    is not the one blamed. It stands as it was written: every reason it gives is one still.
    The step is for the reader of the release before, which cannot read the new one."""
    return raw


def with_each_deploy_s_pages_apart(raw: Stored) -> Stored:
    """A postmortem stored while a deploy it lists was said to be from a repository only
    where its pages were known, and said them beside it (`with_its_pages_apart`). What
    lists no such deploy is passed on as it stands."""
    if not isinstance(raw, dict) or not isinstance(cited := raw.get("changes_read"), list):
        return raw

    return {**raw, "changes_read": [
        {**each, "change": with_its_pages_apart(each["change"])}
        if isinstance(each, dict) and "change" in each else each for each in cited
    ]}


def from_before_a_ceiling_refused(raw: Stored) -> Stored:
    """A postmortem stored before a scale-out could be refused at its autoscaler's ceiling. It
    stands as it was written: every reason it gives is one still. The step is for the
    reader of the release before, which cannot read the new one."""
    return raw


def from_before_who_gets_a_flag_was_read(raw: Stored) -> Stored:
    """A postmortem stored before a change to who gets a flag was read as one, or refused
    an action. It stands as it was written: every change and every reason it gives is one
    still. The step is for the reader of the release before, which cannot read either."""
    return raw


def of_no_said_urgency(raw: Stored) -> Stored:
    """An alert stored before an alert said how soon it is walked. It stands as it was
    written: an alert that says nothing of that is read as one whose sender said
    nothing."""
    return raw


# Every kind above, the ones that have taken no step among them. A table's
# writer and its readers take the shape from here alike.
RECORD_SHAPES: Final = Shapes(upcasters={
    ALERT: (of_no_said_urgency,),
    EVIDENCE: (),
    UNDO_DESCRIPTOR: (of_no_recorded_service, under_no_other_name),
    POSTMORTEM: (narrowed_to_nothing, with_no_record_unread, with_no_metrics_unread,
                 with_its_facts_as_fields, with_the_memory_read,
                 with_no_flag_changed_only_since, with_no_service_back_first,
                 from_before_a_newer_deploy_refused, with_no_action_tried_too_often,
                 from_before_a_blamed_deploy_was_compared,
                 with_each_deploy_s_pages_apart,
                 from_before_a_ceiling_refused, from_before_who_gets_a_flag_was_read),
    EXECUTIVE_SYNOPSIS: (),
    FIX_CLAIM: (),
    RECORDED_CALL: ()
})

# What each can hold, as one word that changes when that does (`argus_testkit.digests`),
# beside the shape it was written down at. A case compares both with the models as they
# are, so a kind that comes to hold something new cannot go out without its step.
HELD_AT: Final[Mapping[str, tuple[int, str]]] = {
    ALERT: (2, "0690ba39edc6"),
    EVIDENCE: (1, "28e32a4597a3"),
    UNDO_DESCRIPTOR: (3, "a26e5837ebdc"),
    POSTMORTEM: (14, "51cb30a7e125"),
    EXECUTIVE_SYNOPSIS: (1, "55d5a18a4419"),
    FIX_CLAIM: (1, "a63010f6f5a1"),
    RECORDED_CALL: (1, "0acf45e32b41")
}
