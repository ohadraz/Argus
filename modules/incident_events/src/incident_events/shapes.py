"""The steps an event stored by an older release is brought up through, by the
event that took them (`core.stored`).

Internal to `incident_events`. Every other kind of event is at its first shape,
and `stream`, which knows them all, says so of each (`EVENT_SHAPES`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Final

from core import parse_iso, to_iso
from core.stored import Stored, Upcaster

from incident_events.event import Event
from incident_events.investigation import (
    ChangesRetrieved,
    DeploymentChangesRead,
    LogsRetrieved,
    MetricsRetrieved,
    RetrievalRequested,
    RolloutRead,
)
from incident_events.lifecycle import AlertAcknowledged
from incident_events.memory import SimilarIncidentsRecalled
from incident_events.mitigation import ActionRecommended, ActionRefused, FlagChangesRetrieved

# What the read tier's own word about a read opened with, where it was stored among
# the lines the service logged.
_THE_READ_TIER_S_WORD: Final = "WARN argus-read-mcp: "

# The page every deploy that said where it came from had, while its pages were said beside
# its repository.
_A_PAGE_IT_ALWAYS_HAD: Final = "revision_address"

# Every page that was said beside it then. Named here rather than asked of the model they are
# held in now, which may come to hold others while a stored row does not.
_THE_PAGES_SAID_BESIDE_IT: Final = frozenset({
    "repository_address", _A_PAGE_IT_ALWAYS_HAD, "files_address", "directory_address"
})


def read_whole(raw: Stored) -> Stored:
    """A log request or read stored before reads could be narrowed: every one
    of them was a read of the whole window. Anything but a mapping is passed
    on as it stands, for the model it is read as to refuse."""
    if not isinstance(raw, dict):
        return raw

    return {**raw, "containing": None}


def with_its_lines_dated(raw: Stored) -> Stored:
    """A log read stored as lines of text, each opening with its time, as the entries
    those lines were.

    A line is dated as the read tier dated it when it returned it: by what stands
    before its first space. One nothing dates belongs to the entry above it, or is
    left out where there is none. What the read tier said of the read is left out
    too, since the service never logged it. Anything but lines of text is passed on
    as it stands, for the event to refuse.
    """
    if not isinstance(raw, dict) or not isinstance(lines := raw.get("lines"), list):
        return raw

    texts = [line for line in lines if isinstance(line, str)]
    if len(texts) != len(lines):
        return raw

    kept = {name: value for name, value in raw.items() if name != "lines"}

    return {**kept, "entries": _the_entries_of(texts)}


def _the_entries_of(lines: Iterable[str]) -> list[Stored]:
    entries: list[tuple[str, list[str]]] = []
    for line in lines:
        if line.startswith(_THE_READ_TIER_S_WORD):
            continue

        first, *under_it = line.split("\n")
        when, _, said = first.partition(" ")
        try:
            entries.append((to_iso(parse_iso(when)), [said, *under_it]))
        except ValueError:
            if entries:
                entries[-1][1].append(line)

    return [{"at": at, "text": "\n".join(held)} for at, held in entries]


def looked_at(raw: Stored) -> Stored:
    """A rollout read stored before one could say the platform had yet to look at
    the latest change. It stands as it was written: saying nothing of that is how
    a rollout the platform has looked at is written still."""
    return raw


def with_none_unavailable(raw: Stored) -> Stored:
    """A rollout read stored before one could say how many replicas were not
    available. It stands as it was written: saying nothing of that is how a rollout
    with none unavailable is written still."""
    return raw


def with_none_replaced_alike(raw: Stored) -> Stored:
    """A rollout read stored before one could say how many replicas were replaced by
    ones alike. It stands as it was written: saying nothing of that is how a rollout
    of another revision is written still."""
    return raw


def with_no_record_unread(raw: Stored) -> Stored:
    """A refusal stored before one could be that a record had gone unread. It stands
    as it was written: every reason it could give is one still. The step is for the
    reader of the release before, which cannot read the new ones."""
    return raw


def with_no_metrics_unread(raw: Stored) -> Stored:
    """A refusal stored before one could be that the metrics had gone unread. It stands
    as it was written: every reason it could give is one still. The step is for the
    reader of the release before, which cannot read the new one."""
    return raw


def with_nothing_deployed_from_no_commit(raw: Stored) -> Stored:
    """What a deployment changed, stored before the answer could be that its revisions
    are no two commits of one repository. It stands as it was written: every answer it
    could hold is one still. The step is for the reader of the release before, which
    cannot read the new one."""
    return raw


def with_no_moment_it_landed_at(raw: Stored) -> Stored:
    """What a deployment changed, stored before the answer said when that deployment
    landed, or could be that it changed the settings alone. It stands as it was written:
    nothing it holds says which of the revision's deployments it is of, and saying
    nothing of that is how it is read. The step is for the reader of the release before,
    which cannot read the new answer."""
    return raw


def with_what_became_of_each_file_as_the_host_said_it(raw: Stored) -> Stored:
    """What a deployment changed, stored while what became of a file was whatever word the
    code host had for it. It stands as it was written: the one host there was has the
    seven words a file's status is one of."""
    return raw


