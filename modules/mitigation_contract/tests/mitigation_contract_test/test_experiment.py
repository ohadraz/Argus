"""Which experiment an action is, for asking whether an earlier incident ran it.

Two kinds have an identity that does not say. Every rollback of a service is one pair of kind
and subject, and two of them take two revisions away; every revert of a flag is one pair, and
one switches it off where another switches it on. So most cases here are about where the
revision and the direction are read from, and about the action nobody knows them of, which is
no experiment that anything can be compared with.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import pytest
from argus_testkit import Scenario, an_error_was_raised, attempting, the_answer_was
from core import new_id
from evidence_contract import ChangeEvent, ChangeKind
from mitigation_contract import (
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    ActionIdentity,
    ActionType,
    Circumstances,
    DeploymentRef,
    DeploymentRollbackUndo,
    Experiment,
    FlagUndo,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    TakenAction,
    UndoDescriptor,
    Verdict,
    WhatWasTried,
    the_experiment_of,
    the_experiment_recorded,
)

SOME_SERVICE = "io-shop"
SOME_FLAG = "new-checkout-flow"
SOME_REVISION = "a" * 40
AN_OLDER_REVISION = "b" * 40

ROLLING_THE_SERVICE_BACK = ActionIdentity(action_type=ROLL_BACK_DEPLOYMENT, subject=SOME_SERVICE)
REVERTING_THE_FLAG = ActionIdentity(action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG)
RESTARTING_THE_SERVICE = ActionIdentity(action_type=RESTART_SERVICE, subject=SOME_SERVICE)

DONT_CARE_MOMENT = datetime(2026, 8, 30, 10, 14, tzinfo=UTC)


@pytest.mark.unit
def test_a_rollback_would_take_away_the_newest_revision_deployed() -> None:
    # Oldest first, as the history is read: the platform goes back from the last of them.
    Scenario() \
        .given(
            circumstances := _with_deployed(_a_deploy_of(AN_OLDER_REVISION),
                                            _a_deploy_of(SOME_REVISION))
        ) \
        .when(lambda: the_experiment_of(RollBackDeployment(service=SOME_SERVICE),
                                        circumstances)) \
        .then(the_answer_was(Experiment(ROLLING_THE_SERVICE_BACK, took_away=SOME_REVISION)))


@pytest.mark.unit
@pytest.mark.parametrize("deployments", [[], None], ids=["none deployed", "not read"])
def test_a_rollback_with_no_deployment_read_is_no_experiment(
    deployments: Sequence[ChangeEvent] | None
) -> None:
    # Nobody can say which revision it would take away, so it is none that was tried before.
    Scenario() \
        .given(
            circumstances := Circumstances(service=SOME_SERVICE, flag_changes=[],
                                           deployments=deployments)
        ) \
        .when(lambda: the_experiment_of(RollBackDeployment(service=SOME_SERVICE),
                                        circumstances)) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize("switches_on", [True, False], ids=["switches on", "switches off"])
def test_a_flag_s_revert_is_the_way_it_would_switch_the_flag(*, switches_on: bool) -> None:
    # Whatever was deployed, which it does not touch.
    Scenario() \
        .given(
            circumstances := _with_deployed(_a_deploy_of(SOME_REVISION)),
            the_revert := RevertFeatureFlag(
                flag=SOME_FLAG, enabled=switches_on, service=SOME_SERVICE,
                undo_descriptor=FlagUndo(flag=SOME_FLAG, was_enabled=not switches_on)
            )
        ) \
        .when(lambda: the_experiment_of(the_revert, circumstances)) \
        .then(the_answer_was(Experiment(REVERTING_THE_FLAG, switched_on=switches_on)))


@pytest.mark.unit
def test_any_other_action_is_its_kind_and_its_subject() -> None:
    # Whatever was deployed, which it does not touch.
    Scenario() \
        .given(circumstances := _with_deployed(_a_deploy_of(SOME_REVISION))) \
        .when(lambda: the_experiment_of(RestartService(service=SOME_SERVICE), circumstances)) \
        .then(the_answer_was(Experiment(RESTARTING_THE_SERVICE)))


@pytest.mark.unit
def test_a_rollback_on_record_took_away_the_revision_it_found_running() -> None:
    Scenario() \
        .given(a_row := _a_row(ROLL_BACK_DEPLOYMENT, SOME_SERVICE, _a_rollback_s_record())) \
        .when(lambda: the_experiment_recorded(a_row)) \
        .then(the_answer_was(Experiment(ROLLING_THE_SERVICE_BACK, took_away=SOME_REVISION)))


@pytest.mark.unit
def test_a_rollback_whose_record_is_missing_is_no_experiment() -> None:
    Scenario() \
        .given(a_row := _a_row(ROLL_BACK_DEPLOYMENT, SOME_SERVICE, None)) \
        .when(lambda: the_experiment_recorded(a_row)) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize("was_enabled", [True, False], ids=["found on", "found off"])
def test_a_flag_on_record_was_switched_from_where_it_was_found(*, was_enabled: bool) -> None:
    Scenario() \
        .given(
            a_row := _a_row(REVERT_FEATURE_FLAG, SOME_FLAG,
                            FlagUndo(flag=SOME_FLAG, was_enabled=was_enabled))
        ) \
        .when(lambda: the_experiment_recorded(a_row)) \
        .then(the_answer_was(Experiment(REVERTING_THE_FLAG, switched_on=not was_enabled)))


@pytest.mark.unit
def test_a_flag_whose_record_is_missing_is_no_experiment() -> None:
    Scenario() \
        .given(a_row := _a_row(REVERT_FEATURE_FLAG, SOME_FLAG, None)) \
        .when(lambda: the_experiment_recorded(a_row)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_restart_on_record_is_its_kind_and_its_subject() -> None:
    Scenario() \
        .given(a_row := _a_row(RESTART_SERVICE, SOME_SERVICE, None)) \
        .when(lambda: the_experiment_recorded(a_row)) \
        .then(the_answer_was(Experiment(RESTARTING_THE_SERVICE)))


@pytest.mark.unit
@pytest.mark.parametrize("unreadable", [
    {"type": "adjust-the-thermostat"}, {"subject": None}
], ids=["a kind this version has not", "no subject"])
def test_a_row_with_no_identity_is_no_experiment(unreadable: dict[str, str | None]) -> None:
    Scenario() \
        .given(
            a_row := _a_row(REVERT_FEATURE_FLAG, SOME_FLAG, None).model_copy(update=unreadable)
        ) \
        .when(lambda: the_experiment_recorded(a_row)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_rollback_remembered_with_its_revision_is_an_experiment() -> None:
    Scenario() \
        .given(
            remembered := WhatWasTried(identity=ROLLING_THE_SERVICE_BACK,
                                       verdict=Verdict.REFUTED, took_away=SOME_REVISION)
        ) \
        .when(lambda: remembered.experiment) \
        .then(the_answer_was(Experiment(ROLLING_THE_SERVICE_BACK, took_away=SOME_REVISION)))


@pytest.mark.unit
def test_a_rollback_remembered_before_its_revision_was_is_no_experiment() -> None:
    # What an incident filed by an older release says of one: that it was rolled back, and
    # not from what. Another of the same kind is no more known to be the same.
    Scenario() \
        .given(
            stored := {"identity": {"action_type": ROLL_BACK_DEPLOYMENT,
                                    "subject": SOME_SERVICE},
                       "verdict": Verdict.REFUTED.value}
        ) \
        .when(lambda: WhatWasTried.model_validate(stored).experiment) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize("switched_on", [True, False], ids=["switched on", "switched off"])
def test_a_flag_remembered_with_its_direction_is_an_experiment(*, switched_on: bool) -> None:
    Scenario() \
        .given(
            remembered := WhatWasTried(identity=REVERTING_THE_FLAG, verdict=Verdict.REFUTED,
                                       switched_on=switched_on)
        ) \
        .when(lambda: remembered.experiment) \
        .then(the_answer_was(Experiment(REVERTING_THE_FLAG, switched_on=switched_on)))


@pytest.mark.unit
def test_a_flag_remembered_before_its_direction_was_is_no_experiment() -> None:
    # What an incident filed by an older release says of one: that it was reverted, and not
    # which way. Switching it on is no more known to be the same than switching it off.
    Scenario() \
        .given(
            stored := {"identity": {"action_type": REVERT_FEATURE_FLAG, "subject": SOME_FLAG},
                       "verdict": Verdict.REFUTED.value}
        ) \
        .when(lambda: WhatWasTried.model_validate(stored).experiment) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_flag_switched_no_known_way_cannot_be_made_an_experiment() -> None:
    # Two of them would be equal, and one may have switched the flag on and the other off.
    Scenario() \
        .when(attempting(lambda: Experiment(REVERTING_THE_FLAG))) \
        .then(an_error_was_raised(ValueError))


@pytest.mark.unit
@pytest.mark.parametrize("no_revision", [None, ""], ids=["absent", "empty"])
def test_a_rollback_of_no_known_revision_cannot_be_made_an_experiment(
    no_revision: str | None
) -> None:
    # Two of them would be equal, and nobody knows that they are the same.
    Scenario() \
        .when(attempting(lambda: Experiment(ROLLING_THE_SERVICE_BACK, took_away=no_revision))) \
        .then(an_error_was_raised(ValueError))


def _with_deployed(*deployments: ChangeEvent) -> Circumstances:
    return Circumstances(service=SOME_SERVICE, flag_changes=[], deployments=deployments)


def _a_deploy_of(revision: str) -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=DONT_CARE_MOMENT,
                       reference=revision, summary="dont care")


def _a_rollback_s_record() -> DeploymentRollbackUndo:
    """A rollback that found `SOME_REVISION` running and went back to the one before."""
    return DeploymentRollbackUndo(service=SOME_SERVICE,
                                  was_on=DeploymentRef(id="7", revision=SOME_REVISION),
                                  was_reconciling_itself=True,
                                  rolled_back_to=DeploymentRef(id="6",
                                                               revision=AN_OLDER_REVISION),
                                  deployed_as=None)


def _a_row(action_type: ActionType,
           subject: str,
           undo_descriptor: UndoDescriptor | None) -> TakenAction:
    return TakenAction(id=new_id(),
                       incident_id=new_id(),
                       hypothesis_id=new_id(),
                       type=action_type,
                       subject=subject,
                       has_a_way_back=True,
                       undo_descriptor=undo_descriptor,
                       outcome=Verdict.REFUTED,
                       taken_at=DONT_CARE_MOMENT)
