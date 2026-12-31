"""The steps an event stored by an older release is brought up through.

What most steps write is asked of the event they bring a row up to, where the row is
read back (`test_stream`). Here is what every step does with a row it cannot write to,
what the step a change takes wherever it is held does with one, and what is said of a
field that an older event never recorded.
"""

from __future__ import annotations

from typing import get_args

import pytest
from argus_testkit import (
    Scenario,
    WrittenDown,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
    the_number_says_what_it_holds,
    what_it_holds,
)
from conversation_contract import Report, ReportChannel
from core import new_id, parse_iso
from core.models import IncidentStatus
from core.stored import FIRST_SHAPE, NOT_RECORDED, Shapes, Stored, up_to_date
from evidence_contract import (
    ChangeEvent,
    ChangeKind,
    DeploymentComparison,
    FileRead,
    FileStatus,
    NoDiff,
    RevisionPages,
    RevisionSource,
    Side,
)
from incident_events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    CandidateSelected,
    DeploymentChangesRead,
    FlagChangesRetrieved,
    StatusChanged,
    VerdictReached,
    parse_stored_event,
)
from incident_events.event import Event
from incident_events.shapes import HELD_AT, STEPS_TAKEN, with_its_pages_apart
from incident_events.stream import EVENT_SHAPES, IncidentEvent
from mitigation_contract import REVERT_FEATURE_FLAG, Refusal, Verdict
from pydantic import ValidationError

# A row holding no fields by name - nothing a step can write a field to.
SOME_ROW_THAT_IS_NO_MAPPING: Stored = ["said", "something"]

# One event of each kind that came to carry more, with something in every field it can.
SOME_EVENTS_SAYING_ALL_THEY_CAN: dict[type[Event], Event] = {
    StatusChanged: StatusChanged(
        incident_id=new_id(), to_status=IncidentStatus.RESOLVED,
        reported=Report(channel=ReportChannel.ARGUS_UI, by="Dana")),
    FlagChangesRetrieved: FlagChangesRetrieved(
        incident_id=new_id(), changes=[], window_start="2026-08-30T09:58:00Z",
        window_end="2026-08-30T10:58:00Z"),
    ActionTaken: ActionTaken(
        incident_id=new_id(), hypothesis_id=new_id(), candidate_number=2,
        action_type=REVERT_FEATURE_FLAG, subject="kuki-flag"),
    ActionRefused: ActionRefused(
        incident_id=new_id(), hypothesis_id=new_id(), candidate_number=2,
        refusal=Refusal.NO_MITIGATION_PROPOSED),
    ActionRecommended: ActionRecommended(
        incident_id=new_id(), hypothesis_id=new_id(), candidate_number=2,
        action_type=REVERT_FEATURE_FLAG, subject="kuki-flag"),
    CandidateSelected: CandidateSelected(
        incident_id=new_id(), hypothesis_id=new_id(), candidate_number=2),
    VerdictReached: VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), candidate_number=2,
        outcome=Verdict.CONFIRMED, action_type=REVERT_FEATURE_FLAG, subject="kuki-flag",
        performed=True),
    DeploymentChangesRead: DeploymentChangesRead(
        incident_id=new_id(), revision="7c3ca00", said=["some line"], lists_every_file=True,
        comparison=DeploymentComparison.COMPARED, service="io-shop",
        sides=[Side(files=[FileRead(path="src/some.py", status=FileStatus.MODIFIED)])],
        deployed_at=parse_iso("2026-08-30T09:58:00Z"))
}

# Every kind of event there is, by the name it is stored under.
EVERY_EVENT: dict[str, type[Event]] = {
    event.model_fields["kind"].default: event
    for event in get_args(get_args(IncidentEvent.__value__)[0])
}


@pytest.mark.unit
@pytest.mark.parametrize("event", list(STEPS_TAKEN))
def test_a_row_that_is_no_mapping_is_passed_through_every_step_as_it_stands(
        event: type[Event]) -> None:
    # Not refused by the step: a step that raised over it would say so in its
    # own words, where the model the row is read as refuses it in the
    # validator's, as it refuses any row it cannot read.
    kind = event.model_fields["kind"].default

    Scenario() \
        .given(shapes := Shapes(upcasters={kind: STEPS_TAKEN[event]})) \
        .when(lambda: up_to_date(kind, FIRST_SHAPE, SOME_ROW_THAT_IS_NO_MAPPING, shapes)) \
        .then(the_answer_was(SOME_ROW_THAT_IS_NO_MAPPING))


