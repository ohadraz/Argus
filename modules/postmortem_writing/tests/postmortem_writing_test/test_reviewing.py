"""Google's five review criteria, as far as a document can check itself.

Three are about what the document holds and are checked here. Two - every
action item owned and dated, and the document reviewed and shared - are
things people do, and are left to them rather than marked failed: a box
that is always unticked teaches its reader to stop looking at the boxes.

A criterion not met says why under it, as one left for a person does: a cross
with nothing beside it says only that something somewhere fell short.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TypedDict, Unpack

import pytest
from agent_runtime import FlaggedClaim
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from core.stored import NOT_RECORDED
from fix_contract import OpenedPullRequest
from investigation_contract import ChannelReading
from mitigation_contract import Refusal, Verdict, why_it_was_refused
from postmortem_contract import (
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    ChainStep,
    CitedChange,
    CitedEvidence,
    ContributingFactor,
    Detection,
    HypothesisConsidered,
    Impact,
    ImpactExtent,
    Lessons,
    NoVerdict,
    PostmortemDocument,
    PostmortemLead,
    ResolutionStep,
    ReviewCriterion,
    TimelineEntry,
    TimelineMarker,
    Trigger,
    WhatBecame,
)
from postmortem_writing.answer import CAUSAL_CHAIN_FIELD, ROOT_CAUSE_FIELD, WENT_WRONG_FIELD
from postmortem_writing.conversation import AskingStopped, NotJudged
from postmortem_writing.reviewing import (
    ANALYSIS_COMPLETE,
    IMPACT_ASSESSED,
    ITEMS_OWNED_AND_DATED,
    KEY_DATA_COLLECTED,
    REVIEWED_AND_SHARED,
    review_of,
)

from postmortem_writing_test.framework.sections import (
    a_chain_step,
    a_checked_point,
    a_hypothesis_weighed,
    a_ruling,
    a_timed_entry,
    an_action_step,
    an_impact,
    some_evidence,
)

SOME_MOMENT = datetime(2026, 10, 11, 14, 3, tzinfo=UTC)
SOME_FAULT = "the step [the divisor was zero] cites no evidence"

# How the review says the grounding judge did not answer.
THE_JUDGE_DID_NOT_ANSWER = ("the second model that checks this document's claims against "
                            "the incident's record did not answer")
# And how it says the judge was never asked, the checks having refused the answer.
THE_JUDGE_WAS_NOT_ASKED = ("the second model that checks this document's claims against "
                           "the incident's record was not asked to read an answer with faults")

# How long a stretch lasted, wherever nothing reads it.
DONT_CARE_DURATION = timedelta(minutes=6)


@pytest.mark.unit
def test_a_document_with_everything_meets_all_three_and_leaves_two_to_people() -> None:
    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            the_answer_was([
                a_checked_point(criterion=KEY_DATA_COLLECTED, met=True),
                a_checked_point(criterion=IMPACT_ASSESSED, met=True),
                a_checked_point(criterion=ANALYSIS_COMPLETE, met=True),
                a_checked_point(criterion=ITEMS_OWNED_AND_DATED, met=None),
                a_checked_point(criterion=REVIEWED_AND_SHARED, met=None)
            ])
        )


@pytest.mark.unit
def test_key_data_is_not_collected_without_a_timeline() -> None:
    Scenario() \
        .given(
            a_document_with_no_timeline := _a_document(timeline=[])
        ) \
        .when(
            lambda: review_of(a_document_with_no_timeline, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(KEY_DATA_COLLECTED, met=False, because="there is no timeline")
        )


@pytest.mark.unit
def test_key_data_is_not_collected_while_a_step_cites_nothing() -> None:
    Scenario() \
        .given(
            a_document_with_an_uncited_step := _a_document(causal_chain=[
                a_chain_step(text="the divisor was zero", cites=[])
            ])
        ) \
        .when(
            lambda: review_of(a_document_with_an_uncited_step, faults=[SOME_FAULT],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(KEY_DATA_COLLECTED, met=False,
                          because="a step of the causal chain cites nothing")
        )


@pytest.mark.unit
def test_key_data_is_not_collected_while_something_ruled_out_cites_nothing() -> None:
    # Held to what a step is: what the chain ruled out rests on evidence too.
    Scenario() \
        .given(
            a_document_with_an_uncited_ruling := _a_document(causal_chain=[
                a_chain_step(text="the divisor was zero",
                             cites=[some_evidence(label="E1", text="dont care")],
                             ruled_out=[a_ruling(text="the earlier deploy", cites=[])])
            ])
        ) \
        .when(
            lambda: review_of(a_document_with_an_uncited_ruling, faults=[SOME_FAULT],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(KEY_DATA_COLLECTED, met=False,
                          because="something the causal chain ruled out cites nothing")
        )


@pytest.mark.unit
def test_key_data_of_a_window_that_came_back_empty_is_for_a_person() -> None:
    # Not a cross: a cross says Argus could have done more, and of a window that
    # came back empty it can collect no more. Collecting it is the next step,
    # and a person's.
    Scenario() \
        .given(
            a_document_nothing_came_back_for := _a_document(impact=_an_impact_of_nothing_read())
        ) \
        .when(
            lambda: review_of(a_document_nothing_came_back_for, faults=[], reaches_a_cause=False,
                              **_read_through())
        ) \
        .then(
            _says_because(KEY_DATA_COLLECTED, met=None,
                          because="no minute of metrics came back for the incident window; "
                                  "collecting them is for a person")
        )


@pytest.mark.unit
def test_key_data_of_a_window_that_came_back_empty_and_lacks_more_is_not_collected() -> None:
    # Whatever else it lacks is the document falling short, and is said with it.
    Scenario() \
        .given(
            a_document_lacking_more := _a_document(impact=_an_impact_of_nothing_read(),
                                                   timeline=[])
        ) \
        .when(
            lambda: review_of(a_document_lacking_more, faults=[], reaches_a_cause=False,
                              **_read_through())
        ) \
        .then(
            _says_because(KEY_DATA_COLLECTED, met=False,
                          because="there is no timeline; no minute of metrics came back for the "
                                  "incident window; collecting them is for a person")
        )


@pytest.mark.unit
def test_impact_is_not_assessed_without_a_loss_figure() -> None:
    # Explained among the assumptions, and still not assessed: the criterion
    # is whether the reader knows what it cost, not whether the gap is excused.
    Scenario() \
        .given(
            a_document_with_no_loss := _a_document(customer_loss_estimate=None)
        ) \
        .when(
            lambda: review_of(a_document_with_no_loss, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(IMPACT_ASSESSED, met=False, because="no loss was estimated")
        )


@pytest.mark.unit
def test_impact_measured_to_a_close_the_service_was_not_back_by_is_left_for_a_person() -> None:
    # The loss was measured, and Argus stopped with the service still not back:
    # when it is back is not something the document can learn, and a person
    # reports it. A cross would say the document fell short where it could not
    # have done more.
    Scenario() \
        .given(
            a_document_that_never_saw_recovery := _a_document(timeline=[
                _a_marker(TimelineMarker.IMPACT_BEGINS)
            ])
        ) \
        .when(
            lambda: review_of(a_document_that_never_saw_recovery, faults=[],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(IMPACT_ASSESSED, met=None,
                          because="the loss is measured to the close; when the service is "
                                  "back to normal is for a person to report")
        )


@pytest.mark.unit
def test_impact_measured_where_the_metrics_stopped_is_left_for_a_person() -> None:
    # The end is unknown because nothing measured it, and nothing will until
    # the metrics resume - which is a person's to see.
    Scenario() \
        .given(
            a_document_whose_metrics_stopped := _a_document(
                timeline=[_a_marker(TimelineMarker.IMPACT_BEGINS)],
                impact=an_impact(duration=DONT_CARE_DURATION, extent=ImpactExtent.METRICS_MISSING,
                                 peak_error_rate=None))
        ) \
        .when(
            lambda: review_of(a_document_whose_metrics_stopped, faults=[],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(IMPACT_ASSESSED, met=None,
                          because="the loss is measured to the close; how long the metrics "
                                  "stay missing is known once they resume")
        )


@pytest.mark.unit
def test_impact_measured_to_metrics_that_resumed_not_showing_it_back_is_left_for_a_person(
) -> None:
    # The read ended where they resumed, and the loss with it; what is still
    # unknown is when the service got back, which is a person's to report.
    Scenario() \
        .given(
            a_document_whose_metrics_resumed := _a_document(
                timeline=[_a_marker(TimelineMarker.IMPACT_BEGINS)],
                impact=an_impact(duration=DONT_CARE_DURATION, extent=ImpactExtent.METRICS_RESUMED,
                                 peak_error_rate=None))
        ) \
        .when(
            lambda: review_of(a_document_whose_metrics_resumed, faults=[],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(IMPACT_ASSESSED, met=None,
                          because="the loss is measured to where the metrics resumed; when the "
                                  "service is back to normal is for a person to report")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("extent", "unended"), [
    (ImpactExtent.METRICS_MISSING,
     "the metrics stopped, so the service was never measured back to normal"),
    (ImpactExtent.METRICS_RESUMED, "the service was never seen back to normal")
], ids=["never-resumed", "resumed"])
def test_impact_with_no_loss_where_the_metrics_stopped_says_whether_they_measured_the_end(
        extent: ImpactExtent, unended: str) -> None:
    # Metrics that never came back measured no end; metrics that came back
    # without the service back saw it still broken. Said as unmeasured, the
    # review frames one state two ways beside the line that leaves its end to a
    # person. Read off the extent alone: no marker says where they stopped.
    Scenario() \
        .given(
            a_document_with_no_loss := _a_document(
                customer_loss_estimate=None,
                timeline=[_a_marker(TimelineMarker.IMPACT_BEGINS)],
                impact=an_impact(duration=DONT_CARE_DURATION, extent=extent, peak_error_rate=None))
        ) \
        .when(
            lambda: review_of(a_document_with_no_loss, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(IMPACT_ASSESSED, met=False, because=f"no loss was estimated; {unended}")
        )


@pytest.mark.unit
def test_impact_of_a_disproven_alarm_is_assessed() -> None:
    # No loss and no end, and nothing short of either: there was no incident to
    # cost or to see end, and saying so is the assessment.
    Scenario() \
        .given(
            a_disproven_alarm := _a_document(customer_loss_estimate=None,
                                             estimate_currency=None,
                                             timeline=[_a_marker(TimelineMarker.DETECTED)],
                                             disproven_at=SOME_MOMENT)
        ) \
        .when(
            lambda: review_of(a_disproven_alarm, faults=[], reaches_a_cause=False,
                              **_read_through())
        ) \
        .then(
            _says_because(IMPACT_ASSESSED, met=True, because=None)
        )


@pytest.mark.unit
def test_impact_short_twice_over_says_both() -> None:
    Scenario() \
        .given(
            a_document_short_twice_over := _a_document(
                customer_loss_estimate=None,
                timeline=[_a_marker(TimelineMarker.IMPACT_BEGINS)])
        ) \
        .when(
            lambda: review_of(a_document_short_twice_over, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(IMPACT_ASSESSED, met=False,
                          because="no loss was estimated; the service was never seen back "
                                  "to normal")
        )


@pytest.mark.unit
def test_an_analysis_of_one_step_is_not_complete() -> None:
    # One step is the symptom restated. The analysis is the steps below it.
    Scenario() \
        .given(
            a_document_with_one_step := _a_document(causal_chain=[_a_step("account pages failed")])
        ) \
        .when(
            lambda: review_of(a_document_with_one_step, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="the causal chain stops at the symptom")
        )


@pytest.mark.unit
def test_an_analysis_the_answer_still_had_faults_in_is_not_complete() -> None:
    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[SOME_FAULT], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            all_of(
                _says_because(ANALYSIS_COMPLETE, met=False,
                              because="the answer still had faults the checks found"),
                _says(KEY_DATA_COLLECTED, met=True)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("stopped", "said"), [
    (AskingStopped.DID_NOT_ANSWER, "the model did not answer, so the asking stopped"),
    (AskingStopped.OUT_OF_REACH, "the model could not be reached, so the asking stopped"),
    (AskingStopped.REJECTED, "the model's API rejected the request, so the asking stopped")
], ids=["did-not-answer", "out-of-reach", "rejected"])
def test_an_analysis_whose_asking_stopped_says_why_and_no_fault_it_never_had(
        stopped: AskingStopped, said: str) -> None:
    # Said as faults the checks found, a model that never answered read as one
    # whose answer the checks had found wrong - and a first ask stopped short
    # has no answer to find anything in.
    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=True,
                              **_read_through(stopped=stopped))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False, because=said)
        )


@pytest.mark.unit
def test_an_analysis_with_faults_left_when_the_asking_stopped_says_both() -> None:
    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[SOME_FAULT], reaches_a_cause=True,
                              **_read_through(stopped=AskingStopped.REJECTED))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="the answer still had faults the checks found; the model's "
                                  "API rejected the request, so the asking stopped")
        )


@pytest.mark.unit
def test_an_analysis_the_judge_doubts_a_claim_of_is_left_for_a_person_naming_it() -> None:
    # The grounding judge's doubt on the answer kept: nothing measured how
    # often it is right, so it is for a person to settle, and a cross would
    # call it a fault the checks found. Named by the answer's own words, so the
    # reader knows which sentence to check - competing-flag-changes-lead-mid-
    # investigation's review said only that something somewhere was wrong.
    some_claim = "the fallback went from on to off for all account page traffic"

    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=True,
                              **_read_through(doubts=[_a_doubt(some_claim)]))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because=f'a claim the record may not hold: "{some_claim}"')
        )


@pytest.mark.unit
@pytest.mark.parametrize("fields", [
    (f"{WENT_WRONG_FIELD} 2",),
    (f"{CAUSAL_CHAIN_FIELD} 3", f"{WENT_WRONG_FIELD} 1")
], ids=["there-alone", "there-and-in-the-chain"])
def test_a_doubt_on_an_item_that_went_wrong_says_it_may_only_not_belong_there(
        fields: tuple[str, ...]) -> None:
    # The judge flags an item of this list for where it sits as well as for its
    # facts, and does not say which. cache-failed-over-undated's item was true
    # and did not belong there, and the review sent its reader to check a claim
    # the record held.
    some_item = "the service's metrics and log lines came back empty"

    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=True,
                              **_read_through(doubts=[_a_doubt(some_item, fields=fields)]))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because="an item under What went wrong that the record may not hold, "
                                  f'or that may not belong there: "{some_item}"')
        )


@pytest.mark.unit
def test_an_analysis_the_judge_doubts_two_claims_of_names_each_in_order() -> None:
    some_claim = "the fallback went off for everyone"
    another_claim = "nobody else changed a flag"

    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=True,
                              **_read_through(doubts=[_a_doubt(some_claim),
                                                      _a_doubt(another_claim)]))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because=f'a claim the record may not hold: "{some_claim}"; '
                                  f'a claim the record may not hold: "{another_claim}"')
        )


@pytest.mark.unit
def test_an_analysis_with_faults_the_judge_also_doubts_a_claim_of_is_not_complete_saying_both(
) -> None:
    # The doubt changes no cross: the faults fail the analysis as they would
    # alone, and the doubt is said after them.
    some_claim = "the fallback went off for everyone"

    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[SOME_FAULT], reaches_a_cause=True,
                              **_read_through(doubts=[_a_doubt(some_claim)]))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="the answer still had faults the checks found; "
                                  f'a claim the record may not hold: "{some_claim}"')
        )


@pytest.mark.unit
def test_an_analysis_resting_on_a_reading_the_judge_also_doubts_is_left_for_a_person_saying_both(
) -> None:
    # Open for the reading as it would be alone, and the doubt said after what
    # would confirm the reading.
    some_claim = "the divisor was zero every time"

    Scenario() \
        .given(
            a_document_resting_on_a_reading := _a_document(causal_chain=[
                _a_step("account pages failed"),
                a_chain_step(text="the divisor was zero",
                             cites=[some_evidence(label="F1", text="dont care")])
            ])
        ) \
        .when(
            lambda: review_of(a_document_resting_on_a_reading, faults=[], reaches_a_cause=True,
                              **_read_through(rests_on_an_unrun_reading=True,
                                              doubts=[_a_doubt(some_claim)]))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because="the cause rests on F1, a reading of the source nothing ran; "
                                  f'a claim the record may not hold: "{some_claim}"')
        )


@pytest.mark.unit
def test_an_analysis_its_judge_never_read_is_left_for_a_person_saying_so() -> None:
    # Ticked, it would read as an analysis that was read against the record and
    # held. The timeline and the figures are code's, and no judge reads them.
    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=True,
                              **_read_through(doubts=NotJudged.DID_NOT_ANSWER))
        ) \
        .then(
            all_of(
                _says_because(ANALYSIS_COMPLETE, met=None, because=THE_JUDGE_DID_NOT_ANSWER),
                _says_because(KEY_DATA_COLLECTED, met=True, because=None),
                _says_because(IMPACT_ASSESSED, met=True, because=None)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("not_judged", "said"), [
    pytest.param(NotJudged.DID_NOT_ANSWER, THE_JUDGE_DID_NOT_ANSWER, id="did-not-answer"),
    pytest.param(NotJudged.NOT_ASKED, THE_JUDGE_WAS_NOT_ASKED, id="not-asked")
])
def test_an_analysis_already_short_that_no_judge_read_stays_short_saying_both(
        not_judged: NotJudged, said: str) -> None:
    # Which of the two, since a judge that was never asked has nothing wrong with it.
    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[SOME_FAULT], reaches_a_cause=True,
                              **_read_through(doubts=not_judged))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because=f"the answer still had faults the checks found; {said}")
        )


@pytest.mark.unit
def test_an_analysis_whose_asking_stopped_on_a_flagged_claim_names_the_claim() -> None:
    # Said only that the asking stopped, a reader is not told that a sentence
    # of the page was sent back for correction and never corrected.
    some_claim = "the fallback went off for everyone"

    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=True,
                              **_read_through(stopped=AskingStopped.DID_NOT_ANSWER,
                                              doubts=[_a_doubt(some_claim)]))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="the model did not answer, so the asking stopped; "
                                  f'a claim the record may not hold: "{some_claim}"')
        )


@pytest.mark.unit
def test_a_doubt_on_the_analysis_leaves_the_other_criteria_as_they_were() -> None:
    # A claim of the model's is the analysis's; the timeline and the figures
    # are written by code, and are no less collected for a sentence beside them.
    dont_care_claim = "the fallback went off for everyone"

    Scenario() \
        .given(
            a_complete_document := _a_document()
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=True,
                              **_read_through(doubts=[_a_doubt(dont_care_claim)]))
        ) \
        .then(
            all_of(
                _says_because(KEY_DATA_COLLECTED, met=True, because=None),
                _says_because(IMPACT_ASSESSED, met=True, because=None)
            )
        )


@pytest.mark.unit
def test_an_analysis_that_tried_no_candidate_is_not_complete() -> None:
    # A chain of steps can end on a cause nothing confirmed. The document then
    # says, rightly, that it is not a confirmed cause - and a ticked box beside
    # it says the opposite.
    Scenario() \
        .given(
            a_document_trying_nothing := _a_document(hypotheses=[
                _a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))
            ])
        ) \
        .when(
            lambda: review_of(a_document_trying_nothing, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="no candidate was confirmed - none was tried")
        )


@pytest.mark.unit
def test_a_candidate_never_tried_for_a_reason_is_still_one_nobody_tried() -> None:
    # Its row says why the test was held back; read as a verdict, the reason
    # made a candidate nobody tested one that was tried and came to nothing.
    Scenario() \
        .given(
            a_document_trying_nothing := _a_document(hypotheses=[
                _a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED, why="some reason"))
            ])
        ) \
        .when(
            lambda: review_of(a_document_trying_nothing, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="no candidate was confirmed - none was tried")
        )


@pytest.mark.unit
def test_a_row_that_never_recorded_what_became_of_its_cause_is_no_row_to_review() -> None:
    # The review reads the document just written, which says it of every row. Deciding
    # by the row's words instead would be a second reading of them.
    Scenario() \
        .given(
            a_document_of_another_release := _a_document(hypotheses=[
                a_hypothesis_weighed(summary="dont care", confidence=None, result="dont care",
                                     became=NOT_RECORDED, label="C1")])
        ) \
        .when(
            attempting(lambda: review_of(a_document_of_another_release, faults=[],
                                         reaches_a_cause=True,
                                         **_read_through()))
        ) \
        .then(
            an_error_was_raised(ValueError)
        )


@pytest.mark.unit
@pytest.mark.parametrize("became", [
    WhatBecame(no_verdict=NoVerdict.ACTION_NOT_TAKEN),
    WhatBecame(no_verdict=NoVerdict.ACTION_NOT_TAKEN, why="some reason")
], ids=["bare", "with-why"])
def test_a_candidate_whose_action_was_not_taken_is_still_one_nobody_tried(
        became: WhatBecame) -> None:
    # Its action was reached for and ended before its write, so nothing was
    # changed and nothing tested it. Said apart from "never tried" on its row,
    # and counted with it here: read as a verdict, it would make a cause nobody
    # tested one that was tried and came to nothing.
    Scenario() \
        .given(
            a_document_trying_nothing := _a_document(hypotheses=[
                _a_row(became)
            ])
        ) \
        .when(
            lambda: review_of(a_document_trying_nothing, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="no candidate was confirmed - none was tried")
        )


@pytest.mark.unit
@pytest.mark.parametrize("became", [
    WhatBecame(no_verdict=NoVerdict.NOT_KNOWN_WHETHER_TRIED),
    WhatBecame(no_verdict=NoVerdict.TRIED_NO_VERDICT_RECORDED)
], ids=["not-known-whether-tried", "tried-no-verdict-recorded"])
def test_a_candidate_whose_change_may_have_been_made_is_not_one_nobody_tried(
        became: WhatBecame) -> None:
    # Its change was made, or nobody can say it was not - so "none was tried"
    # would tell a reader the service was left alone.
    Scenario() \
        .given(
            a_document_trying_something := _a_document(hypotheses=[
                _a_row(became)
            ])
        ) \
        .when(
            lambda: review_of(a_document_trying_something, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False, because="no candidate was confirmed")
        )


@pytest.mark.unit
@pytest.mark.parametrize("refusal", [
    refusal for refusal in Refusal if refusal is not Refusal.NO_MITIGATION_PROPOSED
], ids=lambda refusal: refusal.value)
def test_an_analysis_whose_leader_was_not_argus_s_to_test_says_why_and_is_left_for_a_person(
        refusal: Refusal) -> None:
    # Nothing was tried because Argus held the leading candidate back at a
    # boundary of its own - at the gate, a record nobody could read among its
    # reasons, or at the claim, where another change to the subject may still
    # stand. The analysis went as far as Argus may,
    # and what is left is a person's - which each refusal says in its own
    # words, since each sends a reader to a different next step. The words the
    # timeline and the candidate's row say it in: three spellings of one
    # reason read as three reasons.
    Scenario() \
        .given(
            a_document_refused_its_test := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(refusal)])
        ) \
        .when(
            lambda: review_of(a_document_refused_its_test, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None, because=why_it_was_refused(refusal))
        )


@pytest.mark.unit
@pytest.mark.parametrize("refusal", [Refusal.NOTHING_COULD_CONFIRM_IT, Refusal.METRICS_NOT_READ,
                                     Refusal.THE_SERVICE_CAME_BACK,
                                     Refusal.AT_ITS_AUTOSCALER_S_CEILING],
                         ids=lambda refusal: refusal.value)
def test_an_analysis_whose_leader_s_test_is_recommended_names_the_item_it_is_done_under(
        refusal: Refusal) -> None:
    # The person's step is the recommended action, and the review says which
    # item that is, as it names the proposed fix's.
    some_recommendation = "Roll back io-shop"

    Scenario() \
        .given(
            a_document_recommending_its_test := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(refusal)],
                recommended_action=some_recommendation,
                action_items=[ActionItem(number="AI-1", text=some_recommendation,
                                         type=ActionItemType.MITIGATE, owner=None,
                                         tracking=None, status=ActionItemStatus.OPEN)])
        ) \
        .when(
            lambda: review_of(a_document_recommending_its_test, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because=f"{why_it_was_refused(refusal)} (AI-1)")
        )


@pytest.mark.unit
def test_an_analysis_with_faults_beside_a_held_test_says_both() -> None:
    # A fault kept in the answer cost the review the reason the leader's test
    # was held back, and the item its next step is done under.
    Scenario() \
        .given(
            a_document_refused_its_test := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(Refusal.NOTHING_COULD_CONFIRM_IT)])
        ) \
        .when(
            lambda: review_of(a_document_refused_its_test, faults=["dont care"],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because=f"the answer still had faults the checks found; "
                                  f"{why_it_was_refused(Refusal.NOTHING_COULD_CONFIRM_IT)}")
        )


@pytest.mark.unit
def test_an_analysis_whose_leader_was_short_of_evidence_is_not_complete_whatever_came_after(
) -> None:
    # The walk tests the leading candidate first. With no mitigation proposed
    # for it, it moves on, and a later candidate held back at a boundary does
    # not make the leader's shortfall a person's.
    Scenario() \
        .given(
            a_document_short_on_its_leader := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED)),
                            _a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED), label="C2")],
                resolution=[_a_refusal(Refusal.NO_MITIGATION_PROPOSED),
                            _a_refusal(Refusal.NOT_A_GENERIC_MITIGATION)])
        ) \
        .when(
            lambda: review_of(a_document_short_on_its_leader, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="no candidate was confirmed - none was tried")
        )


@pytest.mark.unit
def test_a_test_refused_as_not_argus_s_names_the_fix_whose_tests_confirm_its_reading() -> None:
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care")

    Scenario() \
        .given(
            a_document_with_a_fix := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(Refusal.WOULD_UNDO_A_MEANT_CHANGE)],
                pull_request=some_fix,
                action_items=[ActionItem(number="AI-1", text="dont care",
                                         type=ActionItemType.MITIGATE, owner=None,
                                         tracking=some_fix.url,
                                         status=ActionItemStatus.OPEN)])
        ) \
        .when(
            lambda: review_of(a_document_with_a_fix, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because=f"{why_it_was_refused(Refusal.WOULD_UNDO_A_MEANT_CHANGE)}; "
                                  f"running the proposed fix's tests against the current code "
                                  f"would confirm Code-Fix's reading, not that the code it reads "
                                  f"is what ran (AI-1)")
        )


@pytest.mark.unit
def test_a_test_refused_as_not_argus_s_beside_a_fix_bringing_no_test_says_it_brings_none() -> None:
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care", brings_a_test=False)

    Scenario() \
        .given(
            a_document_with_a_fix_bringing_no_test := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(Refusal.WOULD_UNDO_A_MEANT_CHANGE)],
                pull_request=some_fix,
                action_items=[ActionItem(number="AI-1", text="dont care",
                                         type=ActionItemType.MITIGATE, owner=None,
                                         tracking=some_fix.url,
                                         status=ActionItemStatus.OPEN)])
        ) \
        .when(
            lambda: review_of(a_document_with_a_fix_bringing_no_test, faults=[],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because=f"{why_it_was_refused(Refusal.WOULD_UNDO_A_MEANT_CHANGE)}; "
                                  f"the proposed fix (AI-1) brings no test that would confirm "
                                  f"Code-Fix's reading")
        )


@pytest.mark.unit
def test_a_test_held_back_for_a_change_nothing_recorded_is_left_to_a_person() -> None:
    # The candidate named its change and the record held none to undo: the
    # analysis went as far as Argus could take it, and undoing the change is a
    # person's. Said as "none was tried", the review read as an analysis that
    # fell short.
    Scenario() \
        .given(
            a_document_held_for_an_unrecorded_change := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(Refusal.NAMED_CHANGE_NOT_RECORDED)])
        ) \
        .when(
            lambda: review_of(a_document_held_for_an_unrecorded_change, faults=[],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because=why_it_was_refused(Refusal.NAMED_CHANGE_NOT_RECORDED))
        )


@pytest.mark.unit
def test_a_test_with_nothing_left_to_undo_is_left_to_a_person() -> None:
    # Somebody undid the change the leading candidate names before Argus could. The
    # analysis named the right thing to undo, and did not fall short.
    Scenario() \
        .given(
            a_document_whose_flag_was_put_back := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(Refusal.FLAG_ALREADY_PUT_BACK)])
        ) \
        .when(
            lambda: review_of(a_document_whose_flag_was_put_back, faults=[],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because=why_it_was_refused(Refusal.FLAG_ALREADY_PUT_BACK))
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_later_change", [Refusal.FLAG_CHANGED_ONLY_SINCE,
                                            Refusal.DEPLOYED_AGAIN_SINCE])
def test_a_test_held_back_for_a_change_made_since_is_left_to_a_person(
    a_later_change: Refusal
) -> None:
    # The analysis named the change, and what to do beside a later one is a person's to
    # decide.
    Scenario() \
        .given(
            a_document_whose_test_was_held_back := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(a_later_change)])
        ) \
        .when(
            lambda: review_of(a_document_whose_test_was_held_back, faults=[],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because=why_it_was_refused(a_later_change))
        )


@pytest.mark.unit
def test_an_analysis_with_no_mitigation_proposed_is_still_not_complete() -> None:
    # Nothing proposed is evidence missing, not a boundary Argus held: the
    # analysis fell short.
    Scenario() \
        .given(
            a_document_that_proposed_nothing := _a_document(
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))],
                resolution=[_a_refusal(Refusal.NO_MITIGATION_PROPOSED)])
        ) \
        .when(
            lambda: review_of(a_document_that_proposed_nothing, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="no candidate was confirmed - none was tried")
        )


@pytest.mark.unit
def test_an_analysis_whose_candidates_were_refuted_is_not_complete() -> None:
    Scenario() \
        .given(
            a_document_refuting_its_candidates := _a_document(hypotheses=[
                _a_row(WhatBecame(verdict=Verdict.REFUTED)),
                _a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED), label="C2")
            ])
        ) \
        .when(
            lambda: review_of(a_document_refuting_its_candidates, faults=[],
                              reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="no candidate was confirmed - those tried were refuted")
        )


@pytest.mark.unit
@pytest.mark.parametrize("results", [
    [WhatBecame(verdict=Verdict.STOPPED)],
    [WhatBecame(verdict=Verdict.REFUTED), WhatBecame(verdict=Verdict.STOPPED)],
    [WhatBecame(no_verdict=NoVerdict.TRIED_NOT_JUDGED)]
], ids=["stopped", "refuted-and-stopped", "tried-not-judged"])
def test_an_analysis_whose_tries_came_to_no_verdict_says_only_that_none_was_confirmed(
        results: list[WhatBecame]) -> None:
    # A candidate whose test a person's ending stopped was tried all the same,
    # so "none was tried" is false of it - and "those tried were refuted" is
    # false of a set where one came to no verdict.
    Scenario() \
        .given(
            a_document_trying_to_no_end := _a_document(hypotheses=[
                _a_row(became, label=f"C{place}")
                for place, became in enumerate(results, start=1)])
        ) \
        .when(
            lambda: review_of(a_document_trying_to_no_end, faults=[], reaches_a_cause=True,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False, because="no candidate was confirmed")
        )


@pytest.mark.unit
def test_an_analysis_that_stops_at_the_change_that_set_it_off_is_not_complete() -> None:
    # A rollback can confirm which change set the incident off and say nothing
    # of why that change broke the service. A chain ending on the change is a
    # trigger found, not a cause, and the model's own answer is what says so.
    Scenario() \
        .given(
            a_complete_document := _a_document(trigger=_a_trigger())
        ) \
        .when(
            lambda: review_of(a_complete_document, faults=[], reaches_a_cause=False,
                              **_read_through())
        ) \
        .then(
            all_of(
                _says_because(ANALYSIS_COMPLETE, met=False,
                              because="the chain does not reach a cause beyond the change "
                                      "that set it off"),
                _says(KEY_DATA_COLLECTED, met=True)
            )
        )


@pytest.mark.unit
def test_an_analysis_with_no_trigger_established_names_no_change_it_stops_at() -> None:
    # Nothing established what set the incident off, and the trigger section
    # says so. A line about a cause beyond "the change that set it off" would
    # name a change the same document has just said it does not have.
    Scenario() \
        .given(
            a_document_with_no_trigger := _a_document(trigger=None)
        ) \
        .when(
            lambda: review_of(a_document_with_no_trigger, faults=[], reaches_a_cause=False,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="the chain does not reach a cause")
        )


@pytest.mark.unit
def test_an_analysis_short_in_several_ways_says_each_in_the_order_checked() -> None:
    Scenario() \
        .given(
            a_document_short_every_way := _a_document(
                trigger=_a_trigger(),
                causal_chain=[_a_step("account pages failed")],
                hypotheses=[_a_row(WhatBecame(no_verdict=NoVerdict.NEVER_TRIED))])
        ) \
        .when(
            lambda: review_of(a_document_short_every_way, faults=[SOME_FAULT],
                              reaches_a_cause=False,
                              **_read_through())
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=False,
                          because="the answer still had faults the checks found; the causal "
                                  "chain stops at the symptom; no candidate was confirmed - "
                                  "none was tried; the chain does not reach a cause beyond the "
                                  "change that set it off")
        )


@pytest.mark.unit
def test_a_reading_the_root_cause_already_names_is_left_to_it_beside_the_fix_s_item() -> None:
    # Where the answer says the cause rests on the reading, the root cause says
    # so itself, naming it: said here as well, a page told it twice. What would
    # confirm it is the box's alone to say.
    some_fix = OpenedPullRequest(number=7, url="https://github.invalid/acme/shop/pull/7",
                                 branch="argus/fix")

    Scenario() \
        .given(
            a_document_whose_root_cause_names_the_reading := _a_document(
                root_cause="dont care",
                causal_chain=[_a_step("account pages failed"),
                              a_chain_step(text="the divisor was zero",
                                           cites=[some_evidence(label="F1", text="dont care")])],
                pull_request=some_fix,
                action_items=[ActionItem(number="AI-2", text="dont care",
                                         type=ActionItemType.PREVENT, owner=None,
                                         tracking=some_fix.url,
                                         status=ActionItemStatus.OPEN)])
        ) \
        .when(
            lambda: review_of(a_document_whose_root_cause_names_the_reading, faults=[],
                              reaches_a_cause=True,
                              **_read_through(rests_on_an_unrun_reading=True))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because="running the proposed fix's tests against the current code "
                                  "would confirm the reading, not that the code it reads is "
                                  "what ran (AI-2)")
        )


@pytest.mark.unit
def test_a_proposed_fix_bringing_no_test_is_said_to_bring_none_beside_the_root_cause() -> None:
    some_fix = OpenedPullRequest(number=7, url="https://github.invalid/acme/shop/pull/7",
                                 branch="argus/fix", brings_a_test=False)

    Scenario() \
        .given(
            a_document_whose_root_cause_names_the_reading := _a_document(
                root_cause="dont care",
                causal_chain=[_a_step("account pages failed"),
                              a_chain_step(text="the window was zero",
                                           cites=[some_evidence(label="F1", text="dont care")])],
                pull_request=some_fix,
                action_items=[ActionItem(number="AI-2", text="dont care",
                                         type=ActionItemType.PREVENT, owner=None,
                                         tracking=some_fix.url,
                                         status=ActionItemStatus.OPEN)])
        ) \
        .when(
            lambda: review_of(a_document_whose_root_cause_names_the_reading, faults=[],
                              reaches_a_cause=True,
                              **_read_through(rests_on_an_unrun_reading=True))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because="the proposed fix (AI-2) brings no test that would confirm "
                                  "the reading")
        )


@pytest.mark.unit
def test_a_cause_the_answer_says_rests_on_an_unrun_reading_is_left_for_a_person() -> None:
    # Cited beside a line showing the error, the reading still carried the
    # mechanism alone: the box was ticked beside a root cause calling the cause
    # unverified. Whether the line shows the mechanism is the model's to judge,
    # so the box follows its answer.
    Scenario() \
        .given(
            a_document_citing_a_reading_beside_the_error := _a_document(causal_chain=[
                _a_step("account pages failed"),
                a_chain_step(text="the divisor was zero",
                             cites=[some_evidence(label="F1", text="dont care"),
                                    some_evidence(label="G1", text="dont care")])
            ])
        ) \
        .when(
            lambda: review_of(a_document_citing_a_reading_beside_the_error, faults=[],
                              reaches_a_cause=True,
                              **_read_through(rests_on_an_unrun_reading=True))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=None,
                          because="the cause rests on F1, a reading of the source nothing ran")
        )


@pytest.mark.unit
def test_a_cause_the_answer_says_rests_on_more_than_a_reading_is_judged_on_the_rest() -> None:
    # A step citing a reading alone, which the model says something it read
    # bears out - a diff or a file as it ran shows what the reading says.
    Scenario() \
        .given(
            a_document_resting_on_a_reading := _a_document(causal_chain=[
                _a_step("account pages failed"),
                a_chain_step(text="the divisor was zero",
                             cites=[some_evidence(label="F1", text="dont care")])
            ])
        ) \
        .when(
            lambda: review_of(a_document_resting_on_a_reading, faults=[],
                              reaches_a_cause=True,
                              **_read_through(rests_on_an_unrun_reading=False))
        ) \
        .then(
            _says_because(ANALYSIS_COMPLETE, met=True, because=None)
        )


def _says(criterion: str, *, met: bool | None) -> Assertion[list[ReviewCriterion]]:
    def assertion(review: list[ReviewCriterion]) -> bool:
        said = [entry.met for entry in review if entry.criterion == criterion]

        if said != [met]:
            raise AssertionError(
                f"Expected the review to say [{criterion}] once, as {met}, got {said}.")

        return True

    return assertion


def _says_because(criterion: str, *, met: bool | None,
                  because: str | None) -> Assertion[list[ReviewCriterion]]:
    def assertion(review: list[ReviewCriterion]) -> bool:
        said = [(entry.met, entry.because) for entry in review if entry.criterion == criterion]

        if said != [(met, because)]:
            raise AssertionError(
                f"Expected the review to say [{criterion}] once, as {met} because "
                f"[{because}], got {said}.")

        return True

    return assertion


class _HowItWasRead(TypedDict):
    """What a review is told of how the answer was read, beside its faults and
    whether its chain reaches a cause."""

    rests_on_an_unrun_reading: bool | None
    stopped: AskingStopped | None
    doubts: Sequence[FlaggedClaim] | NotJudged


class _ReadInstead(TypedDict, total=False):
    """Any of `_HowItWasRead`, named by a case that is about it."""

    rests_on_an_unrun_reading: bool | None
    stopped: AskingStopped | None
    doubts: Sequence[FlaggedClaim] | NotJudged


def _read_through(**instead: Unpack[_ReadInstead]) -> _HowItWasRead:
    """An answer read to the end that rests on no unrun reading and that its judge
    doubts nothing of, as a case about something else needs it. A case names what was
    otherwise instead."""
    built = _HowItWasRead(rests_on_an_unrun_reading=None, stopped=None, doubts=())
    built.update(instead)

    return built


def _a_doubt(quote: str, *, fields: tuple[str, ...] = (ROOT_CAUSE_FIELD,)) -> FlaggedClaim:
    """A claim the grounding judge flagged on the answer kept, quoted from
    `fields` - the root cause unless a test is about where it was said."""
    return FlaggedClaim(quote=quote, rows=(), why="dont care", fields=fields)


def _a_step(text: str) -> ChainStep:
    return a_chain_step(text=text, cites=[some_evidence(label="E1", text="dont care")])


def _a_marker(marker: TimelineMarker) -> TimelineEntry:
    return a_timed_entry(at=SOME_MOMENT, who=None, text="dont care", marker=marker)


def _a_refusal(refusal: Refusal) -> ResolutionStep:
    return an_action_step(at=SOME_MOMENT, action="dont care", by="Argus", has_a_way_back=False,
                          outcome="not taken", label=None, refused=refusal)


class _WhatADocumentHolds(TypedDict, total=False):
    """Every field of a postmortem document, each typed as the model types it.

    Typed rather than `Any`, so mypy checks every name and value a case passes
    against this list, and this list against the model's own constructor: a
    field renamed in the model fails the typecheck here rather than being
    dropped while the case goes on asserting against the default.
    """

    root_cause: str | None
    executive_summary: str | None
    symptom: str | None
    customer_loss_estimate: Decimal | None
    estimate_currency: str | None
    engineer_minutes: int | None
    responders: int | None
    responder_titles: list[str]
    tokens_spent: int | None
    assumptions: list[str]
    pull_request: OpenedPullRequest | None
    recommended_action: str | None
    disproven_at: datetime | None
    leads: list[PostmortemLead]
    impact: Impact | None
    detection: Detection | None
    trigger: Trigger | None
    resolution: list[ResolutionStep]
    causal_chain: list[ChainStep]
    contributing_factors: list[ContributingFactor]
    hypotheses: list[HypothesisConsidered]
    action_items: list[ActionItem]
    lessons: Lessons | None
    timeline: list[TimelineEntry]
    changes_read: list[CitedChange]
    log_messages_read: list[CitedEvidence]
    deployment_changes_read: list[CitedEvidence]
    code_read: list[CitedEvidence]
    deploys_reading: ChannelReading
    flags_reading: ChannelReading
    logs_reading: ChannelReading
    review: list[ReviewCriterion]


def _a_row(became: WhatBecame, label: str = "C1") -> HypothesisConsidered:
    """A row of the hypotheses whose cause came to `became`, in the words it
    says - the one way the writer builds a row, so the review is handed what
    it is handed in a run."""
    return a_hypothesis_weighed(summary="dont care", confidence=None, result=became.said,
                                became=became, label=label)


def _a_document(**overrides: Unpack[_WhatADocumentHolds]) -> PostmortemDocument:
    """A document that meets every criterion it can, but for what a test says."""
    complete: _WhatADocumentHolds = {
        "root_cause": "dont care",
        "executive_summary": "dont care",
        "customer_loss_estimate": Decimal("500"),
        "estimate_currency": "usd",
        "engineer_minutes": None,
        "responders": None,
        "tokens_spent": None,
        "assumptions": [],
        "causal_chain": [_a_step("account pages failed"), _a_step("the divisor was zero")],
        "timeline": [_a_marker(TimelineMarker.IMPACT_BEGINS),
                     _a_marker(TimelineMarker.IMPACT_ENDS)],
        "hypotheses": [_a_row(WhatBecame(verdict=Verdict.CONFIRMED))],
        "deploys_reading": ChannelReading.READ,
        "flags_reading": ChannelReading.READ,
        "logs_reading": ChannelReading.READ
    }

    return PostmortemDocument(**(complete | overrides))


def _an_impact_of_nothing_read() -> Impact:
    """An incident no minute of whose metrics came back - the duration a floor
    from the alert, and no figure of how bad it was."""
    return an_impact(duration=timedelta(seconds=6), extent=ImpactExtent.AT_LEAST,
                     peak_error_rate=None, metrics_read=False)


def _a_trigger() -> Trigger:
    """A change the document established as what set the incident off. Only
    that there is one is read here."""
    return Trigger(subject="dont-care-flag", from_state="off", to_state="on",
                   changed_at=None)
