"""Filing what an incident tried, and what happens when the filing fails.

Two collaborators, both injected - one that reads back what was done and one
that keeps the record - because what this node does is exactly to join them.
What a record says belongs to `incident_memory` and where it goes belongs to a
deployment; a test of this node that needed either would be testing something
else.

The failure case is the one that matters most here. Nothing downstream reads
what this node produces and this incident is over either way, so a filing that
fails has to cost the walk nothing at all - and has to say so, because silence
here is indistinguishable from an incident that had nothing worth filing.

Two kinds of failure are not the step's to swallow or to say. What a later try
of the run may get past is raised until the last try, since a filing said as
failed is never made again. And a filing refused because the run was lost is
another walk's incident: a newer claim walks it now.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from unittest.mock import create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
)
from core import RunLost
from core.models import Alert, IncidentStatus
from incident_events import IncidentEvent, Publisher
from incident_memory import RememberedIncident, what_it_looked_like
from mitigation_contract import REVERT_FEATURE_FLAG, TakenAction, Verdict
from orchestrator.walk.ports import ActionsTaken, RememberIncident
from orchestrator.walk.remembering import remembering_node
from orchestrator.walk.state import CandidateCursor, IncidentState
from postgres import StoreError, StoreUnavailable

from orchestrator_test.framework.builders import a_determined_hypothesis, an_incident_state

DONT_CARE_INCIDENT_ID = "e6e6e6e6-0000-4000-8000-000000000007"
DONT_CARE_HYPOTHESIS_ID = "e6e6e6e6-0000-4000-8000-000000000008"


@pytest.mark.unit
def test_what_was_tried_is_filed_against_the_incident() -> None:
    # The whole point of the node: a later incident asks what was changed here
    # and what each change turned out to be worth, and this is where that
    # answer is written down.
    the_flag_that_did_not_help = "new-checkout-flow"
    filed: Kept[RememberedIncident] = Kept()

    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action(the_flag_that_did_not_help, Verdict.REFUTED)
                ),
                remember=_a_filing_keeping(filed),
                publisher=create_autospec(Publisher, instance=True),
                last_try=_a_later_try_is_coming)
        ) \
        .then(
            all_of(
                _filed_one_record_for(filed, DONT_CARE_INCIDENT_ID),
                _filed_a_record_naming(filed, the_flag_that_did_not_help)
            )
        )


@pytest.mark.unit
def test_an_incident_is_filed_by_its_alert_s_words_and_the_cause_it_ended_on() -> None:
    # A later round searches by the same words, so whatever is left out of them
    # here is never found.
    the_cause = a_determined_hypothesis(DONT_CARE_INCIDENT_ID)
    filed: Kept[RememberedIncident] = Kept()

    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.MITIGATED).model_copy(
                update={"cursor": CandidateCursor(hypothesis=the_cause)}
            )
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action("dont-care-flag", Verdict.CONFIRMED)
                ),
                remember=_a_filing_keeping(filed),
                publisher=create_autospec(Publisher, instance=True),
                last_try=_a_later_try_is_coming)
        ) \
        .then(
            _it_was_filed_by(filed, what_it_looked_like(an_incident_that_is_over.alert,
                                                        the_cause))
        )


@pytest.mark.unit
def test_an_incident_with_nothing_judged_files_nothing() -> None:
    # Withdrawn mid-measurement, or escalated before anything could be done.
    # A record here would be findable by a later search with nothing to tell it
    # when found.
    filed: Kept[RememberedIncident] = Kept()

    Scenario() \
        .given(
            an_incident_that_measured_nothing := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_measured_nothing,
                actions_taken=_actions(
                    _an_action("new-checkout-flow", Verdict.STOPPED)
                ),
                remember=_a_filing_keeping(filed),
                publisher=create_autospec(Publisher, instance=True),
                last_try=_a_later_try_is_coming)
        ) \
        .then(_nothing_was_filed(filed))


@pytest.mark.unit
def test_an_incident_with_no_actions_at_all_files_nothing() -> None:
    # The escalation that never got as far as changing anything. There is
    # nothing here a later incident could use, and a record of the description
    # alone would rank against real ones while saying nothing.
    filed: Kept[RememberedIncident] = Kept()

    Scenario() \
        .given(
            an_incident_that_did_nothing := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_did_nothing,
                actions_taken=_actions(),
                remember=_a_filing_keeping(filed),
                publisher=create_autospec(Publisher, instance=True),
                last_try=_a_later_try_is_coming)
        ) \
        .then(_nothing_was_filed(filed))


@pytest.mark.unit
def test_a_filing_that_fails_does_not_stop_the_walk() -> None:
    # The incident is over and nothing downstream reads this. A node that let a
    # failed filing propagate would make a record of old incidents into the
    # reason this one ends without its write-up.
    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action("new-checkout-flow", Verdict.REFUTED)
                ),
                remember=_a_filing_that_fails(),
                publisher=create_autospec(Publisher, instance=True),
                last_try=_a_later_try_is_coming)
        ) \
        .then(_it_returned_without_raising())


@pytest.mark.unit
def test_a_filing_that_fails_is_said_on_the_timeline() -> None:
    # Silence would be indistinguishable from an incident that had nothing
    # worth filing, and the two call for different things from whoever reads
    # it: one is Argus working correctly, the other is Argus failing to file
    # what it tried.
    why_it_could_not_be_written = "value too long for the column"
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action("new-checkout-flow", Verdict.REFUTED)
                ),
                remember=_a_filing_that_fails(why_it_could_not_be_written),
                publisher=published.take,
                last_try=_a_later_try_is_coming)
        ) \
        .then(
            all_of(
                _an_event_of_kind_was_published(published, "remembering-failed"),
                _an_event_mentioning(published, why_it_could_not_be_written)
            )
        )


@pytest.mark.unit
def test_a_database_out_of_reach_is_raised_and_not_said_while_a_later_try_is_coming() -> None:
    # The database may answer in a minute, and the run is tried again from this
    # step. Said as a filing that failed, the walk would go on, the step would
    # never run again, and nothing would ever remember the incident.
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            attempting(lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action("new-checkout-flow", Verdict.REFUTED)
                ),
                remember=_a_filing_out_of_reach(),
                publisher=published.take,
                last_try=_a_later_try_is_coming))
        ) \
        .then(
            all_of(
                an_error_was_raised(StoreUnavailable),
                _nothing_was_published(published)
            )
        )


@pytest.mark.unit
def test_a_database_out_of_reach_on_the_last_try_is_said_as_a_filing_that_failed() -> None:
    # No later try is coming. Raised here, it would cost the incident its
    # write-up as well as its memory.
    what_the_database_said = "the server closed the connection"
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action("new-checkout-flow", Verdict.REFUTED)
                ),
                remember=_a_filing_out_of_reach(what_the_database_said),
                publisher=published.take,
                last_try=_no_later_try_is_coming)
        ) \
        .then(
            all_of(
                _it_returned_without_raising(),
                _an_event_of_kind_was_published(published, "remembering-failed"),
                _an_event_mentioning(published, what_the_database_said)
            )
        )


@pytest.mark.unit
def test_a_lost_run_is_raised_and_not_said_as_a_filing_that_failed() -> None:
    # The fence refused the row because a newer claim holds this run. That is
    # no bad day of the database's: the incident is another walk's now, and a
    # line saying its memory could not be filed would be said on that walk's
    # timeline, for it.
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            attempting(lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action("new-checkout-flow", Verdict.REFUTED)
                ),
                remember=_a_filing_told_the_run_was_lost(),
                publisher=published.take,
                last_try=_no_later_try_is_coming), even=RunLost)
        ) \
        .then(
            all_of(
                an_error_was_raised(RunLost),
                _nothing_was_published(published)
            )
        )


@pytest.mark.unit
def test_what_was_filed_is_said_on_the_timeline() -> None:
    # The account says what Argus did, and this is the last thing it does. A
    # record written with nothing saying so is a row whose absence, later,
    # nobody can account for.
    the_flag_that_did_not_help = "new-checkout-flow"
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action(the_flag_that_did_not_help, Verdict.REFUTED)
                ),
                remember=_a_filing_keeping(Kept()),
                publisher=published.take,
                last_try=_a_later_try_is_coming)
        ) \
        .then(
            all_of(
                _an_event_of_kind_was_published(published, "incident-remembered"),
                _an_event_mentioning(published, the_flag_that_did_not_help)
            )
        )


@pytest.mark.unit
def test_an_incident_that_filed_nothing_says_nothing() -> None:
    # No record and no line about there being no record. Nothing happened that
    # an account of the incident is missing without.
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            an_incident_that_did_nothing := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_did_nothing,
                actions_taken=_actions(),
                remember=_a_filing_keeping(Kept()),
                publisher=published.take,
                last_try=_a_later_try_is_coming)
        ) \
        .then(_nothing_was_published(published))


@pytest.mark.unit
def test_what_was_filed_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # The last thing the walk does before the write-up, and it moves no status,
    # so no line from the walk's narration says a record was written.
    the_actions_judged = [
        _an_action("new-checkout-flow", Verdict.REFUTED),
        _an_action("legacy-checkout-fallback", Verdict.REFUTED)
    ]

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(*the_actions_judged),
                remember=_a_filing_keeping(Kept()),
                publisher=create_autospec(Publisher, instance=True),
                last_try=_a_later_try_is_coming)
        ) \
        .then(
            one_record_was_logged(caplog, "orchestrator.walk.remembering", logging.INFO,
                                  "incident remembered",
                                  values={"attempts": len(the_actions_judged)})
        )


@pytest.mark.unit
def test_a_filing_that_fails_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Swallowed from the walk, so this line and the timeline's are all there is
    # of a filing somebody has to go and look into.
    Scenario() \
        .given(
            an_incident_that_is_over := _an_incident_in(IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: remembering_node(
                an_incident_that_is_over,
                actions_taken=_actions(
                    _an_action("new-checkout-flow", Verdict.REFUTED)
                ),
                remember=_a_filing_that_fails(),
                publisher=create_autospec(Publisher, instance=True),
                last_try=_a_later_try_is_coming)
        ) \
        .then(
            one_record_was_logged(caplog, "orchestrator.walk.remembering", logging.WARNING,
                                  "incident could not be remembered",
                                  failure=StoreError)
        )


def _a_later_try_is_coming() -> bool:
    """The answer to whether this is the run's last try, on any but the last."""
    return False