@pytest.mark.unit
@pytest.mark.parametrize("kind", list(EVERY_EVENT))
def test_an_event_that_holds_something_new_has_taken_a_step(kind: str) -> None:
    # An older relay passes over for good a row it cannot read, unless the row says that
    # it is newer. Nothing else fails where a value is added to an enum two packages away.
    Scenario() \
        .given(event := EVERY_EVENT[kind]) \
        .when(lambda: what_it_holds(event)) \
        .then(the_number_says_what_it_holds(kind, EVENT_SHAPES.current(kind),
                                            WrittenDown(*HELD_AT[kind])))


@pytest.mark.unit
@pytest.mark.parametrize("where_its_files_open", [
    {"files_address": "https://code.invalid/kuki/shop/files"}, {"files_address": None}, {}
], ids=["said", "nowhere", "from before it was carried"])
def test_a_deploy_stored_with_its_pages_beside_its_repository_comes_back_with_them_apart(
    where_its_files_open: dict[str, Stored]
) -> None:
    some_repository = "kuki/shop"
    some_directory = "deploy"
    some_pages: dict[str, Stored] = {
        "repository_address": "https://code.invalid/kuki/shop",
        "revision_address": "https://code.invalid/kuki/shop/commit",
        "directory_address": "https://code.invalid/kuki/shop/deploy",
        **where_its_files_open
    }
    a_deploy = ChangeEvent(kind=ChangeKind.DEPLOY, reference="7c3ca00", summary="some summary",
                           occurred_at=parse_iso("2026-08-30T09:58:00Z"))
    as_stored: Stored = {
        **a_deploy.model_dump(mode="json"),
        "revision_source": {"repository": some_repository, "directory": some_directory,
                            **some_pages}
    }

    Scenario() \
        .given(as_stored) \
        .when(lambda: ChangeEvent.model_validate(with_its_pages_apart(as_stored))) \
        .then(the_answer_was(a_deploy.model_copy(update={"revision_source": RevisionSource(
            repository=some_repository,
            directory=some_directory,
            pages=RevisionPages.model_validate(some_pages)
        )})))


@pytest.mark.unit
@pytest.mark.parametrize("stored", [
    None,
    "kuki/shop",
    {"reference": "kuki-flag", "revision_source": None},
    {"reference": "kuki-flag"},
    {"revision_source": {"repository": "kuki/shop", "directory": "deploy", "pages": None}},
    {"revision_source": {"repository": "kuki/shop", "directory": None,
                         "pages": {"repository_address": "https://code.invalid/kuki/shop",
                                   "revision_address": "https://code.invalid/kuki/shop/commit"}}}
], ids=["none", "no mapping", "from nowhere", "saying nothing of where", "with no pages",
        "with its pages apart"])
def test_what_has_no_pages_beside_its_repository_is_passed_on_as_it_stands(
    stored: Stored
) -> None:
    Scenario() \
        .when(lambda: with_its_pages_apart(stored)) \
        .then(the_answer_was(stored))


@pytest.mark.unit
def test_what_a_deployment_changed_stored_before_it_said_when_it_landed_says_so_of_none()\
        -> None:
    # Not guessed from anything else it holds: nothing in it says which of the changes
    # read it is about.
    kind = "deployment-changes-read"
    before_it_was_said = FIRST_SHAPE + 1
    a_read = DeploymentChangesRead(incident_id=new_id(), revision="7c3ca00",
                                   said=["some line"],
                                   lists_every_file=False,
                                   comparison=DeploymentComparison.COMPARED,
                                   service=NOT_RECORDED,
                                   sides=NOT_RECORDED,
                                   deployed_at=NOT_RECORDED)
    as_stored = a_read.model_dump(mode="json", exclude={"deployed_at"})

    Scenario() \
        .given(as_stored) \
        .when(lambda: DeploymentChangesRead.model_validate(
            up_to_date(kind, before_it_was_said, as_stored, EVENT_SHAPES))) \
        .then(the_answer_was(a_read))


