"""What a cross-module suite builds an `Investigator` from, and asks it with,
when the evidence is not the subject.

Three suites drive a real investigation to watch something *around* it - what it
recorded, what it was charged, how the model behaved - and each needs evidence
good enough that the walk does not stop before it starts. An incident with no
departure escalates at retrieval, before a model is ever called, and a test
watching the replay log would then pass on an empty log for the wrong reason.

So these are deliberately dull: one clear onset, one log line, no changes. What
they are *not* is a fixture for tests about retrieval itself, which state their
own evidence and mean something by it.

`the_configured_thresholds` is here rather than stated as numbers because every
one of these suites asks about the same deployment the worker walks. A suite
that named its own thresholds would be testing an algorithm nobody runs.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import TypedDict, Unpack
from unittest.mock import create_autospec

from agent_runtime import Budget, ToolDefinition, conversations_through
from anomaly import AnomalySettings, AnomalyThresholds
from conversation_contract import Leads
from core import parse_iso
from core.replay import Recorder
from core.still_wanted import StillWanted
from evidence_contract import (
    ChangeEvent,
    DatedEntry,
    DeploymentChanges,
    EvidenceWindows,
    LogsRead,
    MetricBucket,
    PodPlacement,
    RolloutAccount,
    ServiceDependency,
)
from incident_events import Publisher
from investigation_agent import (
    READ_TIER_HELD,
    EvidenceReads,
    InvestigationSettings,
    Investigator,
    Reading,
    a_budget_for,
)
from investigation_contract import EstablishedOnset
from llm_anthropic import AnthropicSettings
from mitigation_contract import Attempt

from tests.framework.models import the_configured_models
from tests.framework.read_tier import what_the_read_tier_offers

# The minute the departure lands in, and so the onset every one of these suites
# measures from. Named because two of them assert against it.
SOME_ONSET = "2026-08-29T22:15:00Z"

A_CALM_MINUTE = "2026-08-29T22:10:00Z"
A_STEADY_HEAP_BYTES = 440 * 1024**2
A_STEADY_START_TIME = 1_756_000_000.0
A_MINUTES_SAMPLE = 200
LONG_BEFORE_THE_ONSET = datetime(2026, 8, 26, 9, 0, tzinfo=UTC)


def an_investigator(recorder: Recorder,
                    budget_for: Callable[[InvestigationSettings], Budget] = a_budget_for
                    ) -> Investigator:
    """The Investigator over the evidence below, asking the configured model
    within the configured bounds, whose receipts go to `recorder` and whose
    account nobody reads."""
    return Investigator(
        settings=InvestigationSettings(),
        windows=EvidenceWindows(),
        model=AnthropicSettings().investigation_model,
        thresholds=the_configured_thresholds(),
        conversations=conversations_through(the_configured_models()),
        publisher=create_autospec(Publisher, instance=True),
        recorder=recorder,
        read_tier_tools=what_the_read_tier_offers_the_investigator,
        reads=EvidenceReads(
            metrics=metrics_that_show_an_onset,
            logs=logs_that_say_little,
            changes=no_changes,
            dependencies=no_dependencies,
            what_a_deployment_changed=no_deployment_was_read,
            rollout=no_rollout_was_read
        ),
        fetch_placements=pods_that_never_moved,
        budget_for=budget_for
    )


class _AskedWith(TypedDict):
    """What an investigation is asked with, beside the alert and the incident."""

    already_read: Sequence[Reading]
    already_refuted: Sequence[Attempt]
    still_wanted: StillWanted
    leads: Leads
    established_onset: EstablishedOnset | None
    earlier_candidates: int


class _Instead(TypedDict, total=False):
    """Any of `_AskedWith`, named by a suite that asks with it instead."""

    already_read: Sequence[Reading]
    already_refuted: Sequence[Attempt]
    still_wanted: StillWanted
    leads: Leads
    established_onset: EstablishedOnset | None
    earlier_candidates: int


def asked_with(**instead: Unpack[_Instead]) -> _AskedWith:
    """What a first round is asked with: nothing read or tried before it, no
    onset established, an incident still wanted, and a thread nobody wrote in. A
    suite names what it asks with instead."""
    built = _AskedWith(
        already_read=[],
        already_refuted=[],
        still_wanted=create_autospec(StillWanted, instance=True, return_value=True),
        leads=create_autospec(Leads, instance=True, return_value=[]),
        established_onset=None,
        earlier_candidates=0
    )
    built.update(instead)

    return built


def metrics_that_show_an_onset(*,
                               service: str,
                               alert_time: str | None,
                               rule: str | None) -> list[MetricBucket]:
    """Enough of a departure that the investigation does not stop at retrieval,
    whatever the service and the alert's time and rule - each named because the
    channel is asked for it by name.

    An incident with no metrics escalates before a model is ever called, which
    would make a test about what the walk recorded pass on an empty log.
    """
    return [
        MetricBucket(
            bucket_id=parse_iso(A_CALM_MINUTE),
            error_rate=0.01,
            p50_ms=40,
            p95_ms=120,
            p99_ms=200,
            request_volume=A_MINUTES_SAMPLE,
            memory_used_bytes=A_STEADY_HEAP_BYTES,
            process_start_time_seconds=A_STEADY_START_TIME,
            cpu_used_cores=0.77,
            cpu_limit_cores=3.0
        ),
        MetricBucket(
            bucket_id=parse_iso(SOME_ONSET),
            error_rate=0.31,
            p50_ms=60,
            p95_ms=900,
            p99_ms=1600,
            request_volume=A_MINUTES_SAMPLE,
            memory_used_bytes=A_STEADY_HEAP_BYTES,
            process_start_time_seconds=A_STEADY_START_TIME,
            cpu_used_cores=0.77,
            cpu_limit_cores=3.0
        )
    ]


def logs_that_say_little(*,
                         service: str,
                         window_start: str,
                         window_end: str,
                         containing: str | None) -> LogsRead:
    """One failure and no explanation - enough to read, not enough to conclude
    from, which is what keeps these suites off the model's judgement. Whatever
    the service, the window and the text, each named because the channel is asked
    for it by name. Served as the read tier serves it: a window wider than the
    ceiling, its end."""
    since, until = EvidenceWindows().the_log_window_served(parse_iso(window_start),
                                                           parse_iso(window_end))

    return LogsRead(
        since=since,
        until=until,
        entries=[DatedEntry(at=parse_iso(SOME_ONSET), text="ERROR io-shop: request failed")],
        remarks=[]
    )


def no_changes(dont_care_service: str,
               dont_care_start: str,
               dont_care_end: str) -> list[ChangeEvent]:
    """Nothing deployed and nothing toggled, so the third channel adds no
    evidence and cannot be what a walk concluded from."""
    return []


def no_dependencies(dont_care_service: str) -> list[ServiceDependency]:
    """A register that knows of nothing this service calls.

    Which is the honest arrangement for every case here: none of them stages a
    dependency, so a register volunteering one would put a suspect in front of
    the model that the scenario never staged.
    """
    return []


def no_deployment_was_read(dont_care_service: str,
                           dont_care_revision: str) -> DeploymentChanges:
    """A deployment channel that answers about nothing.

    Which is honest for every case here: none of them stages a deployment whose
    diff decides anything, and a channel volunteering a diff would put a change
    in front of the model that the scenario never made.
    """
    return DeploymentChanges()


def no_rollout_was_read(dont_care_service: str) -> RolloutAccount:
    """A rollout channel nobody could read.

    Unread rather than converged, which is the one answer this must never give
    by default: "the deployment converged" rules a failure mode out, and a
    stand-in volunteering it would hand the model a finding no case here staged.
    The channel answers with a value now, and no value says "unread" - so this
    refuses, as an unreachable platform does.
    """
    raise LookupError("no rollout was staged for this case")


def pods_that_never_moved(dont_care_service: str) -> list[PodPlacement]:
    """Every pod on one card, and every one started long before the onset.

    Where a service runs when nothing about where it runs moved - and not empty,
    which says the service runs on no pod at all. None of these cases stages a
    replica on another card, so a placement volunteering one would put a suspect
    in front of the model that the scenario never staged.
    """
    return [
        PodPlacement(
            pod=f"io-shop-{replica}",
            node=f"gpu-v100-{replica}",
            accelerator="Tesla-V100-SXM2-16GB",
            started_at=LONG_BEFORE_THE_ONSET
        )
        for replica in range(3)
    ]


def what_the_read_tier_offers_the_investigator(
    holds: Mapping[str, Collection[str]] = READ_TIER_HELD, /
) -> list[ToolDefinition]:
    """The reads `holds` names, as the read tier declares them - the three the
    Investigator holds unless said, which is what a real investigation offers its
    model beside its own."""
    return what_the_read_tier_offers(holds)


def the_configured_thresholds() -> AnomalyThresholds:
    """Where the algorithm draws its lines, read from this deployment.

    Narrowed from the same configuration the worker would, rather than stated:
    what is under test here is the run, not the arithmetic.
    """
    settings = AnomalySettings()

    return AnomalyThresholds(
        deviations_from_baseline=settings.anomaly_deviations_from_baseline,
        persistence_minutes=settings.anomaly_persistence_minutes,
        recovery_fraction_of_the_rise=settings.recovery_fraction_of_the_rise
    )
