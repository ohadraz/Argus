"""The worker's root gives a put-back the wait it gives the change itself: the same delay
for a flag, the same reader of a rollout, and as long at most."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import cast
from unittest.mock import create_autospec

import pytest
from agent_runtime import ModelProvider
from apps.worker.assembling import Models, Vendors, against
from argus_testkit import Scenario, as_handed, the_answer_was
from core import Holding
from core.replay import Recorder, Replay
from evidence_contract import RolloutProgress
from mitigation import Arrival, Attempts, MitigationSettings
from mitigation_contract import DeploymentRef, DeploymentRollbackUndo, FlagUndo
from orchestrator import Collaborators
from read_mcp_client import ReadTier
from write_mcp_client import WriteTier

from apps_test.framework.assembling import (
    a_configuration,
    a_tier_refusing_every_question,
    connections_that_must_not_be_opened,
)

# Longer than a case runs, and shorter than a change is waited for.
A_FLAG_TAKES = timedelta(minutes=2)
A_CHANGE_IS_WAITED_FOR = timedelta(minutes=7)


@pytest.mark.unit
def test_a_flag_put_back_waits_as_long_as_the_deployment_says_a_flag_takes() -> None:
    a_flag_put_back = FlagUndo(flag="kuki-flag", was_enabled=True)

    Scenario() \
        .given(attempts := _the_attempts_of(_a_worker_over(_a_read_tier()))) \
        .when(lambda: attempts.put_back_arrivals(a_flag_put_back,
                                                 replay=_receipts_nobody_reads())()) \
        .then(the_answer_was(Arrival.STILL_ARRIVING))


@pytest.mark.unit
def test_a_rollback_put_back_is_looked_for_on_the_read_tier() -> None:
    a_rollback_put_back = DeploymentRollbackUndo(
        application="io-shop", was_on=DeploymentRef(id="7", revision="b2"),
        rolled_back_to=DeploymentRef(id="6", revision="a1"), was_reconciling_itself=True
    )

    Scenario() \
        .given(attempts := _the_attempts_of(_a_worker_over(_a_read_tier()))) \
        .when(lambda: attempts.put_back_arrivals(a_rollback_put_back,
                                                 replay=_receipts_nobody_reads())()) \
        .then(the_answer_was(Arrival.ARRIVED))


@pytest.mark.unit
def test_a_put_back_is_waited_for_as_long_as_a_change_is() -> None:
    Scenario() \
        .given(collaborators := _a_worker_over(_a_read_tier())) \
        .when(lambda: _the_attempts_of(collaborators).put_back_waited_for) \
        .then(the_answer_was(A_CHANGE_IS_WAITED_FOR))


def _a_worker_over(read: ReadTier) -> Collaborators:
    write: WriteTier = a_tier_refusing_every_question(WriteTier)
    settings = replace(a_configuration(), mitigation=as_handed(MitigationSettings)(
        mitigation_flag_in_force_after_seconds=A_FLAG_TAKES.total_seconds(),
        mitigation_verification_timeout_seconds=A_CHANGE_IS_WAITED_FOR.total_seconds()
    ))

    return against(connections_that_must_not_be_opened(), read, write, None, Holding(),
                   settings=settings, vendors=Vendors.read(as_handed),
                   models=Models(agents=create_autospec(ModelProvider, instance=True),
                                 grounding_judge=create_autospec(ModelProvider, instance=True)))


def _a_read_tier() -> ReadTier:
    """The read tier, answering how a rollout stands and nothing else."""
    read = a_tier_refusing_every_question(ReadTier)
    read.get_rollout_progress.side_effect = None
    read.get_rollout_progress.return_value = RolloutProgress(
        replicas_wanted=3, replicas_serving=3, replicas_updated=3
    )

    return cast(ReadTier, read)


def _the_attempts_of(collaborators: Collaborators) -> Attempts:
    return cast(Attempts, collaborators.mitigation.attempts)


def _receipts_nobody_reads() -> Replay:
    return Replay("some-incident", create_autospec(Recorder, instance=True))
