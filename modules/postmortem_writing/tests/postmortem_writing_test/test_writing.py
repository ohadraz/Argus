"""Arrangement, and nothing else.

Four collaborators do the work - one measures the incident, one asks the model
for prose, one turns both into the sentences the document discloses, and one
reviews the result - and this module puts what they return onto a page. So all
four are mocked here, and what is asserted is that each was given what it needs
and that what it answered reached the document unaltered.

The sections code writes from the record are not mocked: each is a value
computed from the evidence, and what is asserted is that it lands in its own
column. What each section says is `test_sections`'s subject.

None of the figures are recomputed here. `test_measuring` says what the numbers
are, `test_assumptions` says what the disclosures are, `test_conversation` says
what a usable answer is, `test_reviewing` says what the review makes of a
document, and `component/test_postmortem` runs them for real against a
document. Asserting an exchange rate in this file would be testing `measuring`
through two layers of indirection, and it would still pass if `writing` put the
figure in the wrong column.

The one judgement `writing` makes is what an unusable answer means: faults do
not stop a document being written, they go to the review with it, so the page
says on its face that it is partial.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence, Sized
from datetime import datetime, timedelta
from decimal import Decimal
from typing import cast
from unittest.mock import MagicMock, create_autospec

import pytest
from agent_runtime import FlaggedClaim, LLMClient
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from conversation_contract import Standing, Weighing
from core import to_iso
from evidence_contract import ChangeEvent, ChangeKind
from fix_contract import CodeUse, FileAsItRan, OpenedPullRequest
from investigation_contract import ChannelReading, FailureMode
from mitigation_contract import Verdict
from postmortem_contract import (
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    ContributingFactor,
    LatencyHarm,
    Lessons,
    PostmortemDocument,
    PostmortemLead,
    ReviewCriterion,
    TitleMinutes,
)
from postmortem_writing import DeploymentChangesRecord, EngagedResponder, write_postmortem
from postmortem_writing.answer import (
    ROOT_CAUSE_FIELD,
    WENT_WRONG_FIELD,
    SubmittedFactor,
    SubmittedItem,
    SubmittedPostmortem,
    SubmittedRuledOut,
    SubmittedStep,
)
from postmortem_writing.assumptions import assumptions_of
from postmortem_writing.citations import (
    the_cause_measured_labelled,
    the_changes_labelled,
    the_deployment_changes_labelled,
)
from postmortem_writing.conversation import (
    Answered,
    AskingStopped,
    NotJudged,
    answer_worth_writing,
)
from postmortem_writing.detection_lesson import the_detection_lesson
from postmortem_writing.estimate import DemandLevels, LatencyLevels, LoadLevels
from postmortem_writing.log_groups import grouped
from postmortem_writing.measuring import Measurements, measure
from postmortem_writing.reviewing import review_of
from postmortem_writing.sections import (
    detection_of,
    hypotheses_of,
    impact_of,
    logs_in_the_gap_of,
    record_action_items_of,
    resolution_of,
    timeline_of,
    trigger_of,
    why_no_trigger,
)
from postmortem_writing.sources import NotPaged
from postmortem_writing.summary import the_executive_summary

from postmortem_writing_test.framework.assertions import (
    estimates_a_loss_of,
    proposes_the_fix_at,
    reports_engineer_minutes,
    reports_executive_summary,
    reports_no_engineer_minutes,
    reports_no_root_cause,
    reports_paged,
    reports_responders,
    reports_root_cause,
    reports_the_titles,
    reports_tokens_spent,
    says_what_is_still_owed,
    states_the_estimate_is_in,
)
from postmortem_writing_test.framework.builders import (
    ENDED_AT,
    ONSET,
    RECOVERED_AT,
    SOME_CURRENCY,
    a_candidate,
    a_lead,
    a_log_of,
    a_measured_incident,
    a_model_answering_in_turn,
    a_submitted_answer,
    an_action,
    an_answer,
    an_engagement_of,
    an_evidence_bundle,
    asked_as_usual,
    some_sources,
)
from postmortem_writing_test.framework.sections import (
    a_chain_step,
    a_checked_point,
    a_ruling,
    some_evidence,
)

SOME_TITLE = "Senior Kuki"
SOME_OTHER_TITLE = "Site Reliability Engineer"
SOME_FLAG = "monthly-spend-feature"

DONT_CARE_WORKING_YEAR = 2080.0

DONT_CARE_SUMMARY = "dont care"
DONT_CARE_ACTION = "dont care"
DONT_CARE_STEP = "dont care"
DONT_CARE_FIX_EXPLANATION = "dont care"
DONT_CARE_HAD_IT_BEEN_OTHERWISE = "dont care"
DONT_CARE_SERVICE = "io-shop"
DONT_CARE_LOG_MESSAGE = "dont care"

# A candidate the investigation formed, in tests where what it says is not
# what they are about.
SOME_CANDIDATE = "a flag change"

# A log line one step of the cause cites, and the step citing it.
SOME_LOG_LINE = f"{to_iso(ONSET)} ZeroDivisionError in monthly_average"
SOME_STEP = "the monthly average divided by zero"

# One message, logged more than once, so that its lines group into one row.
SOME_WARNING = "some warning"

# What the model proposes be done, in the tests that number its proposals.
SOME_PROPOSAL = "test an empty month"
SOME_OTHER_PROPOSAL = "alert on account pages"

# What stops the harm, as the model says it - without the full stop a
# sentence ends on, which the document adds where it is missing.
SOME_REMEDY = "Switch the flag off, confirmed at the service"

# How long what stops the harm is kept, as the document says it after the
# model's words.
KEPT_IN_PLACE = "Keep it in place until the fault is fixed."

# Two leads, written one after the other, each its own message.
SOME_LEAD_WORDS = "the kuki flag was flipped at noon"
SOME_OTHER_LEAD_WORDS = "it is the database again"
SOME_TS = "1760000100.000200"
SOME_LATER_TS = "1760000200.000300"

DONT_CARE_REPOSITORY_ADDRESS = "https://example.invalid"
DONT_CARE_BRANCH = "argus/fix-abc"
SOME_PULL_REQUEST_NUMBER = 7
A_PULL_REQUEST = OpenedPullRequest(
    number=SOME_PULL_REQUEST_NUMBER,
    url=f"{DONT_CARE_REPOSITORY_ADDRESS}/pull/{SOME_PULL_REQUEST_NUMBER}",
    branch=DONT_CARE_BRANCH)


@pytest.mark.unit
def test_the_prose_the_model_wrote_is_what_the_document_says() -> None:
    # The root cause and the cause in plain words cross unaltered, and the
    # summary is code's, written from the record around that cause and what is
    # still at risk - or the document is not the answer that was checked. The
    # cause kept on its own, too: the line saying the postmortem was written
    # marks it inside the summary, and has nothing else to find it by.
    some_root_cause = "the checkout fallback was disabled by a flag toggle at 12:04"
    some_cause = "A flag change turned off the fallback checkout relies on."
    some_risk = "The fallback can be turned off the same way again."

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(),
            a_measurement := a_measured_incident(),
            a_model_that_answered := _asking_that_answers(
                a_submitted_answer(root_cause=some_root_cause,
                                   cause_in_plain_words=some_cause,
                                   still_at_risk=some_risk))
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=a_model_that_answered,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            all_of(
                reports_root_cause(some_root_cause),
                _reports_cause_in_plain_words(some_cause),
                reports_executive_summary(
                    the_executive_summary(an_incident_s_evidence, a_measurement, some_cause,
                                          some_risk))
            )
        )


@pytest.mark.unit
def test_the_symptom_the_model_named_is_the_document_s() -> None:
    # What a reader sees first and remembers the incident by. Prose, so the
    # model's words, crossing unaltered for the reason the root cause does.
    some_symptom = "Account pages failed"

    Scenario() \
        .given(
            a_model_that_answered := _asking_that_answers(
                SubmittedPostmortem.model_validate(an_answer(symptom=some_symptom)))
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=a_model_that_answered,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _reports_symptom(some_symptom)
        )


@pytest.mark.unit
def test_a_field_the_answer_never_carried_is_absent_rather_than_empty() -> None:
    # An answer nothing could be read out of - a model that wrote prose, or
    # called the wrong tool. The document is still written, and the field it
    # could not fill has to be absent: an empty string on a page reads as a
    # root cause somebody wrote and left blank. A section that is many things
    # is the exception, and is empty: there is no list to be absent from.
    Scenario() \
        .given(
            an_answer_carrying_nothing := _asking_that_answers(SubmittedPostmortem())
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=an_answer_carrying_nothing,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            all_of(
                reports_no_root_cause(),
                _publishes("the lessons", lambda document: document.lessons, None),
                _publishes("the causal chain", lambda document: document.causal_chain, []),
                _publishes("the contributing factors",
                           lambda document: document.contributing_factors, [])
            )
        )


@pytest.mark.unit
def test_the_figures_measured_are_the_figures_published() -> None:
    # Every column the document carries about money and people, taken from one
    # measured incident. What makes this worth asserting is not the arithmetic -
    # it is that each figure lands in its own column, and a document that put
    # the responders where the minutes go would be wrong in a way no reader
    # could see.
    some_loss = Decimal("1234.56")

    Scenario() \
        .given(
            an_engagement := an_engagement_of([
                EngagedResponder(minutes=15, job_title=SOME_TITLE),
                EngagedResponder(minutes=10, job_title=SOME_OTHER_TITLE)
            ]),
            a_fully_measured_incident := a_measured_incident(
                loss=some_loss,
                engaged=an_engagement)
        ) \
        .when(
            lambda: write_postmortem(
                an_evidence_bundle(),
                some_sources(),
                _dont_care_llm(),
                measure=_measuring_that_returns(a_fully_measured_incident),
                ask=_asking_that_answers(a_submitted_answer()),
                disclose=_disclosing_that_returns([]),
                **asked_as_usual())
        ) \
        .then(
            all_of(
                estimates_a_loss_of(some_loss),
                states_the_estimate_is_in(SOME_CURRENCY),
                reports_engineer_minutes(an_engagement.minutes),
                reports_responders(an_engagement.responders),
                reports_paged(expected=True),
                reports_the_titles(SOME_TITLE, SOME_OTHER_TITLE)
            )
        )


@pytest.mark.unit
def test_the_response_is_kept_by_title_as_well() -> None:
    # Held per title, for the executive synopsis to price: a band prices a
    # title, and the totals beside it cannot be priced.
    some_minutes, some_other_minutes = 15, 10

    Scenario() \
        .given(
            an_incident_two_titles_responded_to := a_measured_incident(
                engaged=an_engagement_of([
                    EngagedResponder(minutes=some_minutes, job_title=SOME_TITLE),
                    EngagedResponder(minutes=some_other_minutes, job_title=SOME_OTHER_TITLE)
                ]))
        ) \
        .when(
            lambda: write_postmortem(
                an_evidence_bundle(),
                some_sources(),
                _dont_care_llm(),
                measure=_measuring_that_returns(an_incident_two_titles_responded_to),
                ask=_asking_that_answers(a_submitted_answer()),
                disclose=_disclosing_that_returns([]),
                **asked_as_usual())
        ) \
        .then(
            _publishes("the minutes by title", lambda document: document.minutes_by_title, [
                TitleMinutes(title=SOME_TITLE, responders=1, minutes=some_minutes),
                TitleMinutes(title=SOME_OTHER_TITLE, responders=1, minutes=some_other_minutes)
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize("engaged", [None, NotPaged()], ids=["nobody-could-say", "not-paged"])
def test_a_response_nobody_measured_or_nobody_was_paged_for_keeps_no_title(
        engaged: NotPaged | None) -> None:
    Scenario() \
        .given(
            an_incident_with_no_response_measured := a_measured_incident().model_copy(
                update={"engaged": engaged})
        ) \
        .when(
            lambda: write_postmortem(
                an_evidence_bundle(),
                some_sources(),
                _dont_care_llm(),
                measure=_measuring_that_returns(an_incident_with_no_response_measured),
                ask=_asking_that_answers(a_submitted_answer()),
                disclose=_disclosing_that_returns([]),
                **asked_as_usual())
        ) \
        .then(
            _publishes("the minutes by title", lambda document: document.minutes_by_title, [])
        )


@pytest.mark.unit
def test_an_incident_nobody_could_measure_reports_no_response() -> None:
    # The absence has to survive the arrangement. A document defaulting the
    # minutes to zero because nobody answered would report an incident that
    # took nobody's night, out of a source Argus failed to reach.
    Scenario() \
        .given(
            an_incident_nobody_could_say_who_worked_on := a_measured_incident(engaged=None)
        ) \
        .when(
            lambda: write_postmortem(
                an_evidence_bundle(),
                some_sources(),
                _dont_care_llm(),
                measure=_measuring_that_returns(
                    an_incident_nobody_could_say_who_worked_on),
                ask=_asking_that_answers(a_submitted_answer()),
                disclose=_disclosing_that_returns([]),
                **asked_as_usual())
        ) \
        .then(
            all_of(
                reports_no_engineer_minutes(),
                reports_paged(expected=None)
            )
        )


@pytest.mark.unit
def test_an_incident_nobody_was_paged_for_reports_no_minutes_spent() -> None:
    # Nobody was asked to respond, so nobody's minutes went on it: zero, not
    # the blank of a source Argus failed to reach. Left blank, the two read
    # alike, and only one of them is unknown.
    Scenario() \
        .given(
            an_incident_nobody_was_paged_for := a_measured_incident().model_copy(
                update={"engaged": NotPaged()})
        ) \
        .when(
            lambda: write_postmortem(
                an_evidence_bundle(),
                some_sources(),
                _dont_care_llm(),
                measure=_measuring_that_returns(an_incident_nobody_was_paged_for),
                ask=_asking_that_answers(a_submitted_answer()),
                disclose=_disclosing_that_returns([]),
                **asked_as_usual())
        ) \
        .then(
            all_of(
                reports_engineer_minutes(0),
                reports_responders(0),
                reports_paged(expected=False)
            )
        )


@pytest.mark.unit
def test_the_disclosures_produced_are_the_disclosures_listed() -> None:
    # In the order they were produced, and nothing added on the way past. The
    # order is the disclosure module's, and a document that sorted them or
    # deduplicated them would be editing what the page admits to.
    some_disclosures = ["the first thing assumed", "the second thing assumed"]

    Scenario() \
        .given(
            a_disclosure_of_two_things := _disclosing_that_returns(some_disclosures)
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=a_disclosure_of_two_things,
                                     **asked_as_usual())
        ) \
        .then(
            _lists_exactly(some_disclosures)
        )


@pytest.mark.unit
def test_the_review_is_of_the_document_as_written_with_the_faults_still_in_it() -> None:
    # The one judgement this module makes. The faults do not stop a document
    # being written - the incident is over and a partial account is worth more
    # than none - so they go to the review beside the document they are about,
    # and the page says on its face what it is.
    some_faults = ["the field [root_cause] was missing"]
    some_review = [a_checked_point(criterion="some criterion", met=False)]
    a_reviewer = _reviewing_that_returns(some_review)

    Scenario() \
        .given(
            an_answer_still_wrong := _asking_that_answers(a_submitted_answer(),
                                                          faults=some_faults)
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=an_answer_still_wrong,
                                     disclose=_disclosing_that_returns([]),
                                     review=a_reviewer,
                                     **asked_as_usual())
        ) \
        .then(
            all_of(
                _publishes("the review", lambda document: document.review, some_review),
                _reviewed_as_written(a_reviewer, some_faults)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("stopped", list(AskingStopped))
def test_why_the_asking_stopped_goes_to_the_review_apart_from_the_faults(
        stopped: AskingStopped) -> None:
    # A model that did not answer, or was out of reach, or a request the API
    # rejected is no fault the checks found - and a first ask stopped short has
    # no answer for them to find one in. The review says each in its own words.
    some_review = [a_checked_point(criterion="some criterion", met=False)]
    a_reviewer = _reviewing_that_returns(some_review)

    Scenario() \
        .given(
            an_asking_stopped_short := _asking_that_answers(a_submitted_answer(),
                                                            stopped=stopped)
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=an_asking_stopped_short,
                                     disclose=_disclosing_that_returns([]),
                                     review=a_reviewer,
                                     **asked_as_usual())
        ) \
        .then(
            _reviewed_as_written(a_reviewer, [], stopped)
        )


@pytest.mark.unit
def test_the_review_is_handed_what_the_judge_doubts_apart_from_the_faults() -> None:
    # A doubt is for a person to settle, never a fault the checks found: the
    # faults reach the review as they were, and each doubt whole, since the
    # review words one by the field it was quoted from.
    dont_care_reason = "the record shows otherwise"
    some_doubt = FlaggedClaim(quote="the fallback went off for everyone", rows=(),
                              why=dont_care_reason, fields=(ROOT_CAUSE_FIELD,))
    another_doubt = FlaggedClaim(quote="nobody else changed a flag", rows=(),
                                 why=dont_care_reason, fields=(f"{WENT_WRONG_FIELD} 1",))
    a_reviewer = _reviewing_that_returns([])

    Scenario() \
        .given(
            an_answer_the_judge_doubts := _asking_that_answers(
                a_submitted_answer(),
                doubts=[some_doubt, another_doubt])
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=an_answer_the_judge_doubts,
                                     disclose=_disclosing_that_returns([]),
                                     review=a_reviewer,
                                     **asked_as_usual())
        ) \
        .then(
            all_of(
                _reviewed_as_written(a_reviewer, []),
                _reviewed_doubting(a_reviewer, [some_doubt, another_doubt])
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("not_judged", list(NotJudged))
def test_the_review_is_told_why_no_judge_read_the_answer(not_judged: NotJudged) -> None:
    # Handed on as it is, and never as an empty list, which the review reads as
    # an answer read and nothing doubted.
    a_reviewer = _reviewing_that_returns([])

    Scenario() \
        .given(
            an_answer_nobody_judged := _asking_that_answers(a_submitted_answer(),
                                                            doubts=not_judged)
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=an_answer_nobody_judged,
                                     disclose=_disclosing_that_returns([]),
                                     review=a_reviewer,
                                     **asked_as_usual())
        ) \
        .then(
            _reviewed_doubting(a_reviewer, not_judged)
        )


@pytest.mark.unit
@pytest.mark.parametrize("reaches_a_cause", [True, False], ids=["reaches", "stops"])
def test_the_review_is_told_whether_the_answer_says_its_chain_reaches_a_cause(
        *, reaches_a_cause: bool) -> None:
    # The model's own word on its chain, and the review's only source for it:
    # nothing in the document as written says whether a step got past the
    # change that set the incident off.
    a_reviewer = _reviewing_that_returns([])

    Scenario() \
        .given(
            an_answer_about_its_chain := _asking_that_answers(
                a_submitted_answer(reaches_a_cause=reaches_a_cause))
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=an_answer_about_its_chain,
                                     disclose=_disclosing_that_returns([]),
                                     review=a_reviewer,
                                     **asked_as_usual())
        ) \
        .then(
            _reviewed_knowing(a_reviewer, reaches_a_cause=reaches_a_cause)
        )


@pytest.mark.unit
@pytest.mark.parametrize("rests_on_an_unrun_reading", [True, False],
                         ids=["rests on a reading", "rests on more"])
def test_the_review_is_told_whether_the_answer_says_its_cause_rests_on_an_unrun_reading(
        *, rests_on_an_unrun_reading: bool) -> None:
    # The model's own word, and the review's only source for it: whether a
    # line cited beside the reading shows the mechanism is a judgement of what
    # both say.
    a_reviewer = _reviewing_that_returns([])

    Scenario() \
        .given(
            an_answer_about_its_cause := _asking_that_answers(
                a_submitted_answer(cause_rests_on_an_unrun_reading=rests_on_an_unrun_reading))
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=an_answer_about_its_cause,
                                     disclose=_disclosing_that_returns([]),
                                     review=a_reviewer,
                                     **asked_as_usual())
        ) \
        .then(
            _reviewed_knowing_whether_it_rests_on_a_reading(
                a_reviewer, rests_on_an_unrun_reading=rests_on_an_unrun_reading
            )
        )


@pytest.mark.unit
def test_a_cause_resting_on_an_unrun_reading_is_called_unverified_beside_it() -> None:
    # Said by the document rather than the model, so the root cause and the
    # review's box are written from one answer and cannot disagree - and named
    # by the readings the chain cites, which a reader can open.
    some_root_cause = "The average divides by this month's purchases, which can be none."
    some_line_cited = "T1"
    some_reading_cited = "F1"

    Scenario() \
        .given(
            an_answer_resting_on_a_reading := _asking_that_answers(
                a_submitted_answer(root_cause=some_root_cause,
                                   cause_rests_on_an_unrun_reading=True).model_copy(update={
                    "causal_chain": [
                        SubmittedStep(step=DONT_CARE_STEP, cites=[some_line_cited]),
                        SubmittedStep(step=DONT_CARE_STEP,
                                      cites=[some_reading_cited, some_line_cited])
                    ]}))
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measured_incident()),
                                     ask=an_answer_resting_on_a_reading,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            reports_root_cause(f"{some_root_cause} It rests on {some_reading_cited}, a reading "
                               f"of the source nothing ran, so it is unverified.")
        )


@pytest.mark.unit
def test_the_sections_the_record_holds_are_the_sections_published() -> None:
    # Each written by code from the record, and never asked of the model. A
    # flag change read, so the trigger is one and not nothing.
    some_flag_was = "off"
    some_flag_became = "on"
    some_reversion = f"revert_feature_flag on {SOME_FLAG}"
    some_moment_before_the_onset = ONSET - timedelta(minutes=2)

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                candidates=[a_candidate(SOME_CANDIDATE, subject=SOME_FLAG,
                                        from_state=some_flag_was, to_state=some_flag_became,
                                        tested=True, result=Verdict.CONFIRMED)],
                actions=[an_action(some_reversion, verdict=Verdict.CONFIRMED)],
                changes=[ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                     occurred_at=some_moment_before_the_onset,
                                     reference=SOME_FLAG,
                                     summary=DONT_CARE_SUMMARY)])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            all_of(
                _publishes("the detection",
                           lambda document: document.detection,
                           detection_of(an_incident_s_evidence)),
                _publishes("the trigger",
                           lambda document: document.trigger,
                           trigger_of(an_incident_s_evidence)),
                _publishes("the resolution",
                           lambda document: document.resolution,
                           resolution_of(an_incident_s_evidence)),
                _publishes("the hypotheses",
                           lambda document: document.hypotheses,
                           hypotheses_of(an_incident_s_evidence))
            )
        )


@pytest.mark.unit
def test_why_a_confirmed_cause_has_no_trigger_is_published() -> None:
    # Confirmed, with no change read: the document says why there is no
    # trigger rather than that none was established.
    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                candidates=[a_candidate(SOME_CANDIDATE, subject=SOME_FLAG,
                                        tested=True, result=Verdict.CONFIRMED)])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("why there is no trigger",
                       lambda document: document.no_trigger,
                       why_no_trigger(an_incident_s_evidence))
        )


@pytest.mark.unit
def test_the_impact_is_the_incident_as_measured_with_the_logs_in_what_the_metrics_missed(
) -> None:
    metrics_stopped_at = ONSET
    some_line_in_the_gap = _a_warning_at(metrics_stopped_at + timedelta(minutes=4),
                                         saying=DONT_CARE_LOG_MESSAGE)
    some_reading_ended = metrics_stopped_at + timedelta(minutes=20)
    serving_as_before = True

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(log_lines=[some_line_in_the_gap],
                                                         log_reading_ended=some_reading_ended),
            a_measurement := a_measured_incident(back_to_normal_at=None,
                                                 metrics_stopped_at=metrics_stopped_at)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer().model_copy(
                                         update={"logs_show_serving_as_before":
                                                 serving_as_before})),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the impact", lambda document: document.impact,
                       impact_of(a_measurement,
                                 logs_in_the_gap=logs_in_the_gap_of(
                                     an_incident_s_evidence, a_measurement,
                                     serving_as_before=serving_as_before),
                                 latency_told=[],
                                 disproven=False))
        )


@pytest.mark.unit
def test_the_impact_carries_how_long_requests_took_at_each_quantile_the_brief_tells() -> None:
    # The brief and the page tell one slowdown: told how much longer requests
    # took, a write-up said only that they took longer, and the page's Impact
    # and summary said nothing of it. A quantile that did not depart is no
    # slowdown, and the brief does not tell it.
    a_quantile_that_held = LatencyLevels(quantile="p50", baseline=41.0, while_broken=43.0,
                                         at_its_worst=48.0, departed=False)
    a_quantile_that_departed = LatencyLevels(quantile="p95", baseline=215.13,
                                             while_broken=586.4, at_its_worst=1449.0,
                                             departed=True)

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(),
            a_measurement := a_measured_incident(latency=[a_quantile_that_held,
                                                          a_quantile_that_departed])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("how long requests took",
                       lambda document: document.impact.latency_harm if document.impact else None,
                       [LatencyHarm(quantile=a_quantile_that_departed.quantile,
                                    before=a_quantile_that_departed.baseline,
                                    while_broken=a_quantile_that_departed.while_broken,
                                    at_its_worst=a_quantile_that_departed.at_its_worst)])
        )


@pytest.mark.unit
def test_the_load_the_brief_measured_is_published_under_the_labels_it_was_shown_by() -> None:
    # A step of the cause cites R1, and the page has the row it leads to.
    some_requests = LoadLevels(before=1200, while_broken=4200, at_its_highest=5400)

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                candidates=[a_candidate(DONT_CARE_SUMMARY,
                                        failure_mode=FailureMode.DEMAND_SATURATION,
                                        tested=True, result=Verdict.CONFIRMED)]),
            a_measurement := a_measured_incident(demand=DemandLevels(requests=some_requests,
                                                                     cpu_share=None))
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("what the metrics show of the confirmed cause",
                       lambda document: document.cause_measured,
                       the_cause_measured_labelled(an_incident_s_evidence, a_measurement))
        )


@pytest.mark.unit
def test_the_detection_carries_the_rules_wait_as_measured() -> None:
    # Measured rather than read off the record: the wait is the rule's, read
    # from the alerting system when the postmortem is written.
    some_wait = timedelta(minutes=5)

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(),
            a_measurement := a_measured_incident(rule_waits=some_wait)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the detection", lambda document: document.detection,
                       detection_of(an_incident_s_evidence, rule_waits=some_wait))
        )


@pytest.mark.unit
def test_the_detection_carries_whether_the_rule_held_before_the_onset_as_measured() -> None:
    held_before_the_onset = False

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(),
            a_measurement := a_measured_incident(rule_held_before_the_onset=held_before_the_onset)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the detection", lambda document: document.detection,
                       detection_of(an_incident_s_evidence,
                                    held_before_the_onset=held_before_the_onset))
        )


@pytest.mark.unit
def test_the_detection_carries_whether_the_memory_went_unread_as_measured() -> None:
    a_measurement = a_measured_incident().model_copy(update={"memory_unread": True})

    Scenario() \
        .given(an_incident_s_evidence := an_evidence_bundle()) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the detection", lambda document: document.detection,
                       detection_of(an_incident_s_evidence, memory_unread=True))
        )


@pytest.mark.unit
def test_the_detection_lesson_is_worked_out_from_what_was_measured() -> None:
    # Written by code, never asked of the model: every part of it is measured.
    some_alert_moment = ONSET + timedelta(minutes=12)
    some_wait = timedelta(0)
    some_look_back = timedelta(minutes=5)
    some_evaluation_interval = timedelta(minutes=1)

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(alerted_at=some_alert_moment),
            a_measurement := a_measured_incident(rule_waits=some_wait,
                                                 rule_looks_back=some_look_back,
                                                 rule_evaluated_every=some_evaluation_interval)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the detection lesson", lambda document: document.detection_lesson,
                       the_detection_lesson(an_incident_s_evidence, a_measurement))
        )


@pytest.mark.unit
def test_the_timeline_ends_where_the_measured_recovery_does() -> None:
    # Not where the record put it. The document's duration ends at the
    # measured recovery, and a timeline ending somewhere else would contradict
    # the figure printed beside it.
    some_measured_recovery = RECOVERED_AT
    some_recorded_recovery = RECOVERED_AT + timedelta(minutes=7)

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                recorded_recovery_at=some_recorded_recovery),
            a_measurement := a_measured_incident(back_to_normal_at=some_measured_recovery)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the timeline",
                       lambda document: document.timeline,
                       timeline_of(an_incident_s_evidence, a_measurement))
        )


@pytest.mark.unit
def test_the_model_s_proposals_are_numbered_after_the_record_s_own_items() -> None:
    # The record's items were numbered before the model was asked, so its
    # factors could name them; its own proposals follow on, in the order it
    # gave them. Open and nobody's: Argus edits no item after the document is
    # written, so whoever takes one on does so somewhere else.
    an_incident_s_evidence = an_evidence_bundle(pull_request=A_PULL_REQUEST)
    a_measurement = a_measured_incident()
    the_record_s_items = record_action_items_of(an_incident_s_evidence,
                                                a_measurement.back_to_normal_at)
    a_prevention = SubmittedItem(item=SOME_PROPOSAL, type=ActionItemType.PREVENT)
    a_detection = SubmittedItem(item=SOME_OTHER_PROPOSAL, type=ActionItemType.DETECT)

    Scenario() \
        .given(
            a_model_proposing_two := _asking_that_answers(
                a_submitted_answer().model_copy(update={"action_items": [a_prevention,
                                                                         a_detection]}))
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=a_model_proposing_two,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the action items", lambda document: document.action_items, [
                *the_record_s_items,
                _an_open_item(_item_number(len(the_record_s_items) + 1),
                              a_prevention.item, a_prevention.type),
                _an_open_item(_item_number(len(the_record_s_items) + 2),
                              a_detection.item, a_detection.type)
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize("said", [
    pytest.param(f"{SOME_REMEDY}.", id="ended-as-a-sentence"),
    pytest.param(SOME_REMEDY, id="not-ended")
])
def test_what_stops_the_harm_is_published_as_a_mitigation_after_the_model_s_proposals(
        said: str) -> None:
    # Last, so the numbers the model's factors gave its proposals stay theirs;
    # a mitigation, since it stops harm still going on. How long it is kept is
    # said after the model's words, as a sentence of its own: asked of the
    # model, a write-up dropped it two times in five, and tacked onto its last
    # clause it would read as that clause's.
    an_incident_s_evidence = an_evidence_bundle(
        actions=[an_action(DONT_CARE_ACTION, verdict=Verdict.REFUTED, put_back=True)])
    a_measurement = a_measured_incident(back_to_normal_at=None)
    # A refuted action and no pull request leave the record nothing to do.
    items_on_the_record = 0
    a_prevention = SubmittedItem(item=SOME_PROPOSAL, type=ActionItemType.PREVENT)

    Scenario() \
        .given(
            a_model_saying_what_stops_it := _asking_that_answers(
                a_submitted_answer().model_copy(update={
                    "action_items": [a_prevention],
                    "stops_the_harm": said}))
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=a_model_saying_what_stops_it,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the action items", lambda document: document.action_items, [
                _an_open_item(_item_number(items_on_the_record + 1),
                              a_prevention.item, a_prevention.type),
                _an_open_item(_item_number(items_on_the_record + 2),
                              f"{SOME_REMEDY}. {KEPT_IN_PLACE}",
                              ActionItemType.MITIGATE)
            ])
        )


@pytest.mark.unit
def test_why_the_change_put_back_did_not_help_is_published_as_a_mitigation_after_the_rest(
) -> None:
    # After what stops the harm, so every number before it stays as it was; a
    # mitigation, since the harm is still going on while nobody knows why the
    # change did not reach it. Then the document's own check for next time:
    # asked what to find out, a write-up settled the reach there and dropped it.
    an_incident_s_evidence = an_evidence_bundle(
        actions=[an_action(DONT_CARE_ACTION, verdict=Verdict.REFUTED, put_back=True)])
    a_measurement = a_measured_incident(back_to_normal_at=None)
    # A refuted action and no pull request leave the record nothing to do.
    items_on_the_record = 0
    some_remedy = "Switch the flag off."
    some_question = "Find out why the service kept reading the flag on."

    Scenario() \
        .given(
            a_model_saying_why := _asking_that_answers(
                a_submitted_answer().model_copy(update={
                    "stops_the_harm": some_remedy,
                    "why_it_did_not_help": some_question}))
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=a_model_saying_why,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the action items", lambda document: document.action_items, [
                _an_open_item(_item_number(items_on_the_record + 1),
                              f"{some_remedy} {KEPT_IN_PLACE}",
                              ActionItemType.MITIGATE),
                _an_open_item(_item_number(items_on_the_record + 2),
                              some_question, ActionItemType.MITIGATE),
                _an_open_item(_item_number(items_on_the_record + 3),
                              "Before the Mitigator judges a change it made, have it "
                              "confirm from the service's own logs that the change reached "
                              "the service.",
                              ActionItemType.PROCESS)
            ])
        )


@pytest.mark.unit
def test_a_factor_is_published_with_its_record_items_and_the_proposals_naming_it() -> None:
    # The model links each proposal to the factors it answers, by label; the
    # reader is shown each factor's items by number, as the record's are -
    # its own first, then each proposal that names it, in the order given.
    an_incident_s_evidence = an_evidence_bundle(pull_request=A_PULL_REQUEST)
    # The pull request is the record's one item: reviewing it.
    items_on_the_record = 1
    the_review_of_the_fix = _item_number(items_on_the_record)
    the_first_proposal = _item_number(items_on_the_record + 1)
    the_second_proposal = _item_number(items_on_the_record + 2)
    some_label = "CF-1"
    some_other_label = "CF-2"
    a_factor_the_record_answers = SubmittedFactor(
        label=some_label, factor="the canary started large",
        had_it_been_otherwise=DONT_CARE_HAD_IT_BEEN_OTHERWISE,
        addressed_by=[the_review_of_the_fix])
    a_factor_only_proposals_answer = SubmittedFactor(
        label=some_other_label, factor="no test covered an empty month",
        had_it_been_otherwise=DONT_CARE_HAD_IT_BEEN_OTHERWISE, addressed_by=[])

    Scenario() \
        .given(
            a_model_linking_by_label := _asking_that_answers(
                a_submitted_answer().model_copy(update={
                    "contributing_factors": [a_factor_the_record_answers,
                                             a_factor_only_proposals_answer],
                    "action_items": [
                        SubmittedItem(item=SOME_PROPOSAL, type=ActionItemType.PREVENT,
                                      answers=[some_label, some_other_label]),
                        SubmittedItem(item=SOME_OTHER_PROPOSAL, type=ActionItemType.DETECT,
                                      answers=[some_other_label])
                    ]}))
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measured_incident()),
                                     ask=a_model_linking_by_label,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the contributing factors",
                       lambda document: document.contributing_factors,
                       [ContributingFactor(text=a_factor_the_record_answers.factor,
                                           addressed_by=[the_review_of_the_fix,
                                                         the_first_proposal]),
                        ContributingFactor(text=a_factor_only_proposals_answer.factor,
                                           addressed_by=[the_first_proposal,
                                                         the_second_proposal])])
        )


@pytest.mark.unit
def test_each_step_carries_the_text_of_the_evidence_it_cites() -> None:
    # The label means nothing outside the prompt it was given in, and the
    # stored document is read without one.
    its_row = grouped(a_log_of(SOME_LOG_LINE), None, ONSET.date())[0]
    its_label = its_row.label

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(log_lines=[SOME_LOG_LINE])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(
                                         a_submitted_answer().model_copy(update={
                                             "causal_chain": [SubmittedStep(
                                                 step=SOME_STEP,
                                                 cites=[its_label])]
                                         })),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the causal chain", lambda document: document.causal_chain, [
                a_chain_step(text=SOME_STEP,
                             cites=[some_evidence(label=its_label, text=its_row.text)])
            ])
        )


@pytest.mark.unit
def test_what_a_step_ruled_out_carries_the_text_of_the_evidence_it_cites() -> None:
    # As the step does: the label means nothing in the stored document.
    its_row = grouped(a_log_of(SOME_LOG_LINE), None, ONSET.date())[0]
    its_label = its_row.label
    some_ruled_out = "a slow database, never logged"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(log_lines=[SOME_LOG_LINE])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(
                                         a_submitted_answer().model_copy(update={
                                             "causal_chain": [SubmittedStep(
                                                 step=SOME_STEP,
                                                 cites=[its_label],
                                                 ruled_out=[SubmittedRuledOut(
                                                     what=some_ruled_out,
                                                     cites=[its_label])])]
                                         })),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the causal chain", lambda document: document.causal_chain, [
                a_chain_step(text=SOME_STEP,
                             cites=[some_evidence(label=its_label, text=its_row.text)],
                             ruled_out=[a_ruling(text=some_ruled_out,
                                                 cites=[some_evidence(label=its_label,
                                                                      text=its_row.text)])])
            ])
        )


@pytest.mark.unit
def test_a_rule_out_the_record_says_is_marked_so_in_the_document() -> None:
    # Said by code in the rows' own words, the rule-out need not say those
    # words again beside it: the page cites its rows by label alone.
    its_row = grouped(a_log_of(SOME_LOG_LINE), None, ONSET.date())[0]
    its_label = its_row.label
    some_ruled_out = "a slow database, never logged"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(log_lines=[SOME_LOG_LINE])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(
                                         a_submitted_answer().model_copy(update={
                                             "causal_chain": [SubmittedStep(
                                                 step=SOME_STEP,
                                                 cites=[its_label],
                                                 ruled_out=[SubmittedRuledOut(
                                                     what=some_ruled_out,
                                                     cites=[its_label],
                                                     by_the_record=True)])]
                                         })),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the causal chain", lambda document: document.causal_chain, [
                a_chain_step(text=SOME_STEP,
                             cites=[some_evidence(label=its_label, text=its_row.text)],
                             ruled_out=[a_ruling(text=some_ruled_out,
                                                 cites=[some_evidence(label=its_label,
                                                                      text=its_row.text)],
                                                 said_by_the_record=True)])
            ])
        )


@pytest.mark.unit
def test_a_step_citing_a_log_split_where_the_metrics_stopped_carries_the_split_text() -> None:
    # The text a step carries is what the model was shown under the label it
    # cites, and the row on the page beside it is split - so the step is too.
    metrics_stopped_at = ONSET
    some_lines = [_a_warning_at(metrics_stopped_at - timedelta(minutes=5)),
                  _a_warning_at(metrics_stopped_at + timedelta(minutes=5))]
    its_label = grouped(a_log_of(*some_lines), None, ONSET.date())[0].label

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(log_lines=some_lines)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident(
                                             back_to_normal_at=None,
                                             metrics_stopped_at=metrics_stopped_at)),
                                     ask=_asking_that_answers(
                                         a_submitted_answer().model_copy(update={
                                             "causal_chain": [SubmittedStep(
                                                 step=SOME_STEP,
                                                 cites=[its_label])]
                                         })),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the causal chain", lambda document: document.causal_chain, [
                a_chain_step(text=SOME_STEP,
                             cites=[some_evidence(
                                 label=its_label,
                                 text=grouped(a_log_of(*some_lines), metrics_stopped_at,
                                              ONSET.date())[0].text)])
            ])
        )


@pytest.mark.unit
def test_a_citation_of_evidence_never_shown_is_not_published() -> None:
    # The check has named it already, and the review holds it against the
    # analysis. Kept, it would be a citation a reader can follow nowhere.
    its_row = grouped(a_log_of(SOME_LOG_LINE), None, ONSET.date())[0]
    its_label = its_row.label
    some_label_never_shown = "T99"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(log_lines=[SOME_LOG_LINE])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(
                                         a_submitted_answer().model_copy(update={
                                             "causal_chain": [SubmittedStep(
                                                 step=SOME_STEP,
                                                 cites=[its_label, some_label_never_shown])]
                                         }),
                                         faults=[f"the step cites [{some_label_never_shown}], "
                                                 f"which was never shown"]),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the causal chain", lambda document: document.causal_chain, [
                a_chain_step(text=SOME_STEP,
                             cites=[some_evidence(label=its_label, text=its_row.text)])
            ])
        )


@pytest.mark.unit
def test_the_factors_and_lessons_the_model_wrote_are_the_ones_published() -> None:
    some_lessons = Lessons(went_well=["the alert fired within minutes"],
                           went_wrong=["no test exercised an empty month"],
                           got_lucky=["the fault was behind a flag"])
    a_factor = SubmittedFactor(
        label="CF-1",
        factor="the canary started at full traffic",
        had_it_been_otherwise="a smaller canary would have failed fewer",
        addressed_by=[_item_number(1)])

    Scenario() \
        .given(
            a_model_that_answered := _asking_that_answers(
                a_submitted_answer().model_copy(update={
                    "contributing_factors": [a_factor],
                    "lessons": some_lessons
                }))
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=a_model_that_answered,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            all_of(
                _publishes("the contributing factors",
                           lambda document: document.contributing_factors,
                           [ContributingFactor(text=a_factor.factor,
                                               addressed_by=a_factor.addressed_by)]),
                _publishes("the lessons", lambda document: document.lessons, some_lessons)
            )
        )


@pytest.mark.unit
def test_the_changes_and_log_messages_shown_are_published_under_their_labels() -> None:
    # The prose cites them by the labels the model was shown them under, and
    # no other section is a row for either - so the document carries them, or
    # a reader told "the deploy P2" has nowhere to find out what P2 was. The
    # labels are asserted on their own as well, so a list that came back empty
    # from both sides cannot pass for one that was carried.
    some_changes = [_a_change("some-revision"), _a_change("some-other-revision")]
    some_log_lines = [f"{to_iso(ONSET)} one message", f"{to_iso(ONSET)} another message"]

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(changes=some_changes,
                                                         log_lines=some_log_lines)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            all_of(
                _publishes("the changes read",
                           lambda document: document.changes_read,
                           the_changes_labelled(an_incident_s_evidence)),
                _publishes("the changes' labels",
                           lambda document: [cited.label for cited in document.changes_read],
                           _labels_of("P", some_changes)),
                _publishes("the log messages read",
                           lambda document: document.log_messages_read,
                           grouped(an_incident_s_evidence.log_entries, None, ONSET.date())),
                _publishes("the log messages' count",
                           lambda document: len(document.log_messages_read),
                           len(some_log_lines))
            )
        )


@pytest.mark.unit
def test_the_log_messages_published_are_split_where_the_metrics_stopped_as_shown() -> None:
    # The page is where a reader follows a citation to, and a row summed across
    # the stop would hold figures the prose was never shown.
    metrics_stopped_at = ONSET
    some_lines = [_a_warning_at(metrics_stopped_at - timedelta(minutes=5)),
                  _a_warning_at(metrics_stopped_at + timedelta(minutes=5))]

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(log_lines=some_lines)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident(
                                             back_to_normal_at=None,
                                             metrics_stopped_at=metrics_stopped_at)),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the log messages read",
                       lambda document: document.log_messages_read,
                       grouped(a_log_of(*some_lines), metrics_stopped_at, ONSET.date()))
        )


@pytest.mark.unit
def test_the_log_messages_published_are_split_where_argus_first_acted_as_shown() -> None:
    # A row summed across the act would hold figures the prose was never shown.
    argus_acted = ONSET + timedelta(minutes=3)
    some_lines = [_a_warning_at(argus_acted - timedelta(minutes=2)),
                  _a_warning_at(argus_acted + timedelta(minutes=2))]
    dont_care_action = "some action"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                log_lines=some_lines,
                actions=[an_action(dont_care_action, taken_at=argus_acted)])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the log messages read",
                       lambda document: document.log_messages_read,
                       grouped(a_log_of(*some_lines), None, ONSET.date(), acted_at=argus_acted))
        )


@pytest.mark.unit
def test_the_document_carries_what_each_deployment_it_looked_into_changed() -> None:
    # Under the labels the model was shown them by, so a step of the cause
    # citing D1 has a row to lead to. The labels asserted on their own as well,
    # so two empty lists cannot pass for one carried.
    some_deployment_changes = [
        DeploymentChangesRecord(revision="some-revision", said=["some line"]),
        DeploymentChangesRecord(revision="some-other-revision", said=["another line"])
    ]

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                deployment_changes=some_deployment_changes)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            all_of(
                _publishes("what each deployment changed",
                           lambda document: document.deployment_changes_read,
                           the_deployment_changes_labelled(an_incident_s_evidence)),
                _publishes("their labels",
                           lambda document: [cited.label
                                             for cited in document.deployment_changes_read],
                           _labels_of("D", some_deployment_changes))
            )
        )


@pytest.mark.unit
def test_the_document_carries_what_code_fix_read_in_the_source() -> None:
    # Under the label the model was shown it by, so a step of the cause citing
    # F1 has a row to lead to.
    some_account = "some account of the code"
    its_label = "F1"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(fix_explanation=some_account)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("what Code-Fix read in the source",
                       lambda document: document.code_read,
                       [some_evidence(label=its_label, text=some_account)])
        )


@pytest.mark.unit
def test_the_document_carries_the_files_as_they_ran() -> None:
    # Under the label the model was shown each by, so a step of the cause
    # citing S1 has a row to lead to.
    a_file_as_it_ran = FileAsItRan(path="deploy/scrape.yaml",
                                   revision="53f02e9f6cb774f7f5869637bcc879941dcbc82d",
                                   as_read=False, content="selector:\n  port: metrics\n")
    its_label = "S1"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                fix_explanation=DONT_CARE_FIX_EXPLANATION).model_copy(update={
                    "files_as_they_ran": [a_file_as_it_ran]})
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the files as they ran",
                       lambda document: document.as_it_ran_read,
                       [some_evidence(label=its_label,
                                      text=f"{a_file_as_it_ran.path} at "
                                           f"{a_file_as_it_ran.revision[:7]}\n"
                                           f"{a_file_as_it_ran.content}",
                                      path=a_file_as_it_ran.path)])
        )


@pytest.mark.unit
def test_the_document_carries_how_the_code_outside_the_patch_uses_what_it_changes() -> None:
    # Under the label the model was shown each by, so a step of the cause
    # citing U1 has a row to lead to.
    a_use = CodeUse(name="total_this_month_cents", path="src/io_shop/spend_reconciliation.py",
                    line=109, function="reconcile_monthly_totals",
                    does="compares it with _bought_this_month(account)")
    its_label = "U1"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                fix_explanation=DONT_CARE_FIX_EXPLANATION).model_copy(update={
                    "uses_outside": [a_use]})
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("how the code outside the patch uses what it changes",
                       lambda document: document.uses_outside_read,
                       [some_evidence(
                           label=its_label,
                           text=f"{a_use.name} at {a_use.path}:{a_use.line}, in "
                                f"{a_use.function}: {a_use.does}")])
        )


@pytest.mark.unit
def test_the_document_carries_the_branch_code_fix_read() -> None:
    # What the code outside the patch was read on, for the page and the paper
    # to head its rows with.
    some_branch = "main"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                fix_explanation=DONT_CARE_FIX_EXPLANATION).model_copy(
                    update={"fix_branch_read": some_branch})
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the branch Code-Fix read",
                       lambda document: document.fix_branch_read,
                       some_branch)
        )


@pytest.mark.unit
def test_the_tokens_spent_are_left_to_whoever_holds_the_replay_log() -> None:
    # The agent holds no connection, and the count is of every call the
    # incident made - this one's among them, which are not all made while it
    # is still writing. Whoever holds the log reads it once the document is
    # written.
    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            reports_tokens_spent(None)
        )


@pytest.mark.unit
def test_the_fix_that_was_proposed_is_carried_onto_the_document() -> None:
    # Carried, not written. The walk already opened the pull request and
    # recorded where; a document that relied on the model mentioning it in its
    # prose would lose the address on every run where the prose read fine
    # without one - which is what happened.
    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(pull_request=A_PULL_REQUEST)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            proposes_the_fix_at(A_PULL_REQUEST.url)
        )


@pytest.mark.unit
def test_what_came_of_reading_each_channel_is_carried_onto_the_document() -> None:
    # The record tells a channel read and found empty from one never asked and
    # one asked with nothing back; the document's empty lists cannot, so what
    # came of each read travels beside them.
    some_deploys_reading = ChannelReading.UNANSWERED
    some_flags_reading = ChannelReading.ONLY_SINCE_ARGUS_ACTED
    some_logs_reading = ChannelReading.NOT_ASKED

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle().model_copy(update={
                "deploys_reading": some_deploys_reading,
                "flags_reading": some_flags_reading,
                "logs_reading": some_logs_reading})
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _reports_the_readings(deploys=some_deploys_reading,
                                  flags=some_flags_reading,
                                  logs=some_logs_reading)
        )


@pytest.mark.unit
def test_each_lead_is_reported_with_what_the_model_said_it_changed() -> None:
    # The record's facts carried across, and the model's one sentence beside
    # them: who wrote, what they wrote, and what the investigation made of it
    # are not the model's to restate, and whether it changed what was done is
    # the one part only prose can carry. A lead the model said nothing about
    # is reported with nothing said, never dropped - the person who wrote it
    # is owed the line either way.
    some_reason = "the flag history agrees"
    some_effect = "it named the flag reverted"
    a_supported_lead = a_lead(
        SOME_LEAD_WORDS,
        Weighing(standing=Standing.SUPPORTED, reason=some_reason),
        ts=SOME_TS
    )
    an_unweighed_lead = a_lead(SOME_OTHER_LEAD_WORDS, ts=SOME_LATER_TS)
    the_supported_label, the_unweighed_label = _labels_of("L", [a_supported_lead,
                                                                an_unweighed_lead])

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(leads=[a_supported_lead,
                                                                an_unweighed_lead])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer(
                                         lead_effects={the_supported_label: some_effect}
                                     )),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _reports_the_leads([
                PostmortemLead(label=the_supported_label,
                               person_id=a_supported_lead.person_id,
                               person_name=None,
                               text=a_supported_lead.text,
                               written_at=a_supported_lead.written_at,
                               weighing=a_supported_lead.weighing,
                               effect=some_effect),
                PostmortemLead(label=the_unweighed_label,
                               person_id=an_unweighed_lead.person_id,
                               person_name=None,
                               text=an_unweighed_lead.text,
                               written_at=an_unweighed_lead.written_at,
                               weighing=None,
                               effect=None)
            ])
        )


@pytest.mark.unit
def test_each_lead_carries_the_label_the_model_was_shown_it_by() -> None:
    # The prose cites a lead by it, so the page needs it for the citation to
    # lead anywhere - and it is written here, where the prompt numbered the
    # leads, so nothing downstream numbers them a second time and comes to
    # disagree about which lead a label names.
    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(leads=[
                a_lead(SOME_LEAD_WORDS, ts=SOME_TS),
                a_lead(SOME_OTHER_LEAD_WORDS, ts=SOME_LATER_TS)
            ])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the leads' labels",
                       lambda document: [lead.label for lead in document.leads],
                       _labels_of("L", an_incident_s_evidence.leads))
        )


@pytest.mark.unit
def test_each_lead_is_reported_under_its_writers_name_or_none_where_there_is_none() -> None:
    # The document names the person it owes the line to, as the chat platform
    # named them - and says it had no name where the platform could not, so
    # the page can stand the id in rather than a name nobody gave.
    some_name = "Some Person"
    a_named_lead = a_lead(SOME_LEAD_WORDS,
                          ts=SOME_TS).model_copy(update={"person_name": some_name})
    an_unnamed_lead = a_lead(SOME_OTHER_LEAD_WORDS, ts=SOME_LATER_TS)

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(leads=[a_named_lead, an_unnamed_lead])
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _names_the_writers([some_name, None])
        )


@pytest.mark.unit
def test_the_action_nobody_took_is_carried_onto_the_document() -> None:
    # Carried, not written, for the reason the pull request is: the gate worked
    # this out and declined it, and a document that relied on the model
    # mentioning it would lose the one thing a reader goes on to do - silently,
    # on every run where the summary read perfectly well without it.
    #
    # This one is worse to lose than the address. A postmortem that omits a
    # link still describes an incident somebody can act on; one that omits this
    # describes an incident that is over, and it is not over - the flag is
    # still on and the shop is still writing wrong totals.
    some_action_nobody_took = f"revert the {SOME_FLAG} flag"

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(
                recommended_action=some_action_nobody_took
            )
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            says_what_is_still_owed(some_action_nobody_took)
        )


@pytest.mark.unit
def test_an_incident_argus_acted_on_itself_owes_nobody_an_action() -> None:
    # The ordinary ending. Argus took the action and watched it work, so there
    # is nothing here for a person to do, and a document saying otherwise would
    # send somebody to repeat a change already made.
    Scenario() \
        .given(an_incident_s_evidence := an_evidence_bundle()) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            says_what_is_still_owed(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("disproven", "disproven_at"), [(True, ENDED_AT), (False, None)],
                         ids=["disproven", "any-other-ending"])
def test_a_disproven_alarm_is_published_as_closed_at_the_incident_s_close(
        *, disproven: bool, disproven_at: datetime | None) -> None:
    # Every part that says how an incident ended reads it. The close is the
    # disproof's moment: nothing moves an incident on from disproven.
    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(disproven=disproven)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("when it was disproven", lambda document: document.disproven_at,
                       disproven_at)
        )


@pytest.mark.unit
def test_the_impact_of_a_disproven_alarm_is_published_as_no_incident() -> None:
    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle(onset_at=None, disproven=True),
            a_measurement := a_measured_incident(onset_at=None, back_to_normal_at=None)
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _publishes("the impact", lambda document: document.impact,
                       impact_of(a_measurement, logs_in_the_gap=None, latency_told=[],
                                 disproven=True))
        )


@pytest.mark.unit
def test_an_incident_that_proposed_no_fix_offers_nowhere_to_read_one() -> None:
    # The ordinary ending: the flag went back and there was nothing in the code
    # to change. An empty link on the page would read as a proposal whose
    # address went missing.
    Scenario() \
        .given(an_incident_s_evidence := an_evidence_bundle()) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            proposes_the_fix_at(None)
        )


@pytest.mark.unit
def test_the_model_is_asked_about_the_incident_that_was_measured() -> None:
    # The whole reason the measuring happens first. A model handed figures from
    # anything but this incident writes fluent prose about a different one, and
    # the document reads perfectly either way.
    a_measurement = a_measured_incident()
    an_asker = _asking_that_answers(a_submitted_answer())

    Scenario() \
        .given(
            an_incident_s_evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: write_postmortem(an_incident_s_evidence,
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=an_asker,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            _was_asked_about(an_asker, an_incident_s_evidence.incident_id, a_measurement)
        )


@pytest.mark.unit
def test_the_answer_is_read_by_the_judge_the_document_was_handed() -> None:
    # Handed in rather than built here: which model judges, and where it is
    # reached, is the deployment's to say.
    an_asker = _asking_that_answers(a_submitted_answer())

    Scenario() \
        .given(
            some_judge := a_model_answering_in_turn()
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measured_incident()),
                                     ask=an_asker,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual(judge=some_judge))
        ) \
        .then(
            _judged_by(an_asker, some_judge)
        )


@pytest.mark.unit
@pytest.mark.parametrize("outage_ends_it", [True, False], ids=["last-try", "tries-left"])
def test_the_answer_is_asked_for_saying_whether_an_outage_ends_it(*, outage_ends_it: bool) -> None:
    # Whether this is the run's last try is the caller's to know; the asking
    # is only told what it comes to.
    an_asker = _asking_that_answers(a_submitted_answer())

    Scenario() \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measured_incident()),
                                     ask=an_asker,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual(outage_ends_it=outage_ends_it))
        ) \
        .then(
            _asked_with_an_outage_ending_it(an_asker, expected=outage_ends_it)
        )


@pytest.mark.unit
def test_the_disclosures_are_written_from_what_was_measured() -> None:
    # The disclosure module reads no source of its own, so everything it needs
    # has to arrive here: the incident as measured.
    a_measurement = a_measured_incident()
    a_discloser = _disclosing_that_returns([])

    Scenario() \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(a_measurement),
                                     ask=_asking_that_answers(a_submitted_answer()),
                                     disclose=a_discloser,
                                     **asked_as_usual())
        ) \
        .then(
            _disclosed_from(a_discloser, a_measurement)
        )


@pytest.mark.unit
def test_a_document_written_incomplete_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The page says so on its face; this is the line saying so to whoever is
    # watching the model rather than reading the document.
    some_faults = ["the field [root_cause] was missing"]
    logged_by = "postmortem_writing.writing"
    warning = "postmortem written incomplete"

    Scenario() \
        .given(
            an_answer_still_wrong := _asking_that_answers(a_submitted_answer(),
                                                          faults=some_faults)
        ) \
        .when(
            lambda: write_postmortem(an_evidence_bundle(),
                                     some_sources(),
                                     _dont_care_llm(),
                                     measure=_measuring_that_returns(
                                         a_measured_incident()),
                                     ask=an_answer_still_wrong,
                                     disclose=_disclosing_that_returns([]),
                                     **asked_as_usual())
        ) \
        .then(
            one_record_was_logged(caplog, logged_by, logging.WARNING, warning,
                                  values={"faults": some_faults})
        )


def _a_change(reference: str) -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.DEPLOY,
                       occurred_at=ONSET - timedelta(minutes=1),
                       reference=reference,
                       summary=DONT_CARE_SUMMARY)


def _a_warning_at(at: datetime, saying: str = SOME_WARNING) -> str:
    """A log line at `at` - saying, unless a test says otherwise, the one
    message these tests group."""
    return f"{to_iso(at)} WARN {DONT_CARE_SERVICE}: {saying}"


def _labels_of(letter: str, shown: Sized) -> list[str]:
    """The label each of `shown` is cited by - `letter` and its place, counting
    from one - worked out here rather than asked of the code that labels them."""
    return [f"{letter}{position}" for position in range(1, len(shown) + 1)]


def _item_number(position: int) -> str:
    """The action item at `position`, counting from one, by its number."""
    return f"AI-{position}"


def _an_open_item(number: str, text: str, kind: ActionItemType) -> ActionItem:
    """An item the document lists for somebody to take on: open, and nobody's."""
    return ActionItem(number=number, text=text, type=kind, owner=None, tracking=None,
                      status=ActionItemStatus.OPEN)