def with_no_file_said_to_be_moved(raw: Stored) -> Stored:
    """What a deployment changed, stored before a file could be said to have been moved,
    or to be a copy the deployment made. It stands as it was written: such a file was said
    to carry no diff, which is true of it. The step is for the reader of the release
    before, which cannot read the new reason."""
    return raw


def with_no_flag_changed_only_since(raw: Stored) -> Stored:
    """A refusal stored before a step could be refused because a flag had changed only
    since the incident began. It stands as it was written: every reason it could give
    is one still. The step is for the reader of the release before, which cannot read
    the new one."""
    return raw


def with_no_service_back_first(raw: Stored) -> Stored:
    """A refusal stored before a step could be refused because the service had come
    back first. It stands as it was written: every reason it could give is one still.
    The step is for the reader of the release before, which cannot read the new one."""
    return raw


def from_before_a_newer_deploy_refused(raw: Stored) -> Stored:
    """A refusal stored before a rollback could be refused for a revision deployed
    since the incident began. It stands as it was written: every reason it could give
    is one still. The step is for the reader of the release before, which cannot read
    the new one."""
    return raw


def with_no_action_tried_too_often(raw: Stored) -> Stored:
    """A refusal stored while one of the reasons for refusing was that an action had been
    tried often enough. None holds it: a candidate whose action was taken was always
    passed over before anything could refuse it. As it was."""
    return raw


def from_before_a_blamed_deploy_was_compared(raw: Stored) -> Stored:
    """A refusal stored before a rollback could be refused because the newest deployment is
    not the one blamed. It stands as it was written: every reason it could give is one
    still. The step is for the reader of the release before, which cannot read the new
    one."""
    return raw


def from_before_a_ceiling_refused(raw: Stored) -> Stored:
    """A refusal stored before a scale-out could be refused at its autoscaler's ceiling. It
    stands as it was written: every reason it could give is one still. The step is for the
    reader of the release before, which cannot read the new one."""
    return raw


def from_before_a_change_of_who_gets_a_flag_refused(raw: Stored) -> Stored:
    """A refusal stored before an action could be refused because what changed was who gets
    the flag. It stands as it was written: every reason it could give is one still. The
    step is for the reader of the release before, which cannot read the new one."""
    return raw


def from_before_who_gets_a_flag_was_read(raw: Stored) -> Stored:
    """A read of what changed stored before a change to who gets a flag was one. It stands
    as it was written: every change it holds is a switch or a deploy. The step is for the
    reader of the release before, which cannot read the new kind."""
    return raw


def from_before_a_ceiling_was_recommended_raised(raw: Stored) -> Stored:
    """A recommendation stored before one could be to raise an autoscaler's ceiling. It
    stands as it was written: with no ceiling, what it recommends is its action. The step
    is for the reader of the release before, which would tell a person to scale out."""
    return raw


def from_before_a_recalled_rollback_said_its_revision(raw: Stored) -> Stored:
    """A recall stored before a rollback an earlier incident tried said which revision it took
    away. It stands as it was written: one that names none is of a revision nobody recorded.
    The step is for the reader of the release before, which would take every rollback of the
    service for the same."""
    return raw


def of_no_said_urgency(raw: Stored) -> Stored:
    """An alert's receipt stored before an alert said how soon it is walked. It stands as it was
    written: an alert that says nothing of that is read as one whose sender said
    nothing."""
    return raw


def with_every_figure_reported(raw: Stored) -> Stored:
    """A read of the metrics stored before a minute could lack its memory or its
    process's start. It stands as it was written: every minute of it has both."""
    return raw


def with_its_pages_apart(raw: Stored) -> Stored:
    """A change stored while where it opens was said beside its repository, with its
    pages as `RevisionSource` holds them: apart, as one value. Anything else - no change,
    one with no source, one that has them apart already - is passed on as it stands.

    Public because the record's postmortem lists the changes read, each as an event holds
    it, and is brought up by the same step."""
    if not isinstance(raw, dict) or not isinstance(source := raw.get("revision_source"), dict) \
            or _A_PAGE_IT_ALWAYS_HAD not in source:
        return raw

    pages = {name: value for name, value in source.items() if name in _THE_PAGES_SAID_BESIDE_IT}
    beside = {name: value for name, value in source.items() if name not in pages}

    return {**raw, "revision_source": {**beside, "pages": pages}}


def with_each_deploy_s_pages_apart(raw: Stored) -> Stored:
    """The changes read, stored while a deploy was said to be from a repository only
    where its pages were known, and said them beside it (`with_its_pages_apart`).
    Anything but a list of changes is passed on as it stands, for the event to refuse."""
    if not isinstance(raw, dict) or not isinstance(changes := raw.get("changes"), list):
        return raw

    return {**raw, "changes": [with_its_pages_apart(change) for change in changes]}


def with_both_deploys_pages_apart(raw: Stored) -> Stored:
    """A rollout read stored while a deploy's pages were said beside its repository, as
    `with_each_deploy_s_pages_apart` has it of the changes read: of the deploy going out,
    and of the one before it."""
    if not isinstance(raw, dict) or not isinstance(account := raw.get("account"), dict):
        return raw

    between: dict[str, Stored] = {name: with_its_pages_apart(account[name])
                                  for name in ("going_out", "before_it") if name in account}

    return {**raw, "account": {**account, **between}}


