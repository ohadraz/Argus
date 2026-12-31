"""The shapes the record's rows are written in, and the steps an older one is
brought up through.

That a row of each kind is written and read with them is asked where the rows
are, beside each repository. What the postmortem's step writes is asked of the
document read back (`test_postmortems`).
"""

from __future__ import annotations

from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    WrittenDown,
    the_answer_was,
    the_number_says_what_it_holds,
    what_it_holds,
)
from core.models import Alert
from core.replay import ReplayEntry
from core.stored import FIRST_SHAPE, Stored, up_to_date
from fix_contract import ClaimedFix
from incident_record.repository.shapes import (
    ALERT,
    EVIDENCE,
    EXECUTIVE_SYNOPSIS,
    FIX_CLAIM,
    HELD_AT,
    POSTMORTEM,
    RECORD_SHAPES,
    RECORDED_CALL,
    UNDO_DESCRIPTOR,
)
from investigation_contract import Evidence
from mitigation_contract import UndoDescriptor
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument

# A row holding no fields by name - nothing a step can write a field to.
SOME_ROW_THAT_IS_NO_MAPPING: Stored = ["said", "something"]

# What each kind is dumped from.
EVERY_KIND: dict[str, Any] = {
    ALERT: Alert,
    EVIDENCE: list[Evidence],
    UNDO_DESCRIPTOR: UndoDescriptor,
    POSTMORTEM: PostmortemDocument,
    EXECUTIVE_SYNOPSIS: ExecutiveSynopsisDocument,
    FIX_CLAIM: ClaimedFix,
    RECORDED_CALL: ReplayEntry
}


@pytest.mark.unit
@pytest.mark.parametrize("kind", list(RECORD_SHAPES.upcasters))
def test_a_row_that_holds_something_new_has_taken_a_step(kind: str) -> None:
    # An older release reads a row that says it is newer only once it knows how. One
    # that does not say so is misread, or refused as a row nobody can read.
    Scenario() \
        .given(dumped_from := EVERY_KIND[kind]) \
        .when(lambda: what_it_holds(dumped_from)) \
        .then(the_number_says_what_it_holds(kind, RECORD_SHAPES.current(kind),
                                            WrittenDown(*HELD_AT[kind])))


@pytest.mark.unit
def test_a_postmortem_is_written_past_its_first_shape() -> None:
    # Its gap in the logs came to say what the reads were narrowed to. Read by a
    # release that does not know that, it is waited for rather than read as
    # though the reads were whole. Past its first, not one on from it: a field
    # added later takes a step of its own.
    Scenario() \
        .when(lambda: RECORD_SHAPES.current(POSTMORTEM)) \
        .then(_it_is_past_the_first_shape())


@pytest.mark.unit
def test_a_postmortem_from_before_a_record_could_be_said_unread_is_passed_on_as_it_stands(
) -> None:
    # A step it refused then was refused for a reason that is still one, so nothing is
    # rewritten. The step is there for the release before, which cannot read the new ones.
    before_the_step = FIRST_SHAPE + 1
    from_before: Stored = {"resolution": [{"refused": "no-mitigation-proposed"}]}

    Scenario() \
        .given(from_before) \
        .when(lambda: (RECORD_SHAPES.current(POSTMORTEM) > before_the_step,
                       up_to_date(POSTMORTEM, before_the_step, from_before, RECORD_SHAPES))) \
        .then(the_answer_was((True, from_before)))


@pytest.mark.unit
def test_a_postmortem_from_before_the_metrics_could_be_said_unread_is_passed_on_as_it_stands(
) -> None:
    # As the case before this one, of the reason that came after.
    before_the_step = FIRST_SHAPE + 2
    from_before: Stored = {"resolution": [{"refused": "flag-history-not-read"}]}

    Scenario() \
        .given(from_before) \
        .when(lambda: (RECORD_SHAPES.current(POSTMORTEM) > before_the_step,
                       up_to_date(POSTMORTEM, before_the_step, from_before, RECORD_SHAPES))) \
        .then(the_answer_was((True, from_before)))


@pytest.mark.unit
def test_a_postmortem_from_before_its_facts_were_fields_has_them_read_out_of_its_sentences(
) -> None:
    before_the_step = FIRST_SHAPE + 3
    the_line = ("Shared page: the on-call incident this one was paged under was also about 2 "
                "other incidents, so the engineer minutes are its whole response rather than "
                "this incident's share")
    from_before: Stored = {
        "shared_with": 0, "assumptions": ["Some other assumption", the_line],
        "as_it_ran_read": [{"label": "S1", "text": "deploy/at night.yaml at 53f02e9\nport: 80 at"}]
    }

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, before_the_step, from_before, RECORD_SHAPES)) \
        .then(the_answer_was({
            "shared_with": 2, "assumptions": ["Some other assumption", the_line],
            "as_it_ran_read": [{"label": "S1",
                                "text": "deploy/at night.yaml at 53f02e9\nport: 80 at",
                                "path": "deploy/at night.yaml"}]
        }))