def _measuring_that_returns(measured: Measurements) -> MagicMock:
    measuring = create_autospec(measure)
    measuring.return_value = measured

    return cast(MagicMock, measuring)


def _reports_cause_in_plain_words(expected: str) -> Assertion[PostmortemDocument]:
    def assertion(document: PostmortemDocument) -> bool:
        if document.cause_in_plain_words != expected:
            raise AssertionError(
                f"Expected the cause in plain words [{expected}], got "
                f"[{document.cause_in_plain_words}].")

        return True

    return assertion


def _reports_symptom(expected: str) -> Assertion[PostmortemDocument]:
    def assertion(document: PostmortemDocument) -> bool:
        if document.symptom != expected:
            raise AssertionError(
                f"Expected the symptom [{expected}], got [{document.symptom}].")

        return True

    return assertion


def _reports_the_readings(deploys: ChannelReading, flags: ChannelReading,
                          logs: ChannelReading) -> Assertion[PostmortemDocument]:
    def assertion(document: PostmortemDocument) -> bool:
        reported = (document.deploys_reading, document.flags_reading, document.logs_reading)

        if reported != (deploys, flags, logs):
            raise AssertionError(
                f"Expected the deploys, the flags and the logs read as "
                f"[{deploys}, {flags}, {logs}], got [{', '.join(map(str, reported))}].")

        return True

    return assertion


