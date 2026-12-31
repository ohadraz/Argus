"""The steps an event stored by an older release is brought up through.

What a step writes is asked of the event it brings a row up to, where the row is
read back (`test_stream`). Here is what every step does with a row it cannot
write to, and what the step a change takes wherever it is held does with one.
"""

from __future__ import annotations

from typing import get_args

import pytest
from argus_testkit import (
    Scenario,
    WrittenDown,
    the_answer_was,
    the_number_says_what_it_holds,
    what_it_holds,
)
from core import new_id, parse_iso
from core.stored import FIRST_SHAPE, Shapes, Stored, up_to_date
from evidence_contract import (
    ChangeEvent,
    ChangeKind,
    FileRead,
    FileStatus,
    NoDiff,
    RevisionPages,
    RevisionSource,
    Side,
)
from incident_events import DeploymentChangesRead
from incident_events.event import Event
from incident_events.shapes import HELD_AT, STEPS_TAKEN, with_its_pages_apart
from incident_events.stream import EVENT_SHAPES, IncidentEvent

# A row holding no fields by name - nothing a step can write a field to.
SOME_ROW_THAT_IS_NO_MAPPING: Stored = ["said", "something"]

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
                                   said=["some line"])
    as_stored = a_read.model_dump(mode="json", exclude={"deployed_at"})

    Scenario() \
        .given(as_stored) \
        .when(lambda: DeploymentChangesRead.model_validate(
            up_to_date(kind, before_it_was_said, as_stored, EVENT_SHAPES))) \
        .then(the_answer_was(a_read))


@pytest.mark.unit
def test_what_became_of_a_file_stored_as_the_host_s_word_comes_back_as_argus_s_own() -> None:
    # The seven words are the ones the host sent, so every row says one of them.
    kind = "deployment-changes-read"
    before_it_was_a_type = FIRST_SHAPE + 2
    a_read = DeploymentChangesRead(
        incident_id=new_id(), revision="7c3ca00", said=["some line"],
        sides=[Side(files=[FileRead(path="src/some.py", status=FileStatus.RENAMED)])])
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
                                    no_diff=NoDiff.NONE_CARRIED)])])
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