@pytest.mark.unit
@pytest.mark.parametrize(("event", "never_recorded", "read_as"), [
    (StatusChanged, ["reported"], {"reported": NOT_RECORDED}),
    (FlagChangesRetrieved, ["window_start", "window_end"],
     {"window_start": NOT_RECORDED, "window_end": NOT_RECORDED}),
    (ActionTaken, ["candidate_number"], {"candidate_number": NOT_RECORDED}),
    (ActionRefused, ["candidate_number"], {"candidate_number": NOT_RECORDED}),
    (ActionRecommended, ["candidate_number"], {"candidate_number": NOT_RECORDED}),
    (CandidateSelected, ["candidate_number"], {"candidate_number": NOT_RECORDED}),
    (VerdictReached, ["candidate_number", "action_type", "subject", "performed"],
     {"candidate_number": NOT_RECORDED, "action_type": NOT_RECORDED, "subject": NOT_RECORDED,
      "performed": True}),
    (DeploymentChangesRead,
     ["lists_every_file", "comparison", "service", "sides", "deployed_at"],
     {"lists_every_file": False, "comparison": DeploymentComparison.COMPARED,
      "service": NOT_RECORDED, "sides": NOT_RECORDED, "deployed_at": NOT_RECORDED})
], ids=lambda given: given.__name__ if isinstance(given, type) else "")
def test_what_an_event_never_recorded_is_said_to_be_not_recorded_or_the_fact_it_was(
        event: type[Event], never_recorded: list[str], read_as: dict[str, object]) -> None:
    # Read as empty, a field nobody recorded says that there was none. Where every event
    # of that release was the one thing - performed, compared - that is what it says.
    kind = event.model_fields["kind"].default
    the_shape_before = EVENT_SHAPES.current(kind) - 1
    published = SOME_EVENTS_SAYING_ALL_THEY_CAN[event]

    Scenario() \
        .given(as_stored := published.model_dump(mode="json", exclude=set(never_recorded))) \
        .when(lambda: parse_stored_event(kind, the_shape_before, as_stored)) \
        .then(the_answer_was(published.model_copy(update=read_as)))


@pytest.mark.unit
@pytest.mark.parametrize(("event", "none_of_it"), [
    (StatusChanged, "reported"), (ActionTaken, "candidate_number"),
    (ActionRefused, "candidate_number"), (ActionRecommended, "candidate_number"),
    (VerdictReached, "candidate_number"), (VerdictReached, "subject"),
    (DeploymentChangesRead, "deployed_at")
], ids=lambda given: given.__name__ if isinstance(given, type) else given)
def test_an_older_event_that_says_there_was_none_keeps_its_answer(
        event: type[Event], none_of_it: str) -> None:
    kind = event.model_fields["kind"].default
    the_shape_before = EVENT_SHAPES.current(kind) - 1
    published = SOME_EVENTS_SAYING_ALL_THEY_CAN[event].model_copy(update={none_of_it: None})

    Scenario() \
        .given(as_stored := published.model_dump(mode="json")) \
        .when(lambda: parse_stored_event(kind, the_shape_before, as_stored)) \
        .then(the_answer_was(published))


@pytest.mark.unit
@pytest.mark.parametrize(("event", "left_empty"), [
    (FlagChangesRetrieved, "window_start"), (CandidateSelected, "candidate_number"),
    (VerdictReached, "action_type"), (DeploymentChangesRead, "service")
], ids=lambda given: given.__name__ if isinstance(given, type) else given)
def test_an_older_event_empty_where_there_always_was_something_did_not_record_it(
        event: type[Event], left_empty: str) -> None:
    kind = event.model_fields["kind"].default
    the_shape_before = EVENT_SHAPES.current(kind) - 1
    published = SOME_EVENTS_SAYING_ALL_THEY_CAN[event]

    Scenario() \
        .given(as_stored := {**published.model_dump(mode="json"), left_empty: None}) \
        .when(lambda: parse_stored_event(kind, the_shape_before, as_stored)) \
        .then(the_answer_was(published.model_copy(update={left_empty: NOT_RECORDED})))


