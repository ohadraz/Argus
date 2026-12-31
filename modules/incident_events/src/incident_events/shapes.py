"""The steps an event stored by an older release is brought up through, by the
event that took them (`core.stored`).

Internal to `incident_events`. Every other kind of event is at its first shape,
and `stream`, which knows them all, says so of each (`EVENT_SHAPES`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Final

from core import parse_iso, to_iso
from core.models import of_no_said_urgency
from core.stored import Stored, Upcaster, as_it_stands, saying_it_lacks
from evidence_contract import DeploymentComparison
from mitigation_contract import (
    from_before_a_blamed_deploy_was_compared,
    from_before_a_ceiling_refused,
    from_before_a_change_of_who_gets_a_flag_refused,
    from_before_a_newer_deploy_refused,
    with_no_action_tried_too_often,
    with_no_flag_changed_only_since,
    with_no_metrics_unread,
    with_no_record_unread,
    with_no_service_back_first,
)

from incident_events.event import Event
from incident_events.investigation import (
    ChangesRetrieved,
    DeploymentChangesRead,
    LogsRetrieved,
    MetricsRetrieved,
    RetrievalRequested,
    RolloutRead,
)
from incident_events.lifecycle import AlertAcknowledged, StatusChanged
from incident_events.memory import SimilarIncidentsRecalled
from incident_events.mitigation import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    CandidateSelected,
    FlagChangesRetrieved,
    VerdictReached,
)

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


# Saying nothing of that is how a rollout the platform has looked at is written still.
looked_at: Final = as_it_stands(
    "stored before a rollout could be one whose latest change the platform had yet to look at")

# Saying nothing of that is how a rollout with none unavailable is written still.
with_none_unavailable: Final = as_it_stands(
    "stored before a rollout said how many replicas were not available")

# Saying nothing of that is how a rollout of another revision is written still.
with_none_replaced_alike: Final = as_it_stands(
    "stored before a rollout said how many replicas were replaced by ones alike")

with_nothing_deployed_from_no_commit: Final = as_it_stands(
    "stored before what a deployment changed could be that its revisions are no two commits "
    "of one repository")

# Nothing a row holds says which of the revision's deployments it is of, which a later step says
# of it.
with_no_moment_it_landed_at: Final = as_it_stands(
    "stored before what a deployment changed said when it landed, or could be its settings "
    "alone")

# The one host there was has the seven words a file's status is one of.
with_what_became_of_each_file_as_the_host_said_it: Final = as_it_stands(
    "stored while what became of a file was whatever word the code host had for it")

# Such a file was said to carry no diff, which is true of it.
with_no_file_said_to_be_moved: Final = as_it_stands(
    "stored before a file could be said to have been moved, or to be a copy the deployment "
    "made")

from_before_who_gets_a_flag_was_read: Final = as_it_stands(
    "stored before a change to who gets a flag was one of the changes read")

# With no ceiling, what a row recommends is its action. The release before would tell a person
# to scale out.
from_before_a_ceiling_was_recommended_raised: Final = as_it_stands(
    "stored before what is recommended could be to raise an autoscaler's ceiling")

# One that names none is of a revision nobody recorded. The release before would take every
# rollback of the service for the same.
from_before_a_recalled_rollback_said_its_revision: Final = as_it_stands(
    "stored before a rollback an earlier incident tried said which revision it took away")

# One that says none is of a direction nobody recorded. The release before would take a
# revert either way for the same.
from_before_a_recalled_revert_said_its_direction: Final = as_it_stands(
    "stored before a flag's revert an earlier incident tried said which way it switched the flag")

with_every_figure_reported: Final = as_it_stands(
    "stored before a minute of the metrics could lack its memory or its process's start")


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


def with_what_a_deployment_read_never_recorded(raw: Stored) -> Stored:
    """What a deployment changed, stored where a field it did not carry was read as empty.

    Every answer was a diff before one could be anything else, so that it was compared is a
    fact. Whose history it was, which files changed and when it landed are said to be not
    recorded - and one with no files to give a reader claims to list none, since a file its
    lines name would read as one no deploy changed."""
    if not isinstance(raw, dict):
        return raw

    held = saying_it_lacks(_without_the_empty(raw, "service", "sides"),
                           "service", "sides", "deployed_at")
    no_files = raw.get("sides") is None

    return {**held, "comparison": raw.get("comparison", DeploymentComparison.COMPARED.value),
            "lists_every_file": False if no_files else raw.get("lists_every_file", False)}


def with_the_window_it_never_recorded(raw: Stored) -> Stored:
    """A read of the flags stored before it said the window it was read over."""
    if not isinstance(raw, dict):
        return raw

    return saying_it_lacks(_without_the_empty(raw, "window_start", "window_end"),
                           "window_start", "window_end")


def with_the_candidate_it_never_numbered(raw: Stored) -> Stored:
    """An action taken, refused or recommended, stored before a line said the number of the
    candidate it was for. One that says there was none keeps its answer."""
    return saying_it_lacks(raw, "candidate_number") if isinstance(raw, dict) else raw


def with_the_candidate_it_moved_on_to(raw: Stored) -> Stored:
    """A move to the next candidate, stored before it said that candidate's number. There
    always was one, so an empty number is one nobody recorded."""
    if not isinstance(raw, dict):
        return raw

    return saying_it_lacks(_without_the_empty(raw, "candidate_number"), "candidate_number")


def with_the_action_it_never_named(raw: Stored) -> Stored:
    """A verdict stored before it said which action it was about, for which candidate and
    whether it was performed. Only a performed action's was announced then, so that it was
    performed is a fact; the rest is said to be not recorded."""
    if not isinstance(raw, dict):
        return raw

    return saying_it_lacks({"performed": True, **_without_the_empty(raw, "action_type")},
                           "candidate_number", "action_type", "subject")


def with_nobody_said_to_have_moved_it(raw: Stored) -> Stored:
    """A move of the incident stored before one could name the person who reported it. One
    that says no person did keeps its answer."""
    return saying_it_lacks(raw, "reported") if isinstance(raw, dict) else raw


def _without_the_empty(row: dict[str, Stored], *fields: str) -> dict[str, Stored]:
    """`row` less each of `fields` it holds nothing in: for a field that every release that
    carried it had a value for, whose `null` is no answer."""
    return {name: value for name, value in row.items()
            if not (name in fields and value is None)}


# By the event rather than by the name of its kind, so a step cannot be kept
# under a name no event has.
STEPS_TAKEN: Final[Mapping[type[Event], tuple[Upcaster, ...]]] = {
    AlertAcknowledged: (of_no_said_urgency,),
    StatusChanged: (with_nobody_said_to_have_moved_it,),
    RetrievalRequested: (read_whole,),
    LogsRetrieved: (read_whole, with_its_lines_dated),
    MetricsRetrieved: (with_every_figure_reported,),
    ChangesRetrieved: (with_each_deploy_s_pages_apart, from_before_who_gets_a_flag_was_read),
    DeploymentChangesRead: (with_nothing_deployed_from_no_commit, with_no_moment_it_landed_at,
                            with_what_became_of_each_file_as_the_host_said_it,
                            with_no_file_said_to_be_moved,
                            with_what_a_deployment_read_never_recorded),
    RolloutRead: (looked_at, with_none_unavailable, with_none_replaced_alike,
                  with_both_deploys_pages_apart, from_before_who_gets_a_flag_was_read),
    FlagChangesRetrieved: (from_before_who_gets_a_flag_was_read,
                           with_the_window_it_never_recorded),
    CandidateSelected: (with_the_candidate_it_moved_on_to,),
    ActionTaken: (with_the_candidate_it_never_numbered,),
    VerdictReached: (with_the_action_it_never_named,),
    ActionRefused: (with_no_record_unread, with_no_metrics_unread,
                    with_no_flag_changed_only_since, with_no_service_back_first,
                    from_before_a_newer_deploy_refused,
                    with_no_action_tried_too_often,
                    from_before_a_blamed_deploy_was_compared,
                    from_before_a_ceiling_refused,
                    from_before_a_change_of_who_gets_a_flag_refused,
                    with_the_candidate_it_never_numbered),
    ActionRecommended: (from_before_a_ceiling_was_recommended_raised,
                        with_the_candidate_it_never_numbered),
    SimilarIncidentsRecalled: (from_before_a_recalled_rollback_said_its_revision,
                               from_before_a_recalled_revert_said_its_direction)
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
    "status-changed": (2, "9fc67d51c91a"),
    "retrieval-requested": (2, "96fe716b993b"),
    "metrics-retrieved": (2, "69c4f392b80a"),
    "logs-retrieved": (3, "66a09ec2d455"),
    "changes-retrieved": (3, "b419de9529e7"),
    "deployment-changes-read": (6, "f1d298214ee4"),
    "rollout-read": (6, "ad4b58401764"),
    "service-register-read": (1, "40a178ded5ec"),
    "channels-unread": (1, "35ede8a66c10"),
    "flag-changes-retrieved": (3, "bb87ecbe00ac"),
    "placement-recorded": (1, "a3f737680739"),
    "onset-detected": (1, "455f3f83e755"),
    "anchored-on-the-alarm": (1, "45ff7c27091a"),
    "hypothesis-formed": (1, "1e131eb28580"),
    "candidate-selected": (2, "14a6805e906c"),
    "action-refused": (11, "a9901e71402f"),
    "action-recommended": (3, "17917860e9e3"),
    "alarm-disproven": (1, "ed9955cd5eff"),
    "platform-unavailable": (1, "8973ea529199"),
    "retrieval-unanswered": (1, "4de2959fad69"),
    "result-withheld": (1, "cf3cd5d54ca8"),
    "action-taken": (2, "aca2306be6eb"),
    "verdict-reached": (2, "495f3522df62"),
    "mitigation-resumed": (1, "9416906d272c"),
    "change-undone": (1, "174e4bffe81d"),
    "fix-attempted": (1, "ba92c325dba9"),
    "postmortem-written": (1, "1a5c9e29142f"),
    "executive-synopsis-written": (1, "04cdcf67498f"),
    "executive-synopsis-withheld": (1, "14070d42125f"),
    "similar-incidents-recalled": (3, "5989fbc6e98a"),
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