@pytest.mark.unit
@pytest.mark.parametrize("from_before", [
    {"shared_with": 0, "assumptions": ["Some assumption"], "as_it_ran_read": []},
    {"assumptions": None, "as_it_ran_read": [{"label": "S1", "text": "named with no revision"}]}
], ids=["shared-with-nobody-and-no-file", "nothing-its-sentences-say"])
def test_a_postmortem_whose_sentences_say_neither_fact_is_passed_on_as_it_stands(
        from_before: Stored) -> None:
    before_the_step = FIRST_SHAPE + 3

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, before_the_step, from_before, RECORD_SHAPES)) \
        .then(the_answer_was(from_before))


@pytest.mark.unit
def test_a_postmortem_whose_deploys_said_their_pages_beside_the_repository_has_them_apart(
) -> None:
    before_the_step = FIRST_SHAPE + 9
    some_pages: Stored = {"repository_address": "https://code.invalid/kuki/shop",
                          "revision_address": "https://code.invalid/kuki/shop/commit",
                          "files_address": None,
                          "directory_address": "https://code.invalid/kuki/shop/deploy"}
    a_flag_s_change: Stored = {"label": "P1", "change": {"revision_source": None}}
    from_before: Stored = {"changes_read": [a_flag_s_change, {
        "label": "P2",
        "change": {"reference": "7c3ca00",
                   "revision_source": {
                       "repository": "kuki/shop",
                       "repository_address": "https://code.invalid/kuki/shop",
                       "revision_address": "https://code.invalid/kuki/shop/commit",
                       "files_address": None,
                       "directory": "deploy",
                       "directory_address": "https://code.invalid/kuki/shop/deploy"}}
    }]}

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, before_the_step, from_before, RECORD_SHAPES)) \
        .then(the_answer_was({"changes_read": [a_flag_s_change, {
            "label": "P2",
            "change": {"reference": "7c3ca00",
                       "revision_source": {"repository": "kuki/shop", "directory": "deploy",
                                           "pages": some_pages}}
        }]}))


@pytest.mark.unit
@pytest.mark.parametrize("from_before", [
    {"changes_read": []}, {"changes_read": None}, {},
    {"changes_read": ["no mapping", {"label": "P1"}, {"change": None}]}
], ids=["no-changes", "none", "nothing-said-of-them", "nothing-a-change-is-read-in"])
def test_a_postmortem_naming_no_deploy_s_pages_is_passed_on_as_it_stands(
        from_before: Stored) -> None:
    before_the_step = FIRST_SHAPE + 9

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, before_the_step, from_before, RECORD_SHAPES)) \
        .then(the_answer_was(from_before))


@pytest.mark.unit
def test_what_puts_a_change_back_is_written_past_its_first_shape() -> None:
    # A flag's came to say whose the flag is. A release that does not know that would
    # pass over it, and put the flag back in the project every flag was in.
    Scenario() \
        .when(lambda: RECORD_SHAPES.current(UNDO_DESCRIPTOR)) \
        .then(_it_is_past_the_first_shape())


@pytest.mark.unit
def test_a_flag_s_change_from_before_it_said_whose_the_flag_is_is_passed_on_as_it_stands(
) -> None:
    # Nothing is made up for it: whose it was is not known, and is read as not known.
    from_before: Stored = {"kind": "feature-flag", "flag": "kuki-flag", "was_enabled": True}

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(UNDO_DESCRIPTOR, FIRST_SHAPE, from_before, RECORD_SHAPES)) \
        .then(the_answer_was(from_before))


@pytest.mark.unit
def test_a_change_from_before_it_said_what_the_platform_calls_its_service_is_passed_on_as_it_stands(
) -> None:
    # Nothing is made up for it: what the platform called the service is not known, and the
    # change is spoken of by the service's own name. The step is there for the release
    # before, which would send a person to turn on the sync of a name the platform has not.
    before_the_step = FIRST_SHAPE + 1
    from_before: Stored = {"kind": "replica-count", "application": "some-service",
                           "was_replicas": 3, "replicas_asked_for": 6,
                           "was_reconciling_itself": True}

    Scenario() \
        .given(from_before) \
        .when(lambda: (RECORD_SHAPES.current(UNDO_DESCRIPTOR) > before_the_step,
                       up_to_date(UNDO_DESCRIPTOR, before_the_step, from_before, RECORD_SHAPES))) \
        .then(the_answer_was((True, from_before)))


@pytest.mark.unit
def test_a_postmortem_that_is_no_mapping_is_passed_through_its_steps_as_it_stands() -> None:
    # Not refused by the step: a step that raised over it would say so in its
    # own words, where the repository refuses it in its.
    Scenario() \
        .when(lambda: up_to_date(POSTMORTEM, FIRST_SHAPE, SOME_ROW_THAT_IS_NO_MAPPING,
                                 RECORD_SHAPES)) \
        .then(the_answer_was(SOME_ROW_THAT_IS_NO_MAPPING))


def _it_is_past_the_first_shape() -> Assertion[int]:
    def assertion(shape: int) -> bool:
        if shape <= FIRST_SHAPE:
            raise AssertionError(f"Expected the row written past its first shape "
                                 f"[{FIRST_SHAPE}], and it is written in shape [{shape}].")

        return True

    return assertion