def _asking_that_answers(answer: SubmittedPostmortem,
                         faults: list[str] | None = None,
                         stopped: AskingStopped | None = None,
                         doubts: Sequence[FlaggedClaim] | NotJudged = ()) -> MagicMock:
    asking = create_autospec(answer_worth_writing)
    asking.return_value = Answered(answer, faults if faults is not None else [], stopped,
                                   doubts)

    return cast(MagicMock, asking)


def _disclosing_that_returns(assumptions: list[str]) -> MagicMock:
    disclosing = create_autospec(assumptions_of)
    disclosing.return_value = assumptions

    return cast(MagicMock, disclosing)


def _reviewing_that_returns(review: list[ReviewCriterion]) -> MagicMock:
    reviewing = create_autospec(review_of)
    reviewing.return_value = review

    return cast(MagicMock, reviewing)


def _dont_care_llm() -> MagicMock:
    """A model nothing here ever reaches.

    Every test in this file mocks the asking, so the client is carried and not
    called - which is itself worth a double rather than a `None`, since a
    module that reached past its collaborator to the model would then fail
    here rather than in production.
    """
    return cast(MagicMock, create_autospec(_dont_care_llm))


def _publishes(what: str,
               read: Callable[[PostmortemDocument], object],
               expected: object) -> Assertion[PostmortemDocument]:
    """One section of the document, read off it by `read`, is `expected`."""
    def assertion(document: PostmortemDocument) -> bool:
        published = read(document)

        if published != expected:
            raise AssertionError(
                f"Expected the document to publish {what} as {expected}, got {published}.")

        return True

    return assertion


