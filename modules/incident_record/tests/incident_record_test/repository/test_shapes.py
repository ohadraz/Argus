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

from incident_record_test.framework.builders import a_postmortem_document_with_every_field

# A row holding no fields by name - nothing a step can write a field to.
SOME_ROW_THAT_IS_NO_MAPPING: Stored = ["said", "something"]

# The shape a postmortem was written in before a field its row lacks was said to be one.
BEFORE_WHAT_WAS_NOT_RECORDED = FIRST_SHAPE + 12
# The shapes a change was written in before it said what the platform calls its service, and
# before what it lacks was said to be so.
BEFORE_A_CHANGE_SAID_ITS_OTHER_NAME = FIRST_SHAPE + 1
BEFORE_A_CHANGE_SAID_WHAT_IT_LACKS = FIRST_SHAPE + 2
# A field nobody recorded, as a row holds it.
SAID_NOT_RECORDED: Stored = {"not_recorded": True}
# The lists of evidence a postmortem keeps, each a column of its own.
LISTS_OF_EVIDENCE = ("log_messages_read", "deployment_changes_read", "code_read",
                     "as_it_ran_read", "uses_outside_read", "cause_measured")
# An impact that says there was none of what it came to carry.
NOTHING_OF_THE_IMPACT: dict[str, Stored] = {"error_rates": None, "latency_harm": [],
                                            "logs_in_the_gap": None, "metrics_read": True}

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
    from_before: Stored = {"resolution": [_a_step_refused("no-mitigation-proposed")]}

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
    from_before: Stored = {"resolution": [_a_step_refused("flag-history-not-read")]}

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
        "as_it_ran_read": [{"label": "S1", "address": None,
                            "text": "deploy/at night.yaml at 53f02e9\nport: 80 at"}]
    }

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, before_the_step, from_before, RECORD_SHAPES)) \
        .then(the_answer_was({
            "shared_with": 2, "assumptions": ["Some other assumption", the_line],
            "as_it_ran_read": [{"label": "S1", "address": None,
                                "text": "deploy/at night.yaml at 53f02e9\nport: 80 at",
                                "path": "deploy/at night.yaml"}]
        }))


@pytest.mark.unit
@pytest.mark.parametrize("from_before", [
    {"shared_with": 0, "assumptions": ["Some assumption"], "as_it_ran_read": []},
    {"assumptions": None, "as_it_ran_read": [{"label": "S1", "address": None,
                                              "text": "named with no revision"}]}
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
def test_a_postmortem_that_lacks_what_a_section_came_to_carry_says_it_was_not_recorded() -> None:
    # A dump writes every field it has, so an absent key is a field the release that wrote
    # the row did not carry. A piece of evidence says so wherever one stands.
    a_cited: Stored = {"label": "E1", "text": "said"}
    from_before: Stored = {
        "causal_chain": [{"text": "a step", "cites": [a_cited]},
                         {"text": "another", "cites": [],
                          "ruled_out": [{"text": "a claim", "cites": [a_cited]}]}],
        "timeline": [{"text": "a line"}],
        "hypotheses": [{"label": "C1"}],
        "resolution": [{"label": "M1"}],
        "detection": {"rule": "a rule", "said": a_cited, "memory_unread": False},
        "impact": {"extent": "measured"},
        "review": [{"criterion": "a check"}],
        **{evidence: [a_cited] for evidence in LISTS_OF_EVIDENCE}
    }

    cited_since: Stored = {"label": "E1", "text": "said", "address": SAID_NOT_RECORDED}
    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, BEFORE_WHAT_WAS_NOT_RECORDED, from_before,
                                 RECORD_SHAPES)) \
        .then(the_answer_was({
            "causal_chain": [{"text": "a step", "cites": [cited_since],
                              "ruled_out": SAID_NOT_RECORDED},
                             {"text": "another", "cites": [],
                              "ruled_out": [{"text": "a claim", "cites": [cited_since],
                                             "said_by_the_record": SAID_NOT_RECORDED}]}],
            "timeline": [{"text": "a line", "kind": SAID_NOT_RECORDED,
                          "channel": SAID_NOT_RECORDED, "rules_out": SAID_NOT_RECORDED,
                          "may_rule_out": SAID_NOT_RECORDED, "put_back": SAID_NOT_RECORDED}],
            "hypotheses": [{"label": "C1", "became": SAID_NOT_RECORDED,
                            "members": SAID_NOT_RECORDED, "decided_by": SAID_NOT_RECORDED}],
            "resolution": [{"label": "M1", "came_to": SAID_NOT_RECORDED,
                            "standing": SAID_NOT_RECORDED, "sync_left_off": SAID_NOT_RECORDED,
                            "left_behind_known": SAID_NOT_RECORDED,
                            "candidate": SAID_NOT_RECORDED}],
            "detection": {"rule": "a rule", "said": cited_since, "memory_unread": False,
                          "rule_waits": SAID_NOT_RECORDED,
                          "rule_wait_unread": SAID_NOT_RECORDED,
                          "first_told": SAID_NOT_RECORDED},
            "impact": {"extent": "measured", "error_rates": SAID_NOT_RECORDED,
                       "rule_series_harm": SAID_NOT_RECORDED,
                       "latency_harm": SAID_NOT_RECORDED,
                       "logs_in_the_gap": SAID_NOT_RECORDED, "metrics_read": SAID_NOT_RECORDED},
            "review": [{"criterion": "a check", "because": SAID_NOT_RECORDED}],
            **{evidence: [cited_since] for evidence in LISTS_OF_EVIDENCE}
        }))