def _no_later_try_is_coming() -> bool:
    """The same answer, on the last."""
    return True


def _an_incident_in(status: IncidentStatus,
                    incident_id: str = DONT_CARE_INCIDENT_ID) -> IncidentState:
    return an_incident_state(Alert(service="io-shop", alert_name="HighErrorRate"), status,
                             incident_id=incident_id)


def _an_action(subject: str, verdict: Verdict) -> TakenAction:
    return TakenAction(
        id=DONT_CARE_INCIDENT_ID,
        incident_id=DONT_CARE_INCIDENT_ID,
        hypothesis_id=DONT_CARE_HYPOTHESIS_ID,
        type=REVERT_FEATURE_FLAG,
        subject=subject,
        has_a_way_back=True,
        undo_descriptor=None,
        outcome=verdict,
        taken_at=datetime(2026, 8, 30, 10, 14, tzinfo=UTC)
    )


def _actions(*taken: TakenAction) -> ActionsTaken:
    def actions_taken(dont_care_incident_id: str) -> list[TakenAction]:
        return list(taken)

    return actions_taken


def _a_filing_keeping(filed: Kept[RememberedIncident]) -> RememberIncident:
    def remember(record: RememberedIncident) -> None:
        filed.take(record)

    return remember


def _a_filing_that_fails(refusal: str = "dont care") -> RememberIncident:
    """A database that answers and will not take the row, now or later."""
    def remember(dont_care_record: RememberedIncident) -> None:
        raise StoreError(refusal, sqlstate=None)

    return remember