def _reports_the_leads(expected: list[PostmortemLead]) -> Assertion[PostmortemDocument]:
    def assertion(document: PostmortemDocument) -> bool:
        if document.leads != expected:
            raise AssertionError(
                f"Expected the document to report the leads {expected}, got "
                f"{document.leads}.")

        return True

    return assertion


def _names_the_writers(expected: list[str | None]) -> Assertion[PostmortemDocument]:
    """Each lead's writer by the name the document reports them under, in the
    order written."""
    def assertion(document: PostmortemDocument) -> bool:
        named = [lead.person_name for lead in document.leads]

        if named != expected:
            raise AssertionError(
                f"Expected the leads' writers named {expected}, got {named}."
            )

        return True

    return assertion


def _lists_exactly(expected: list[str]) -> Assertion[PostmortemDocument]:
    def assertion(document: PostmortemDocument) -> bool:
        if document.assumptions != expected:
            raise AssertionError(
                f"Expected the document to list {expected}, got {document.assumptions}")

        return True

    return assertion


def _reviewed_as_written(reviewing: MagicMock,
                         faults: list[str],
                         stopped: AskingStopped | None = None) -> Assertion[PostmortemDocument]:
    """The review was of this document - every section but the review itself -
    of the faults the answer still carried, and of why the asking stopped."""
    def assertion(document: PostmortemDocument) -> bool:
        reviewed, reviewed_with = reviewing.call_args.args
        stopped_as_reviewed = reviewing.call_args.kwargs.get("stopped")
        as_written = document.model_copy(update={"review": []})

        if reviewed != as_written:
            raise AssertionError(
                f"Expected the review to be of the document as written, got "
                f"[{reviewed}].")

        if reviewed_with != faults:
            raise AssertionError(
                f"Expected the review to be given the faults {faults}, got "
                f"{reviewed_with}.")

        if stopped_as_reviewed != stopped:
            raise AssertionError(
                f"Expected the review to be told the asking stopped as [{stopped}], got "
                f"[{stopped_as_reviewed}].")

        return True

    return assertion