@pytest.mark.unit
def test_a_postmortem_whose_harm_says_no_unit_says_it_was_not_recorded() -> None:
    # The harm is carried and its unit is not: the one field that came inside another.
    from_before: Stored = {"impact": {**NOTHING_OF_THE_IMPACT, "rule_series_harm": {"line": 0.8}}}

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, BEFORE_WHAT_WAS_NOT_RECORDED, from_before,
                                 RECORD_SHAPES)) \
        .then(the_answer_was({"impact": {**NOTHING_OF_THE_IMPACT,
                                         "rule_series_harm": {"line": 0.8,
                                                              "unit": SAID_NOT_RECORDED}}}))


@pytest.mark.unit
def test_a_postmortem_that_says_what_its_sections_came_to_carry_is_passed_on_as_it_stands(
) -> None:
    # Nothing included: a key that holds it is an answer, "there is none", and not one
    # nobody gave.
    from_before = a_postmortem_document_with_every_field().model_dump(mode="json")

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, BEFORE_WHAT_WAS_NOT_RECORDED, from_before,
                                 RECORD_SHAPES)) \
        .then(the_answer_was(from_before))


@pytest.mark.unit
@pytest.mark.parametrize("from_before", [
    {}, {"causal_chain": None, "impact": None, "detection": None, "review": None},
    {"causal_chain": "no list", "timeline": ["no mapping"], "detection": "no mapping",
     "impact": ["no mapping"], "code_read": [None]}
], ids=["nothing-said-of-them", "none", "nothing-a-section-is-read-in"])
def test_a_postmortem_with_no_section_to_say_it_of_is_passed_on_as_it_stands(
        from_before: Stored) -> None:
    # What a step cannot read it leaves for the model to refuse, in the model's words.
    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, BEFORE_WHAT_WAS_NOT_RECORDED, from_before,
                                 RECORD_SHAPES)) \
        .then(the_answer_was(from_before))


@pytest.mark.unit
def test_a_postmortem_from_before_a_minute_could_lack_its_memory_had_the_memory_of_every_minute(
) -> None:
    # What was so and nobody had to say: a fact, and not one that was not recorded.
    before_the_step = FIRST_SHAPE + 4
    recorded: dict[str, Stored] = {"said": None, "rule_waits": None, "rule_wait_unread": False,
                                   "first_told": None}
    from_before: Stored = {"detection": recorded}

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(POSTMORTEM, before_the_step, from_before, RECORD_SHAPES)) \
        .then(the_answer_was({"detection": {**recorded, "memory_unread": False}}))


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
@pytest.mark.parametrize("shape", [FIRST_SHAPE, BEFORE_A_CHANGE_SAID_ITS_OTHER_NAME])
@pytest.mark.parametrize("kind", ["deployment-revision", "replica-count", "autoscaler-floor",
                                  "accelerator-pin"])