def _a_filing_out_of_reach(said: str = "dont care") -> RememberIncident:
    """A database that could not answer for now."""
    def remember(dont_care_record: RememberedIncident) -> None:
        raise StoreUnavailable(said, sqlstate=None)

    return remember


def _a_filing_told_the_run_was_lost() -> RememberIncident:
    def remember(dont_care_record: RememberedIncident) -> None:
        raise RunLost("a newer claim holds the run")

    return remember


def _filed_one_record_for(filed: Kept[RememberedIncident],
                          incident_id: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        recorded = filed.only()

        if recorded.incident_id != incident_id:
            raise AssertionError(
                f"Expected a record filed for [{incident_id}], "
                f"got [{recorded.incident_id}].")

        return True

    return assertion


def _filed_a_record_naming(filed: Kept[RememberedIncident],
                           subject: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        subjects = [attempt.identity.subject for attempt in filed.only().tried]

        if subject not in subjects:
            raise AssertionError(f"Expected [{subject}] among {subjects}")

        return True

    return assertion


def _it_was_filed_by(filed: Kept[RememberedIncident], description: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        described_as = filed.only().described_as

        if described_as != description:
            raise AssertionError(
                f"Expected the incident filed by [{description}], got [{described_as}]."
            )

        return True

    return assertion


def _nothing_was_filed(filed: Kept[RememberedIncident]) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if filed.taken:
            raise AssertionError(f"Expected nothing filed, got {filed.taken}")

        return True

    return assertion


def _it_returned_without_raising() -> Assertion[object]:
    def assertion(returned: object) -> bool:
        if returned is None:
            raise AssertionError("Expected the node to return a delta, got nothing.")

        return True

    return assertion


def _an_event_of_kind_was_published(published: Kept[IncidentEvent],
                                    kind: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        kinds = [event.kind for event in published.taken]

        if kind not in kinds:
            raise AssertionError(f"Expected an event of kind [{kind}] among {kinds}")

        return True

    return assertion


def _an_event_mentioning(published: Kept[IncidentEvent],
                         expected: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        said = [event.model_dump_json() for event in published.taken]

        if not any(expected in one for one in said):
            raise AssertionError(f"Expected [{expected}] among {said}")

        return True

    return assertion


def _nothing_was_published(published: Kept[IncidentEvent]) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if published.taken:
            raise AssertionError(f"Expected nothing published, got {published.taken}")

        return True

    return assertion