def _reviewed_doubting(reviewing: MagicMock,
                       doubts: list[FlaggedClaim] | NotJudged
                       ) -> Assertion[PostmortemDocument]:
    """The review was handed exactly these flags as the judge's doubts, or why no
    judge read the answer."""
    def assertion(dont_care_document: PostmortemDocument) -> bool:
        told = reviewing.call_args.kwargs["doubts"]

        if told != doubts:
            raise AssertionError(
                f"Expected the review to be handed the doubts {doubts}, got {told}.")

        return True

    return assertion


def _reviewed_knowing(reviewing: MagicMock,
                      *, reaches_a_cause: bool) -> Assertion[PostmortemDocument]:
    """The review was told what the answer said of its own chain."""
    def assertion(dont_care_document: PostmortemDocument) -> bool:
        told = reviewing.call_args.kwargs.get("reaches_a_cause")

        if told is not reaches_a_cause:
            raise AssertionError(
                f"Expected the review to be told the chain reaches a cause: "
                f"{reaches_a_cause}, got {told}.")

        return True

    return assertion


def _reviewed_knowing_whether_it_rests_on_a_reading(
        reviewing: MagicMock, *, rests_on_an_unrun_reading: bool) -> Assertion[PostmortemDocument]:
    """The review was told whether the answer says its cause rests on a reading
    of the source nothing ran."""
    def assertion(dont_care_document: PostmortemDocument) -> bool:
        told = reviewing.call_args.kwargs.get("rests_on_an_unrun_reading")

        if told is not rests_on_an_unrun_reading:
            raise AssertionError(
                f"Expected the review to be told the cause rests on an unrun reading: "
                f"{rests_on_an_unrun_reading}, got {told}.")

        return True

    return assertion


