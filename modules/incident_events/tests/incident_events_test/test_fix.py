"""What Code-Fix's event says of the fix it looked for, however that turned out."""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import new_id
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import FixAttempted, IncidentEvent

from incident_events_test.framework.assertions import it_belongs_to, it_reports


@pytest.mark.unit
def test_the_fix_argus_looked_for_is_said_however_it_turned_out() -> None:
    # Code-Fix is the one step whose whole outcome is invisible in the status:
    # a mitigated incident is mitigated whether a fix was proposed, was not
    # warranted, or could not be proposed at all. Nothing else in the log
    # distinguishes those, so without this event "Argus looked at the code and
    # found nothing" and "Argus could not reach the repository" reach a reader
    # looking identical - and one of them is somebody's to go and fix.
    #
    # The outcome travels as the value rather than as a sentence, for the
    # reason a verdict does: three answers this system already names, and a
    # reader matching on prose is a reader who will one day match none of them.
    some_incident_id = new_id()
    the_proposal = OpenedPullRequest(number=7, url="https://example.invalid/pull/7",
                                     branch="argus/fix-abc")

    Scenario() \
        .given(some_incident_id) \
        .when(
            lambda: FixAttempted(incident_id=some_incident_id,
                                 outcome=FixOutcome.PROPOSED,
                                 pull_request=the_proposal,
                                 detail="dont care what it said")
        ) \
        .then(
            all_of(
                it_belongs_to(some_incident_id),
                it_reports(FixOutcome.PROPOSED),
                _it_carries_the_proposal(the_proposal)
            )
        )


@pytest.mark.unit
def test_a_fix_that_was_not_possible_is_not_a_fix_that_was_not_warranted() -> None:
    # Two outcomes with no pull request between them, and they mean opposite
    # things: one is a verdict on the code, the other is a repository somebody
    # can go and repair before asking again. A reader told only that there is
    # no proposal cannot tell which happened.
    Scenario() \
        .given(some_incident_id := new_id()) \
        .when(
            lambda: FixAttempted(incident_id=some_incident_id,
                                 outcome=FixOutcome.NOT_POSSIBLE,
                                 pull_request=None,
                                 detail="the repository refused the branch")
        ) \
        .then(
            all_of(
                it_reports(FixOutcome.NOT_POSSIBLE),
                _it_carries_the_proposal(None)
            )
        )


def _it_carries_the_proposal(
    proposal: OpenedPullRequest | None
) -> Assertion[IncidentEvent]:
    """The address a person goes to, or nothing where there is nowhere to go."""
    def assertion(event: IncidentEvent) -> bool:
        carried = getattr(event, "pull_request", None)
        if carried != proposal:
            raise AssertionError(
                f"Expected the attempt to carry [{proposal}], got [{carried}]."
            )

        return True

    return assertion