# By the event rather than by the name of its kind, so a step cannot be kept
# under a name no event has.
STEPS_TAKEN: Final[Mapping[type[Event], tuple[Upcaster, ...]]] = {
    AlertAcknowledged: (of_no_said_urgency,),
    RetrievalRequested: (read_whole,),
    LogsRetrieved: (read_whole, with_its_lines_dated),
    MetricsRetrieved: (with_every_figure_reported,),
    ChangesRetrieved: (with_each_deploy_s_pages_apart, from_before_who_gets_a_flag_was_read),
    DeploymentChangesRead: (with_nothing_deployed_from_no_commit, with_no_moment_it_landed_at,
                            with_what_became_of_each_file_as_the_host_said_it,
                            with_no_file_said_to_be_moved),
    RolloutRead: (looked_at, with_none_unavailable, with_none_replaced_alike,
                  with_both_deploys_pages_apart, from_before_who_gets_a_flag_was_read),
    FlagChangesRetrieved: (from_before_who_gets_a_flag_was_read,),
    ActionRefused: (with_no_record_unread, with_no_metrics_unread,
                    with_no_flag_changed_only_since, with_no_service_back_first,
                    from_before_a_newer_deploy_refused,
                    with_no_action_tried_too_often,
                    from_before_a_blamed_deploy_was_compared,
                    from_before_a_ceiling_refused,
                    from_before_a_change_of_who_gets_a_flag_refused),
    ActionRecommended: (from_before_a_ceiling_was_recommended_raised,),
    SimilarIncidentsRecalled: (from_before_a_recalled_rollback_said_its_revision,)
}

# What each kind of event can hold, as one word that changes when that does
# (`argus_testkit.digests`), beside the shape it was written down at. A case compares
# both with the events as they are, so one that comes to hold something new cannot go
# out without its step.
HELD_AT: Final[Mapping[str, tuple[int, str]]] = {
    "alert-acknowledged": (2, "cdd52011ab19"),
    "agent-invoked": (1, "7406616bc981"),
    "awaiting-recovery": (1, "301505eeff8d"),
    "recovery-checked": (1, "3d6e84de8477"),
    "status-changed": (1, "1435a6bbcfd9"),
    "retrieval-requested": (2, "96fe716b993b"),
    "metrics-retrieved": (2, "69c4f392b80a"),
    "logs-retrieved": (3, "66a09ec2d455"),
    "changes-retrieved": (3, "b419de9529e7"),
    "deployment-changes-read": (5, "4f975484735d"),
    "rollout-read": (6, "ad4b58401764"),
    "service-register-read": (1, "40a178ded5ec"),
    "channels-unread": (1, "35ede8a66c10"),
    "flag-changes-retrieved": (2, "fe5ba30dfdce"),
    "placement-recorded": (1, "a3f737680739"),
    "onset-detected": (1, "455f3f83e755"),
    "anchored-on-the-alarm": (1, "45ff7c27091a"),
    "hypothesis-formed": (1, "1e131eb28580"),
    "candidate-selected": (1, "92abd192bbba"),
    "action-refused": (10, "0c33079682d8"),
    "action-recommended": (2, "6350ca9047dd"),
    "alarm-disproven": (1, "ed9955cd5eff"),
    "platform-unavailable": (1, "8973ea529199"),
    "retrieval-unanswered": (1, "4de2959fad69"),
    "result-withheld": (1, "cf3cd5d54ca8"),
    "action-taken": (1, "8e8a18efea5f"),
    "verdict-reached": (1, "58178be466e6"),
    "mitigation-resumed": (1, "9416906d272c"),
    "change-undone": (1, "174e4bffe81d"),
    "fix-attempted": (1, "ba92c325dba9"),
    "postmortem-written": (1, "1a5c9e29142f"),
    "executive-synopsis-written": (1, "04cdcf67498f"),
    "executive-synopsis-withheld": (1, "14070d42125f"),
    "similar-incidents-recalled": (2, "69a74684817c"),
    "candidates-reordered": (1, "5f2a1c7229a0"),
    "incident-remembered": (1, "9c8aea0586c9"),
    "remembering-failed": (1, "72df52b61758"),
    "nobody-has-started": (1, "10a91579bb89"),
    "alert-joined": (1, "7dd2b9faecb1"),
    "joined-alert-settled": (1, "3015770fa531"),
    "step-run-again": (1, "c2b75b86a5b3"),
    "communication-failed": (1, "b334a27c8ba1"),
    "person-wrote": (1, "4a0b9eabf3f5"),
    "message-understood": (1, "cd45e98343d3"),
    "resolution-offered": (1, "26760d59d52d"),
    "withdrawal-offered": (1, "d49f6d129a5a"),
    "offer-expired": (1, "4bb11d20567c"),
    "lead-weighed": (1, "b43a73be44cc"),
    "question-answered": (1, "efa22f3706a9")
}