def _was_asked_about(asking: MagicMock,
                     incident_id: str,
                     measured: Measurements) -> Assertion[PostmortemDocument]:
    """The model was put this incident, with these figures beside it."""
    def assertion(dont_care_document: PostmortemDocument) -> bool:
        _, evidence, put_to_it = asking.call_args.args

        if evidence.incident_id != incident_id:
            raise AssertionError(
                f"Expected the model to be asked about incident [{incident_id}], "
                f"got [{evidence.incident_id}].")

        if put_to_it is not measured:
            raise AssertionError(
                f"Expected the model to be given the incident as measured, got "
                f"[{put_to_it}].")

        return True

    return assertion


def _judged_by(asking: MagicMock, judge: LLMClient) -> Assertion[PostmortemDocument]:
    """The answer was asked for with this judge to read it."""
    def assertion(dont_care_document: PostmortemDocument) -> bool:
        handed = asking.call_args.kwargs.get("judge")

        if handed is not judge:
            raise AssertionError(
                f"Expected the answer read by the judge the document was handed, "
                f"got [{handed}].")

        return True

    return assertion


def _asked_with_an_outage_ending_it(asking: MagicMock,
                                    *, expected: bool) -> Assertion[PostmortemDocument]:
    """The answer was asked for saying whether an outage ends the asking."""
    def assertion(dont_care_document: PostmortemDocument) -> bool:
        handed = asking.call_args.kwargs.get("outage_ends_it")

        if handed is not expected:
            raise AssertionError(
                f"Expected the answer asked for with outage_ends_it [{expected}], got "
                f"[{handed}].")

        return True

    return assertion


def _disclosed_from(disclosing: MagicMock,
                    measured: Measurements) -> Assertion[PostmortemDocument]:
    def assertion(dont_care_document: PostmortemDocument) -> bool:
        _, disclosed_from = disclosing.call_args.args

        if disclosed_from is not measured:
            raise AssertionError(
                f"Expected the disclosures to be written from the incident as "
                f"measured, got [{disclosed_from}].")

        return True

    return assertion
