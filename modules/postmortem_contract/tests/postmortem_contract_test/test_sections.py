"""The sections a postmortem has beyond its figures, and what each refuses to
hold.

The shape is the agent's to fill, so the cases here are the states no section
may be written in - a pair of fields that say two things nobody could have
measured together - and the few things a section says of itself, which every
place showing it has to say alike.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core.stored import NOT_RECORDED, NotRecorded
from evidence_contract import Unit
from mitigation_contract import Verdict
from postmortem_contract import (
    CandidateConsidered,
    ChainStep,
    CitedEvidence,
    Detection,
    DetectionLesson,
    DetectionMeasuredFrom,
    HypothesisConsidered,
    Impact,
    ImpactExtent,
    NoVerdict,
    ResolutionStep,
    ReviewCriterion,
    RuledOut,
    RuleSeriesHarm,
    TimelineEntry,
    WhatBecame,
    WhatBecameBroken,
    within_what_was_accounted_for,
)
from pydantic import BaseModel, ValidationError

DONT_CARE_MOMENT = datetime(2026, 10, 19, 0, 12, tzinfo=UTC)
SOME_WHY = "the gate held its test back"
SOME_WAIT = timedelta(minutes=5)
# The two candidates a merged row stands for, by the labels they are cited by.
THE_FIRST_CANDIDATE = CandidateConsidered(label="C1", summary="dont care", confidence=None,
                                          failure_mode=None)
THE_SECOND_CANDIDATE = CandidateConsidered(label="C2", summary="dont care", confidence=None,
                                           failure_mode=None)

# Each section that came to carry more than its first release did, written by one that
# carried none of it, and what it came to carry.
SECTIONS_THAT_CAME_TO_CARRY_MORE: list[tuple[BaseModel, list[str]]] = [
    (CitedEvidence(label="E1", text="dont care", address=NOT_RECORDED), ["address"]),
    (RuledOut(text="dont care", cites=[], said_by_the_record=NOT_RECORDED),
     ["said_by_the_record"]),
    (ChainStep(text="dont care", cites=[], ruled_out=NOT_RECORDED), ["ruled_out"]),
    (TimelineEntry(at=DONT_CARE_MOMENT, who=None, text="dont care", kind=NOT_RECORDED,
                   channel=NOT_RECORDED, rules_out=NOT_RECORDED, may_rule_out=NOT_RECORDED,
                   put_back=NOT_RECORDED),
     ["kind", "channel", "rules_out", "may_rule_out", "put_back"]),
    (HypothesisConsidered(summary="dont care", confidence=None, result="dont care", label="C1",
                          became=NOT_RECORDED, members=NOT_RECORDED, decided_by=NOT_RECORDED),
     ["became", "members", "decided_by"]),
    (ResolutionStep(at=DONT_CARE_MOMENT, action="dont care", by="dont care",
                    has_a_way_back=False, outcome="dont care", label=None,
                    came_to=NOT_RECORDED, standing=NOT_RECORDED, sync_left_off=NOT_RECORDED,
                    left_behind_known=NOT_RECORDED, candidate=NOT_RECORDED),
     ["came_to", "standing", "sync_left_off", "left_behind_known", "candidate"]),
    (Detection(alerted_at=DONT_CARE_MOMENT, rule=None, onset_at=None, gap=None,
               rule_waits=NOT_RECORDED, rule_wait_unread=NOT_RECORDED,
               first_told=NOT_RECORDED, memory_unread=False),
     ["rule_waits", "rule_wait_unread", "first_told", "memory_unread"]),
    (RuleSeriesHarm(before=0.0, while_broken=1.0, at_its_worst=1.0, worse_when="above",
                    unit=NOT_RECORDED), ["unit"]),
    (Impact(duration=timedelta(0), extent=ImpactExtent.MEASURED, peak_error_rate=None,
            error_rates=NOT_RECORDED, rule_series_harm=NOT_RECORDED,
            latency_harm=NOT_RECORDED, logs_in_the_gap=NOT_RECORDED,
            metrics_read=NOT_RECORDED),
     ["error_rates", "rule_series_harm", "latency_harm", "logs_in_the_gap", "metrics_read"]),
    (ReviewCriterion(criterion="dont care", met=None, because=NOT_RECORDED), ["because"])
]


@pytest.mark.unit
@pytest.mark.parametrize(("section", "field"), [
    pytest.param(section, field, id=f"{type(section).__name__}-{field}")
    for section, fields in SECTIONS_THAT_CAME_TO_CARRY_MORE for field in fields
])
def test_a_field_a_section_came_to_carry_later_is_refused_where_it_is_left_out(
        section: BaseModel, field: str) -> None:
    # Read as empty, "nobody recorded it" and "there was none" are one answer. A row from
    # before the field is brought up to say the first (`incident_record`), and whoever
    # writes one now says which it is.
    held = section.model_dump(mode="json")

    Scenario() \
        .given(without_it := {name: value for name, value in held.items() if name != field}) \
        .when(attempting(lambda: type(section).model_validate(without_it))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(field),
            the_error_mentioned("Field required")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("section", [
    pytest.param(section, id=type(section).__name__)
    for section, _ in SECTIONS_THAT_CAME_TO_CARRY_MORE
])
def test_a_section_says_of_its_row_that_a_field_was_not_recorded(section: BaseModel) -> None:
    Scenario() \
        .given(a_row := section.model_dump_json()) \
        .when(lambda: type(section).model_validate_json(a_row)) \
        .then(the_answer_was(section))


@pytest.mark.unit
def test_detection_holding_a_rule_s_wait_and_saying_it_could_not_be_read_is_refused() -> None:
    # A wait that was read is not one that could not be: the page would say
    # both, and a reader could believe neither.
    Scenario() \
        .when(
            attempting(lambda: _a_detection(waits=SOME_WAIT, unread=True))
        ) \
        .then(
            an_error_was_raised(ValidationError)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("waits", "unread"), [(SOME_WAIT, NOT_RECORDED), (NOT_RECORDED, True)],
                         ids=["whether-it-was-unread", "the-wait"])
def test_a_rule_s_wait_is_not_held_against_what_was_not_recorded_of_it(
        *, waits: timedelta | NotRecorded, unread: bool | NotRecorded) -> None:
    # Nobody said the other half, so there is nothing for it to disagree with.
    Scenario() \
        .given(detection := _a_detection(waits=waits, unread=unread)) \
        .when(lambda: (detection.rule_waits, detection.rule_wait_unread)) \
        .then(the_answer_was((waits, unread)))


@pytest.mark.unit
def test_a_merged_candidate_not_the_one_tested_has_the_result_as_the_tested_one_s() -> None:
    # The page and the brief both say it, and in one spelling: two wordings of
    # one fact read as two facts.
    Scenario() \
        .given(
            hypothesis := _a_merged_hypothesis(result="confirmed", decided_by="C1")
        ) \
        .when(
            lambda: hypothesis.result_of(THE_SECOND_CANDIDATE)
        ) \
        .then(
            the_answer_was("confirmed, as tested for C1")
        )


@pytest.mark.parametrize(("decided_by", "result"), [("C1", "confirmed"),
                                                    (None, "never tried")])
@pytest.mark.unit
def test_a_merged_candidate_tested_itself_or_where_none_was_has_the_result_bare(
        decided_by: str | None, result: str) -> None:
    # Its own test is no other's to credit, and with no test there is none.
    Scenario() \
        .given(
            hypothesis := _a_merged_hypothesis(result=result, decided_by=decided_by)
        ) \
        .when(
            lambda: hypothesis.result_of(THE_FIRST_CANDIDATE)
        ) \
        .then(
            the_answer_was(result)
        )


# Each the words the brief carried before what became of a cause was a value,
# spelled out here rather than read off the members: the model's input is pinned
# by these bytes, and a test reading them from the code under test would pass
# whatever the code came to say.
@pytest.mark.parametrize(("became", "words"), [
    (WhatBecame(verdict=Verdict.CONFIRMED), "confirmed"),
    (WhatBecame(verdict=Verdict.REFUTED), "refuted"),
    (WhatBecame(no_verdict=NoVerdict.NEVER_TRIED), "never tried"),
    (WhatBecame(no_verdict=NoVerdict.NEVER_TRIED, why=SOME_WHY), f"never tried: {SOME_WHY}"),
    (WhatBecame(no_verdict=NoVerdict.ACTION_NOT_TAKEN), "action not taken"),
    (WhatBecame(no_verdict=NoVerdict.ACTION_NOT_TAKEN, why=SOME_WHY),
     f"action not taken: {SOME_WHY}"),
    (WhatBecame(no_verdict=NoVerdict.TRIED_NOT_JUDGED), "tried, not judged"),
    (WhatBecame(no_verdict=NoVerdict.TRIED_NO_VERDICT_RECORDED), "tried, no verdict recorded"),
    (WhatBecame(no_verdict=NoVerdict.NOT_KNOWN_WHETHER_TRIED), "not known whether tried"),
    (WhatBecame(no_verdict=NoVerdict.NO_VERDICT_RECORDED), "no verdict recorded")
], ids=["confirmed", "refuted", "never-tried", "never-tried-and-why", "action-not-taken",
        "action-not-taken-and-why", "tried-not-judged", "tried-no-verdict-recorded",
        "not-known-whether-tried", "no-verdict-recorded"])
@pytest.mark.unit
def test_what_became_of_a_cause_is_said_in_the_words_the_brief_always_carried(
        became: WhatBecame, words: str) -> None:
    Scenario() \
        .when(
            lambda: became.said
        ) \
        .then(
            the_answer_was(words)
        )


@pytest.mark.unit
def test_what_became_of_a_cause_holding_neither_is_said_to_be_broken() -> None:
    # The validator refuses one, but building without it skips the validator -
    # and said, it would fail on the `None` it holds, saying nothing of why.
    Scenario() \
        .given(
            a_cause_that_became_nothing := WhatBecame.model_construct()
        ) \
        .when(
            attempting(lambda: a_cause_that_became_nothing.said)
        ) \
        .then(
            an_error_was_raised(WhatBecameBroken)
        )


@pytest.mark.parametrize(("became", "never_tried"), [
    (WhatBecame(no_verdict=NoVerdict.NEVER_TRIED), True),
    (WhatBecame(no_verdict=NoVerdict.ACTION_NOT_TAKEN, why=SOME_WHY), True),
    (WhatBecame(no_verdict=NoVerdict.TRIED_NOT_JUDGED), False),
    (WhatBecame(no_verdict=NoVerdict.TRIED_NO_VERDICT_RECORDED), False),
    (WhatBecame(no_verdict=NoVerdict.NOT_KNOWN_WHETHER_TRIED), False),
    (WhatBecame(no_verdict=NoVerdict.NO_VERDICT_RECORDED), False),
    (WhatBecame(verdict=Verdict.REFUTED), False)
], ids=["never-tried", "action-not-taken", "tried-not-judged", "tried-no-verdict-recorded",
        "not-known-whether-tried", "no-verdict-recorded", "refuted"])
@pytest.mark.unit
def test_a_cause_was_never_tried_only_where_nobody_reached_it_or_its_action_was_not_taken(
        became: WhatBecame, *, never_tried: bool) -> None:
    # A cause whose action may have changed the service, or did, was tried, or
    # may have been - and a review counting it as never tried would say none was.
    Scenario() \
        .when(
            lambda: became.was_never_tried
        ) \
        .then(
            the_answer_was(never_tried)
        )


@pytest.mark.parametrize("fields", [
    {},
    {"verdict": Verdict.CONFIRMED, "no_verdict": NoVerdict.NEVER_TRIED},
    {"verdict": Verdict.REFUTED, "why": SOME_WHY},
    {"no_verdict": NoVerdict.TRIED_NOT_JUDGED, "why": SOME_WHY}
], ids=["neither", "both", "a-verdict-with-why", "tried-with-why"])
@pytest.mark.unit
def test_what_became_of_a_cause_is_one_thing_and_says_why_only_where_it_was_never_tried(
        fields: dict[str, object]) -> None:
    # Two things at once, or nothing, is a row the page and the review read
    # differently; and a why is the gate's or a tier's words for a test held
    # back, which nothing tried or judged has.
    Scenario() \
        .when(
            attempting(lambda: WhatBecame.model_validate(fields))
        ) \
        .then(
            an_error_was_raised(ValidationError)
        )


@pytest.mark.unit
def test_a_row_saying_one_thing_of_a_cause_that_came_to_another_is_refused() -> None:
    # The words are what the page shows and the value is what the review
    # decides by: apart, the two say different things of one row.
    Scenario() \
        .when(
            attempting(lambda: HypothesisConsidered(
                summary="dont care", confidence=None, label="C1", members=[], decided_by=None,
                result="confirmed", became=WhatBecame(verdict=Verdict.REFUTED)))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("a cause that came to 'refuted'")
        ))


@pytest.mark.parametrize(("gap", "within"), [
    (timedelta(minutes=7, seconds=30), True),
    (timedelta(minutes=7, seconds=31), False)
], ids=["at-what-was-accounted-for", "a-second-past-it"])
@pytest.mark.unit
def test_an_alert_is_within_what_was_accounted_for_to_the_second(
        gap: timedelta, *, within: bool) -> None:
    Scenario() \
        .when(
            lambda: within_what_was_accounted_for(DetectionLesson(
                gap=gap, measured_from=DetectionMeasuredFrom.LINE_PASSED,
                rule_waits=timedelta(minutes=5), rule_looks_back=timedelta(0),
                rule_evaluated_every=timedelta(minutes=1),
                scraping_and_storing=timedelta(seconds=30)))
        ) \
        .then(
            the_answer_was(within)
        )


@pytest.mark.unit
@pytest.mark.parametrize("unit", [Unit.MILLISECONDS, None], ids=["named", "unnamed"])
def test_the_harm_to_the_paging_rule_s_series_carries_its_unit(unit: Unit | None) -> None:
    # The page says the levels in it, as the brief does; unnamed is unknown.
    Scenario() \
        .when(
            lambda: RuleSeriesHarm(before=120.0, while_broken=640.0, at_its_worst=910.0,
                                   worse_when="above", unit=unit).unit
        ) \
        .then(
            the_answer_was(unit)
        )


def _a_detection(*, waits: timedelta | NotRecorded, unread: bool | NotRecorded) -> Detection:
    return Detection(alerted_at=DONT_CARE_MOMENT, rule="dont care", onset_at=None, gap=None,
                     rule_waits=waits, rule_wait_unread=unread, first_told=None,
                     memory_unread=False)


def _a_merged_hypothesis(result: str, decided_by: str | None) -> HypothesisConsidered:
    """A row standing for both candidates, saying `result` - a word no case here asks to be
    the value's own, so the value is one nobody recorded."""
    return HypothesisConsidered(
        summary="dont care", confidence=None, result=result, label="C1", also=["C2"],
        became=NOT_RECORDED, members=[THE_FIRST_CANDIDATE, THE_SECOND_CANDIDATE],
        decided_by=decided_by)
