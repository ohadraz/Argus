"""The kinds of dump the record's tables hold, beside the events, and the steps
each has taken from its first shape (`core.stored`).

The account's rows are the events', and are written and read with
`incident_events.EVENT_SHAPES`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

from core.stored import Shapes, Stored, Upcaster, saying_it_lacks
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
    as it stands: that nobody recorded the name is a later step's to say
    (`with_what_a_change_never_recorded`). The step is for the reader of the release
    before, which would pass over the name in a newer one, and send whoever turns the sync
    back on to an application the platform does not have."""
    return raw


# The changes to the deployment platform, by the word each is stored under. A flag is not
# one: the provider has no other name for its service.
_A_SCALE_OUT: Final = "replica-count"
_ON_THE_PLATFORM: Final = ("deployment-revision", _A_SCALE_OUT, "autoscaler-floor",
                           "accelerator-pin")


def with_what_a_change_never_recorded(raw: Stored) -> Stored:
    """A change to the deployment platform stored before it said what the platform calls its
    service, or a scale-out before it said the count it asked for. Neither can be worked
    out, so each is said to be not recorded: a name of `None` says the two are one, which
    nobody established. A scale-out whose count is `null` was one read back without it, and
    is said so too. A flag's change has neither field, and is passed on as it stands."""
    if not isinstance(raw, dict) or raw.get("kind") not in _ON_THE_PLATFORM:
        return raw

    if raw["kind"] != _A_SCALE_OUT:
        return saying_it_lacks(raw, "deployed_as")

    held = {field: value for field, value in raw.items()
            if field != "replicas_asked_for" or value is not None}

    return saying_it_lacks(held, "deployed_as", "replicas_asked_for")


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
    """A postmortem stored before a minute could lack its memory: every minute had it, so
    that none lacked it is a fact, and is said where its detection says nothing of it."""
    if not isinstance(raw, dict):
        return raw

    return _with(raw, "detection", lambda detection: (
        {**detection, "memory_unread": False}
        if isinstance(detection, dict) and "memory_unread" not in detection else detection))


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


def with_what_was_not_recorded(raw: Stored) -> Stored:
    """A postmortem in which a field that one of its sections came to carry was read as
    empty where its row lacked it. Each such field is said to be not recorded.

    What is not the section expected is passed on as it stands, for the model it is read
    as to refuse."""
    if not isinstance(raw, dict):
        return raw

    for section, brought_up in _SECTIONS_BROUGHT_UP.items():
        raw = _with(raw, section, brought_up)

    return raw


def _with(held: dict[str, Stored], field: str, step: Upcaster) -> dict[str, Stored]:
    """`held` with `field` through `step`, or as it stands where it does not have it."""
    return {**held, field: step(held[field])} if field in held else held


def _each(step: Upcaster) -> Upcaster:
    """`step` over every item of a list, and over nothing where there is no list."""
    return lambda listed: [step(item) for item in listed] if isinstance(listed, list) else listed


def _saying_it_lacks(*fields: str, within: Mapping[str, Upcaster] | None = None) -> Upcaster:
    """The step that says of a section that each of `fields` its row lacks was not
    recorded, and takes what it holds `within` through steps of their own."""
    def brought_up(section: Stored) -> Stored:
        if not isinstance(section, dict):
            return section

        for field, step in (within or {}).items():
            section = _with(section, field, step)

        return saying_it_lacks(section, *fields)

    return brought_up


# A piece of evidence, wherever one stands.
_CITED: Final = _saying_it_lacks("address")

# What each column of a postmortem that is a section, or a list of them, came to carry.
_SECTIONS_BROUGHT_UP: Final[Mapping[str, Upcaster]] = {
    "causal_chain": _each(_saying_it_lacks("ruled_out", within={
        "cites": _each(_CITED),
        "ruled_out": _each(_saying_it_lacks("said_by_the_record",
                                            within={"cites": _each(_CITED)}))
    })),
    "timeline": _each(_saying_it_lacks("kind", "channel", "rules_out", "may_rule_out",
                                       "put_back")),
    "hypotheses": _each(_saying_it_lacks("became", "members", "decided_by")),
    "resolution": _each(_saying_it_lacks("came_to", "standing", "sync_left_off",
                                         "left_behind_known", "candidate")),
    "detection": _saying_it_lacks("rule_waits", "rule_wait_unread", "first_told",
                                  within={"said": _CITED}),
    "impact": _saying_it_lacks("error_rates", "rule_series_harm", "latency_harm",
                               "logs_in_the_gap", "metrics_read",
                               within={"rule_series_harm": _saying_it_lacks("unit")}),
    "review": _each(_saying_it_lacks("because")),
    "log_messages_read": _each(_CITED),
    "deployment_changes_read": _each(_CITED),
    "code_read": _each(_CITED),
    "as_it_ran_read": _each(_CITED),
    "uses_outside_read": _each(_CITED),
    "cause_measured": _each(_CITED)
}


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
    UNDO_DESCRIPTOR: (of_no_recorded_service, under_no_other_name,
                      with_what_a_change_never_recorded),
    POSTMORTEM: (narrowed_to_nothing, with_no_record_unread, with_no_metrics_unread,
                 with_its_facts_as_fields, with_the_memory_read,
                 with_no_flag_changed_only_since, with_no_service_back_first,
                 from_before_a_newer_deploy_refused, with_no_action_tried_too_often,
                 from_before_a_blamed_deploy_was_compared,
                 with_each_deploy_s_pages_apart,
                 from_before_a_ceiling_refused, from_before_who_gets_a_flag_was_read,
                 with_what_was_not_recorded),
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
    UNDO_DESCRIPTOR: (4, "52ee863f3bfe"),
    POSTMORTEM: (15, "64ec3368bb5e"),
    EXECUTIVE_SYNOPSIS: (1, "55d5a18a4419"),
    FIX_CLAIM: (1, "a63010f6f5a1"),
    RECORDED_CALL: (1, "0acf45e32b41")
}