@pytest.mark.unit
@pytest.mark.parametrize("sides", [{}, {"sides": None}], ids=["absent", "empty"])
def test_a_deployment_s_changes_stored_without_their_files_claim_to_list_none(
        sides: dict[str, Stored]) -> None:
    # Its lines name files no reader can find in it, so claiming to list every file would
    # let a reader say of each that no deploy changed it.
    kind = "deployment-changes-read"
    published = SOME_EVENTS_SAYING_ALL_THEY_CAN[DeploymentChangesRead]
    without_its_files: dict[str, object] = {"sides": NOT_RECORDED, "lists_every_file": False}

    Scenario() \
        .given(as_stored := {**published.model_dump(mode="json", exclude={"sides"}), **sides}) \
        .when(lambda: parse_stored_event(kind, EVENT_SHAPES.current(kind) - 1, as_stored)) \
        .then(the_answer_was(published.model_copy(update=without_its_files)))


@pytest.mark.unit
@pytest.mark.parametrize(("event", "field"), [
    (event, field) for event, fields in {
        StatusChanged: ["reported"],
        FlagChangesRetrieved: ["window_start", "window_end"],
        ActionTaken: ["candidate_number"],
        ActionRefused: ["candidate_number"],
        ActionRecommended: ["candidate_number"],
        CandidateSelected: ["candidate_number"],
        VerdictReached: ["candidate_number", "action_type", "subject", "performed"],
        DeploymentChangesRead: ["lists_every_file", "comparison", "service", "sides",
                                "deployed_at"]
    }.items() for field in fields
], ids=lambda given: given.__name__ if isinstance(given, type) else given)
def test_an_event_of_this_release_that_leaves_one_out_is_refused(event: type[Event],
                                                                 field: str) -> None:
    # Whoever publishes it has to say which it is: none, or the value.
    published = SOME_EVENTS_SAYING_ALL_THEY_CAN[event]

    Scenario() \
        .given(without_it := published.model_dump(mode="json", exclude={field})) \
        .when(attempting(lambda: event.model_validate(without_it))) \
        .then(all_of(an_error_was_raised(ValidationError), the_error_mentioned(field)))


@pytest.mark.unit
def test_what_became_of_a_file_stored_as_the_host_s_word_comes_back_as_argus_s_own() -> None:
    # The seven words are the ones the host sent, so every row says one of them.
    kind = "deployment-changes-read"
    before_it_was_a_type = FIRST_SHAPE + 2
    a_read = DeploymentChangesRead(
        incident_id=new_id(), revision="7c3ca00", said=["some line"],
        sides=[Side(files=[FileRead(path="src/some.py", status=FileStatus.RENAMED)])],
        lists_every_file=False,
        comparison=DeploymentComparison.COMPARED,
        service=NOT_RECORDED,
        deployed_at=None)
    as_stored = a_read.model_dump(mode="json")

    Scenario() \
        .given(as_stored) \
        .when(lambda: DeploymentChangesRead.model_validate(
            up_to_date(kind, before_it_was_a_type, as_stored, EVENT_SHAPES))) \
        .then(the_answer_was(a_read))


@pytest.mark.unit
def test_a_renamed_file_stored_before_it_said_where_it_was_is_read_as_not_saying() -> None:
    kind = "deployment-changes-read"
    before_it_was_said = FIRST_SHAPE + 3
    a_read = DeploymentChangesRead(
        incident_id=new_id(), revision="7c3ca00", said=["some line"],
        sides=[Side(files=[FileRead(path="src/some.py", status=FileStatus.RENAMED,
                                    no_diff=NoDiff.NONE_CARRIED)])],
        lists_every_file=False,
        comparison=DeploymentComparison.COMPARED,
        service=NOT_RECORDED,
        deployed_at=None)
    as_stored = a_read.model_dump(
        mode="json", exclude={"sides": {"__all__": {"files": {"__all__": {"moved_from"}}}}})

    Scenario() \
        .given(as_stored) \
        .when(lambda: DeploymentChangesRead.model_validate(
            up_to_date(kind, before_it_was_said, as_stored, EVENT_SHAPES))) \
        .then(the_answer_was(a_read))


@pytest.mark.unit
def test_nothing_is_written_down_for_an_event_that_is_gone() -> None:
    Scenario() \
        .when(lambda: sorted(HELD_AT)) \
        .then(the_answer_was(sorted(EVERY_EVENT)))