def test_a_change_from_before_it_said_what_the_platform_calls_its_service_says_nobody_recorded_it(
    kind: str, shape: int
) -> None:
    # Not that the two names are one, which is what no name says: nobody established it.
    from_before: dict[str, Stored] = {"kind": kind, "application": "some-service",
                                      "replicas_asked_for": 6}

    Scenario() \
        .given(from_before) \
        .when(lambda: up_to_date(UNDO_DESCRIPTOR, shape, from_before, RECORD_SHAPES)) \
        .then(the_answer_was({**from_before, "deployed_as": SAID_NOT_RECORDED}))


@pytest.mark.unit
@pytest.mark.parametrize("without_the_count", [
    pytest.param({}, id="from-before-it-was-kept"),
    # Read by a release that took it for none, and written again.
    pytest.param({"replicas_asked_for": None}, id="written-again-without-it")
])
def test_a_scale_out_from_before_it_said_the_count_it_asked_for_says_nobody_recorded_it(
    without_the_count: dict[str, Stored]
) -> None:
    from_before: dict[str, Stored] = {"kind": "replica-count", "application": "some-service",
                                      "deployed_as": None, "was_replicas": 3}

    Scenario() \
        .given(a_scale_out := {**from_before, **without_the_count}) \
        .when(lambda: up_to_date(UNDO_DESCRIPTOR, BEFORE_A_CHANGE_SAID_WHAT_IT_LACKS, a_scale_out,
                                 RECORD_SHAPES)) \
        .then(the_answer_was({**from_before, "replicas_asked_for": SAID_NOT_RECORDED}))


@pytest.mark.unit
@pytest.mark.parametrize("as_it_stands", [
    pytest.param({"kind": "replica-count", "application": "some-service", "deployed_as": None,
                  "replicas_asked_for": 6}, id="one-name-for-both"),
    pytest.param({"kind": "autoscaler-floor", "application": "some-service",
                  "deployed_as": "prod-some-service"}, id="another-name"),
    pytest.param({"kind": "feature-flag", "flag": "kuki-flag"}, id="a-flag-has-neither"),
    pytest.param(SOME_ROW_THAT_IS_NO_MAPPING, id="no-mapping")
])
def test_a_change_that_lacks_nothing_it_could_have_said_is_passed_on_as_it_stands(
    as_it_stands: Stored
) -> None:
    Scenario() \
        .given(as_it_stands) \
        .when(lambda: up_to_date(UNDO_DESCRIPTOR, BEFORE_A_CHANGE_SAID_WHAT_IT_LACKS, as_it_stands,
                                 RECORD_SHAPES)) \
        .then(the_answer_was(as_it_stands))


@pytest.mark.unit
def test_a_postmortem_that_is_no_mapping_is_passed_through_its_steps_as_it_stands() -> None:
    # Not refused by the step: a step that raised over it would say so in its
    # own words, where the repository refuses it in its.
    Scenario() \
        .when(lambda: up_to_date(POSTMORTEM, FIRST_SHAPE, SOME_ROW_THAT_IS_NO_MAPPING,
                                 RECORD_SHAPES)) \
        .then(the_answer_was(SOME_ROW_THAT_IS_NO_MAPPING))


def _a_step_refused(why: str) -> Stored:
    """A step of the resolution refused for `why`, saying the rest as such a step does."""
    return {"refused": why, "came_to": "not taken", "standing": None, "sync_left_off": False,
            "left_behind_known": True, "candidate": None}


def _it_is_past_the_first_shape() -> Assertion[int]:
    def assertion(shape: int) -> bool:
        if shape <= FIRST_SHAPE:
            raise AssertionError(f"Expected the row written past its first shape "
                                 f"[{FIRST_SHAPE}], and it is written in shape [{shape}].")

        return True

    return assertion
