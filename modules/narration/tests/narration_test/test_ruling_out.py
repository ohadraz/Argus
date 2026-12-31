"""What a read of Argus's own rules out, and what rules nothing out.

Asked through `build_narration`, since it is seen in a finished line alone.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario
from core import new_id, parse_iso
from core.stored import NOT_RECORDED
from evidence_contract import (
    ChangeEvent,
    ChangeKind,
    FlagChange,
    RecordedPlacement,
    RolloutAccount,
    RolloutProgress,
)
from incident_events import (
    ChangesRetrieved,
    FlagChangesRetrieved,
    PlacementRecorded,
    RolloutRead,
    VerdictReached,
)
from mitigation_contract import Verdict
from narration.lines import NarrationLine
from narration.narrating import build_narration

from narration_test.framework.assertions import the_only
from narration_test.framework.builders import a_deploy, a_pod
from narration_test.framework.values import (
    AN_EARLIER_MINUTE,
    AN_EARLIER_REVISION,
    ANOTHER_POD,
    SOME_CARD,
    SOME_FLAG,
    SOME_MINUTE,
    SOME_ONSET,
    SOME_POD,
    SOME_REVISION,
    SOME_TIME_LONG_BEFORE_THE_ONSET,
)

# What a read rules out, said as the class of change it rules out: a write-up
# restating the read in its own words dropped "flag" from the class, and said a
# read that found the flag ruled out the flag.
NO_CHANGE_OF_ANY_KIND = "A deploy, release or flag change on the service"
NO_DEPLOY = "A deploy or release on the service"
NO_FLAG_CHANGE = "A flag change on the service"
NO_FLAG_CHANGE_BY_ANYONE_ELSE = "A flag change by anyone but Argus"
NO_ROLLOUT_UNDER_WAY = "A rollout still under way"
NO_RESTART = "A restart of the replicas"
RULES_OUT_NOTHING = ""

# A fleet a rollout reads, and how far along it the update had got where it
# had not finished.
SOME_FLEET_SIZE = 6
SOME_REPLICAS_UPDATED_PART_WAY = 2
# A moment past the onset's grace, where a replica started is one started after.
SOME_TIME_AFTER_THE_ONSET = SOME_ONSET + timedelta(minutes=3)


@pytest.mark.unit
@pytest.mark.parametrize(("kinds_read_back", "ruled_out"), [
    ((), NO_CHANGE_OF_ANY_KIND),
    ((ChangeKind.FLAG_TOGGLE,), NO_DEPLOY),
    ((ChangeKind.DEPLOY,), NO_FLAG_CHANGE),
    ((ChangeKind.DEPLOY, ChangeKind.FLAG_TOGGLE), RULES_OUT_NOTHING),
    ((ChangeKind.FLAG_AUDIENCE,), NO_DEPLOY),
    ((ChangeKind.DEPLOY, ChangeKind.FLAG_AUDIENCE), RULES_OUT_NOTHING),
    ((ChangeKind.FLAG_TOGGLE, ChangeKind.FLAG_AUDIENCE), NO_DEPLOY)
], ids=["none", "only-a-flag", "only-a-deploy", "both", "only-who-gets-a-flag",
        "a-deploy-and-who-gets-a-flag", "both-kinds-of-a-flag"])
def test_a_changes_read_rules_out_the_kinds_of_change_it_found_none_of(
        kinds_read_back: tuple[ChangeKind, ...], ruled_out: str) -> None:
    # A read that found the flag that caused the incident rules out a deploy,
    # and never the flag.
    some_read = ChangesRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        changes=[_a_change_of(kind) for kind in kinds_read_back]
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_rules_out(ruled_out))


@pytest.mark.unit
def test_a_flag_history_read_finding_none_over_its_window_rules_out_a_flag_change() -> None:
    some_read = FlagChangesRetrieved(incident_id=new_id(), changes=[],
                                     window_start=AN_EARLIER_MINUTE, window_end=SOME_MINUTE)

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_rules_out(NO_FLAG_CHANGE_BY_ANYONE_ELSE))


@pytest.mark.unit
def test_a_flag_history_read_that_found_a_change_rules_nothing_out() -> None:
    some_read = FlagChangesRetrieved(incident_id=new_id(), changes=[_a_flag_toggle()],
                                     window_start=AN_EARLIER_MINUTE, window_end=SOME_MINUTE)

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_rules_out(RULES_OUT_NOTHING))


@pytest.mark.unit
def test_a_flag_history_read_with_no_window_rules_nothing_out() -> None:
    # "Recent" has no span, and none over no span rules out no stretch of time.
    some_read = FlagChangesRetrieved(incident_id=new_id(), changes=[],
                                     window_start=NOT_RECORDED,
                                     window_end=NOT_RECORDED)

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_rules_out(RULES_OUT_NOTHING))


@pytest.mark.unit
@pytest.mark.parametrize(("updated", "ruled_out"), [
    (SOME_FLEET_SIZE, NO_ROLLOUT_UNDER_WAY),
    (SOME_REPLICAS_UPDATED_PART_WAY, RULES_OUT_NOTHING)
], ids=["converged", "split"])
def test_a_rollout_read_rules_out_a_rollout_under_way_only_where_it_finished(
        updated: int, ruled_out: str) -> None:
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                 replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=updated),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_rules_out(ruled_out))


@pytest.mark.unit
def test_a_rollout_with_replicas_not_available_yet_rules_no_rollout_out() -> None:
    # Every replica is on the new revision and one has yet to serve, which is how
    # the end of a rollout looks.
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                 replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=SOME_FLEET_SIZE,
                                 replicas_unavailable=1),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_rules_out(RULES_OUT_NOTHING))


@pytest.mark.unit
def test_a_change_the_platform_has_not_looked_at_rules_no_rollout_out() -> None:
    # Every count is met and is of before the change, which may be the rollout.
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                 replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=SOME_FLEET_SIZE,
                                 is_awaiting_the_platform=True),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_rules_out(RULES_OUT_NOTHING))


@pytest.mark.unit
@pytest.mark.parametrize(("started_at", "against_the_alarm", "ruled_out"), [
    (SOME_TIME_AFTER_THE_ONSET, False, NO_RESTART),
    (SOME_TIME_LONG_BEFORE_THE_ONSET, False, RULES_OUT_NOTHING),
    (SOME_TIME_AFTER_THE_ONSET, True, RULES_OUT_NOTHING)
], ids=["all-after-the-onset", "one-long-before-it", "against-the-alarm"])
def test_a_placement_rules_out_a_restart_only_where_every_replica_started_after_the_onset(
        started_at: datetime, *, against_the_alarm: bool, ruled_out: str) -> None:
    # Against the alarm, nothing dated the incident, so nothing started after it.
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(a_pod(SOME_POD, SOME_CARD, SOME_TIME_AFTER_THE_ONSET),
                  a_pod(ANOTHER_POD, SOME_CARD, started_at)),
            against_the_alarm=against_the_alarm
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(_the_only_line_rules_out(ruled_out))


@pytest.mark.unit
def test_a_placement_of_no_pods_rules_nothing_out() -> None:
    some_placement = PlacementRecorded(
        incident_id=new_id(), placement=RecordedPlacement(onset=SOME_ONSET, pods=())
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(_the_only_line_rules_out(RULES_OUT_NOTHING))


@pytest.mark.unit
def test_a_verdict_rules_nothing_out_even_refuted() -> None:
    # A revert judged refuted that never reached the service left its flag the
    # cause: a refutation is a finding about the attempt, not about the cause.
    some_verdict = VerdictReached(incident_id=new_id(), hypothesis_id=new_id(),
                                  outcome=Verdict.REFUTED, subject=SOME_FLAG,
                                  candidate_number=None,
                                  action_type=NOT_RECORDED,
                                  performed=True)

    Scenario() \
        .given(some_verdict) \
        .when(lambda: build_narration([some_verdict])) \
        .then(_the_only_line_rules_out(RULES_OUT_NOTHING))


def _a_change_of(kind: ChangeKind) -> ChangeEvent:
    """A change of one kind, of a revision and with a summary nothing here
    reads."""
    return ChangeEvent(kind=kind, occurred_at=parse_iso(SOME_MINUTE), reference=SOME_REVISION,
                       summary="dont care")


def _a_flag_toggle() -> FlagChange:
    """A flag switched on by somebody nothing here reads."""
    return FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(SOME_MINUTE),
                      actor="dont-care-who")


def _the_only_line_rules_out(expected: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        ruled_out = the_only(narration).rules_out

        if ruled_out != expected:
            raise AssertionError(
                f"Expected the line to rule out [{expected}], and it ruled out [{ruled_out}].")

        return True

    return assertion
