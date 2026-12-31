"""A change its worker never answered for, put back by the next worker once the
incident is withdrawn.

Each part is pinned somewhere smaller: which rows are asked after in
`test_unwinding`, what each answer puts back in `test_unaccounted`, and what the
estate answers in each adapter's suite. What only this file can say is that they
are wired together: a claim read back from postgres, with nothing on it but its
plan, is asked after through the real write tier under the claim's own action,
and what the platform holds afterwards is what the answer called for. And what
each of those calls leaves behind: a row of the replay log, under the incident
whose run was held, filed by the client that made it.

The platform and the flag provider are their doubles, behind a write tier of
this file's own: the session's is pointed at neither.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory
from typing import Any, Final

import httpx2
import pytest
from argocd_double import (
    APPLICATION,
    MANIFESTS,
    RESOURCE,
    RESOURCE_ACTION,
    RESOURCE_TREE,
    ROLLBACK,
    Application,
    Container,
    Deployed,
    HeldByArgoCd,
    Pod,
    Source,
)
from argocd_double import serving as serving_a_platform
from argus_testkit import (
    Assertion,
    InTurn,
    Scenario,
    a_free_port,
    all_of,
    as_handed,
    calling,
)
from core import Fence, Holding, utc_now
from core.models import Alert
from core.replay import CallType, Receipts
from evidence_contract import AlertRuleStanding
from incident_events import ChangeUndone
from incident_record import calls_into, ended_by_a_person_via, incident_reads_over
from incident_record.repository import events, hypotheses, incidents, replay, runs, taken_actions
from investigation_contract import FailureMode, Hypothesis
from mcp_transport import WriteMcpEndpoint
from mitigation import undo_change, undo_unaccounted_change
from mitigation_contract import (
    FLAG_CHANGES,
    REVERT_FEATURE_FLAG,
    SCALE_OUT,
    SCALE_OUTS,
    ActionType,
    Claimed,
    OnAFlag,
    OnAService,
    Planned,
    Undone,
)
from orchestrator import (
    JoinedRules,
    RunSettings,
    Worker,
    taken_actions_from,
    undone_recorded_through,
    unwind_incident,
)
from postgres import DatabaseSettings, connect_from_env, open_pool
from serving_testkit import LOOPBACK, served
from unleash_double import HeldByUnleash
from unleash_double import serving as serving_a_provider
from write_mcp_client import WriteMcpWait, WriteTier, write_mcp

SOME_SERVICE: Final = "io-shop"
SOME_FLAG: Final = "monthly-spend-feature"
SOME_COUNT: Final = 3
SOME_REVISION: Final = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"

# The account both doubles record Argus's writes under, and the one the write
# tier is told to recognise as its own.
ARGUS: Final = "Argus"
SOME_ENVIRONMENT: Final = "production"

# Each double's clock, which stands still: every answer is dated by it, a plan's
# included, so a change made from a plan lands at the plan's own moment.
THE_ESTATE_S_TIME: Final = datetime(2026, 8, 20, 12, 5, tzinfo=UTC)
BEFORE_THE_INCIDENT: Final = THE_ESTATE_S_TIME - timedelta(hours=1)

# Automated sync as an operator declares it, and as a person switches it off.
SYNCING_ITSELF: Final = {"automated": {"selfHeal": True}}
SWITCHED_OFF: Final = {"spec": {"syncPolicy": {"automated": {"enabled": False}}}}

# Over before it begins, which is what lets the next worker take the run back.
A_LEASE_ALREADY_OVER: Final = timedelta(seconds=-1)
A_GENEROUS_LEASE_SECONDS: Final = 300.0

# A guard against a server that hangs and nothing tighter: one that fails to
# start is seen exiting, and said at once.
LONG_PAST_ANY_START_SECONDS: Final = 180.0
A_MOMENT_BETWEEN_KNOCKS_SECONDS: Final = 0.2
LONG_ENOUGH_TO_STOP_SECONDS: Final = 10.0

DONT_CARE_SOURCE: Final = Source(repo_url="https://github.com/dont-care/configs", path="dont-care")
DONT_CARE_TOKEN: Final = "*:*.dont-care-token"


@dataclass(frozen=True)
class _AWriteTierOfItsOwn:
    """A write tier running in front of a provider and a platform, each standing
    for whichever double the case in hand was given."""

    provider: InTurn
    platform: InTurn
    endpoint: WriteMcpEndpoint


@dataclass(frozen=True)
class _Estate:
    """What Argus changes, and the write tier it is reached through. `holding` is
    what the tier's client names its run and its action by."""

    provider: HeldByUnleash
    platform: HeldByArgoCd
    write: WriteTier
    holding: Holding

    @property
    def application(self) -> Application:
        return self.platform.application(SOME_SERVICE)


@pytest.fixture(scope="module")
def write_tier(postgres: None) -> Iterator[_AWriteTierOfItsOwn]:
    """One write tier for the file, after the database it refuses to start
    without."""
    with _a_running_write_tier() as running:
        yield running


@pytest.fixture
def estate(write_tier: _AWriteTierOfItsOwn) -> Iterator[_Estate]:
    """An estate no other case has touched, and new doubles behind the tier once
    the case ends."""
    provider, platform = _a_provider(), _a_platform()
    write_tier.provider.stand_for(serving_a_provider(provider))
    write_tier.platform.stand_for(serving_a_platform(platform))
    holding = Holding()

    try:
        with write_mcp(write_tier.endpoint,
                       answered_within=as_handed(WriteMcpWait)().write_mcp_answered_within_seconds,
                       holding=holding,
                       receipts=Receipts(holding.current_incident,
                                         calls_into(connect_from_env))) as write:
            yield _Estate(provider=provider, platform=platform, write=write, holding=holding)
    finally:
        write_tier.provider.stand_for(serving_a_provider(_a_provider()))
        write_tier.platform.stand_for(serving_a_platform(_a_platform()))


@pytest.mark.component
def test_a_scale_out_that_landed_unanswered_is_put_back_with_the_sync_it_stopped(
    estate: _Estate
) -> None:
    Scenario() \
        .given(
            incident_id := _a_withdrawn_incident_whose_worker_went(
                estate, SCALE_OUT, SOME_SERVICE,
                plans=lambda: estate.write.plan(SCALE_OUTS,
                                                OnAService(service=SOME_SERVICE)),
                before_it_went=lambda planned: estate.write.make(SCALE_OUTS, planned)
            ),
            calling(lambda: _argus_s_scale_out_stands(estate))
        ) \
        .when(lambda: _the_next_worker_takes_a_run(estate)) \
        .then(all_of(
            _a_run_was_taken(),
            _the_count_is(estate, SOME_COUNT),
            _it_syncs_itself(estate, expected=True),
            _the_row_and_the_account_say(
                incident_id, SOME_SERVICE, Undone.RESTORED,
                f"was put back to [{SOME_COUNT}] replicas, and its automated sync was restored"
            )
        ))


@pytest.mark.component
def test_every_call_that_made_and_put_back_a_change_is_in_the_log_once(estate: _Estate) -> None:
    # Two runs of one incident, by two workers: what the first asked before it
    # went, and what the next asked and did. No caller files any of them, so a
    # client built filing nowhere would leave none, and say nothing.
    Scenario() \
        .given(
            incident_id := _a_withdrawn_incident_whose_worker_went(
                estate, SCALE_OUT, SOME_SERVICE,
                plans=lambda: estate.write.plan(SCALE_OUTS,
                                                OnAService(service=SOME_SERVICE)),
                before_it_went=lambda planned: estate.write.make(SCALE_OUTS, planned)
            )
        ) \
        .when(lambda: _the_next_worker_takes_a_run(estate)) \
        .then(
            _the_calls_in_the_log_are(incident_id, [
                SCALE_OUTS.plan.name, SCALE_OUTS.make.name,
                SCALE_OUTS.was_made.name, SCALE_OUTS.put_back.name
            ])
        )


@pytest.mark.component
def test_a_sync_a_person_switched_off_is_left_off_where_the_scale_out_never_landed(
    estate: _Estate
) -> None:
    Scenario() \
        .given(
            incident_id := _a_withdrawn_incident_whose_worker_went(
                estate, SCALE_OUT, SOME_SERVICE,
                plans=lambda: estate.write.plan(SCALE_OUTS,
                                                OnAService(service=SOME_SERVICE)),
                before_it_went=_nothing_was_written
            ),
            # Since the plan, which found the application syncing itself.
            calling(lambda: estate.application.patch(SWITCHED_OFF))
        ) \
        .when(lambda: _the_next_worker_takes_a_run(estate)) \
        .then(all_of(
            _a_run_was_taken(),
            _nothing_was_asked_of_the_platform(estate),
            _the_count_is(estate, SOME_COUNT),
            _it_syncs_itself(estate, expected=False),
            _the_row_and_the_account_say(
                incident_id, SOME_SERVICE, Undone.LEFT_AS_FOUND, "was left as found"
            )
        ))


@pytest.mark.component
def test_a_flag_switched_off_unanswered_is_switched_back_on(estate: _Estate) -> None:
    Scenario() \
        .given(
            incident_id := _a_withdrawn_incident_whose_worker_went(
                estate, REVERT_FEATURE_FLAG, SOME_FLAG,
                plans=lambda: estate.write.plan(FLAG_CHANGES,
                                                OnAFlag(flag=SOME_FLAG, service=SOME_SERVICE,
                                                        enabled=False)),
                before_it_went=lambda planned: estate.write.make(FLAG_CHANGES, planned)
            ),
            calling(lambda: _argus_s_switch_stands(estate))
        ) \
        .when(lambda: _the_next_worker_takes_a_run(estate)) \
        .then(all_of(
            _a_run_was_taken(),
            _the_flag_is(estate, expected=True),
            _the_row_and_the_account_say(
                incident_id, SOME_FLAG, Undone.RESTORED, "was put back ON"
            )
        ))


def _a_withdrawn_incident_whose_worker_went(estate: _Estate,
                                            action_type: ActionType,
                                            subject: str,
                                            *,
                                            plans: Callable[[], Planned[Any]],
                                            before_it_went: Callable[[Planned[Any]], object]
                                            ) -> str:
    """An incident withdrawn after its worker claimed a change and went, having
    written nothing down since: whatever it did to the estate is
    `before_it_went`'s, and the row holds the plan alone."""
    with connect_from_env() as conn:
        incident_id = incidents.create(
            conn, Alert(service=SOME_SERVICE, alert_name="HighErrorRate"), at=utc_now()
        )
        candidate = Hypothesis(incident_id=incident_id, summary="dont care",
                               failure_mode=FailureMode.FEATURE_FLAG_TOGGLE, confidence=0.9,
                               supporting_evidence=[], subject=subject)
        hypotheses.record(conn, candidate)
        runs.enqueue(conn, incident_id)
        run = runs.claim(conn, "worker-that-went", A_LEASE_ALREADY_OVER)
        assert run is not None

    with estate.holding.of(Fence(run_id=run.id, epoch=run.epoch), incident_id=incident_id):
        planned = plans()

        with connect_from_env() as conn:
            claimed = taken_actions.claim(conn, incident_id, candidate.id, action_type,
                                          subject, utc_now(), subject_of=None,
                                          planned=planned)
            assert isinstance(claimed, Claimed)

        with estate.holding.acting_for(claimed.action_id):
            before_it_went(planned)

    with connect_from_env() as conn:
        if not incidents.withdraw(conn, incident_id, at=utc_now()):
            raise AssertionError(
                f"Expected incident [{incident_id}] to be withdrawn, and it was already over."
            )

    return incident_id


def _nothing_was_written(dont_care_planned: Planned[Any]) -> None:
    """A worker that went between its claim and its first write."""


def _argus_s_scale_out_stands(estate: _Estate) -> None:
    """That the case is about a change that landed: without it, an estate nobody
    touched would pass for one put back."""
    replicas, syncs_itself = estate.application.replicas, estate.application.syncs_itself

    if replicas <= SOME_COUNT or syncs_itself:
        raise AssertionError(
            f"Expected Argus's scale-out to stand before the next worker looks, more than "
            f"[{SOME_COUNT}] replicas asked for and no syncing by itself, got [{replicas}] "
            f"replicas and syncing by itself [{syncs_itself}]."
        )


def _argus_s_switch_stands(estate: _Estate) -> None:
    """That the flag is off before the next worker looks, for the same reason."""
    state = estate.provider.state_of(SOME_FLAG)

    if state is not False:
        raise AssertionError(
            f"Expected flag [{SOME_FLAG}] to be off before the next worker looks, got [{state}]."
        )


def _the_next_worker_takes_a_run(estate: _Estate) -> bool:
    """The worker as its root wires it, asked once: whether it found a run."""
    with open_pool(DatabaseSettings(), holding=estate.holding) as pool:
        connections = pool.connection
        next_worker = Worker(
            connections=connections,
            walk=_no_walk,
            unwind=lambda incident_id: unwind_incident(
                incident_id,
                undo=lambda descriptor, /: undo_change(descriptor, putting_back=estate.write),
                undo_unaccounted=lambda planned, kept, /: undo_unaccounted_change(
                    planned, kept, writes=estate.write, putting_back=estate.write
                ),
                taken_actions_of=taken_actions_from(connections),
                record_undone=undone_recorded_through(connections),
                acting_for=estate.holding.acting_for
            ),
            ended_by_a_person=ended_by_a_person_via(connections),
            ask_after=JoinedRules(reads=incident_reads_over(connections),
                                  read_rule=_a_rule_nobody_joined_by, reporting_lag_minutes=0),
            holding=estate.holding,
            settings=as_handed(RunSettings)(run_lease_seconds=A_GENEROUS_LEASE_SECONDS)
        )

        return next_worker.take_a_run()


def _a_rule_nobody_joined_by(rule: str, *, service: str) -> AlertRuleStanding:
    raise AssertionError(f"Expected no rule asked, since none joined the incident, got [{rule}] "
                         f"asked about [{service}].")


def _no_walk(incident_id: str) -> None:
    raise AssertionError(
        f"Expected incident [{incident_id}], withdrawn before the worker took it, to be "
        f"unwound and not walked."
    )


def _a_run_was_taken() -> Assertion[object]:
    def assertion(found: object) -> bool:
        if found is not True:
            raise AssertionError(
                f"Expected the next worker to say it found a run, got [{found}]."
            )

        return True

    return assertion


def _the_count_is(estate: _Estate, expected: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if estate.application.replicas != expected:
            raise AssertionError(
                f"Expected the application to ask for [{expected}] replicas, got "
                f"[{estate.application.replicas}]."
            )

        return True

    return assertion


def _it_syncs_itself(estate: _Estate, *, expected: bool) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if estate.application.syncs_itself is not expected:
            raise AssertionError(
                f"Expected whether the application syncs itself to be [{expected}], got "
                f"[{estate.application.syncs_itself}] under the policy "
                f"{estate.application.sync_policy}."
            )

        return True

    return assertion


def _nothing_was_asked_of_the_platform(estate: _Estate) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if estate.platform.writes:
            raise AssertionError(
                f"Expected the platform to be read and never written to, got "
                f"{estate.platform.writes}."
            )

        return True

    return assertion


def _the_flag_is(estate: _Estate, *, expected: bool) -> Assertion[object]:
    def assertion(_: object) -> bool:
        found = estate.provider.state_of(SOME_FLAG)

        if found is not expected:
            raise AssertionError(
                f"Expected whether flag [{SOME_FLAG}] is on to be [{expected}], got [{found}]."
            )

        return True

    return assertion


def _the_row_and_the_account_say(incident_id: str,
                                 subject: str,
                                 outcome: Undone,
                                 in_words: str) -> Assertion[object]:
    """The one row settled as `outcome`, and the account told once, in words that
    hold `in_words`."""
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            settled = [row.undone for row in taken_actions.get_by_incident(conn, incident_id)]
            told = [event for event in events.get_by_incident(conn, incident_id)
                    if isinstance(event, ChangeUndone)]

        if settled != [outcome]:
            raise AssertionError(
                f"Expected the incident's one change settled as [{outcome}], got {settled}."
            )

        if [(event.subject, event.outcome) for event in told] != [(subject, outcome)] \
                or in_words not in told[0].detail:
            raise AssertionError(
                f"Expected the account to say once that [{subject}] {in_words!r}, as "
                f"[{outcome}], got {told}."
            )

        return True

    return assertion


def _the_calls_in_the_log_are(incident_id: str, expected: list[str]) -> Assertion[object]:
    """The incident's calls to the tier in the replay log, by the tools asked, in
    the order they were answered."""
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            asked = [entry.target for entry in replay.get_by_incident(conn, incident_id)
                     if entry.call_type is CallType.MCP]

        if asked != expected:
            raise AssertionError(
                f"Expected incident [{incident_id}] to have {expected} in the replay log, "
                f"each once, got {asked}."
            )

        return True

    return assertion


def _a_provider() -> HeldByUnleash:
    """A provider holding one flag, switched on, and evaluating without its lag:
    the write tier is a process of its own, so its wait between looks would be
    real time."""
    provider = HeldByUnleash(environment=SOME_ENVIRONMENT, signed_in_as=ARGUS,
                             now=THE_ESTATE_S_TIME, evaluation_lags=False)
    provider.hold(SOME_FLAG, enabled=True)

    return provider


def _a_platform() -> HeldByArgoCd:
    """A platform holding one application that syncs itself, whose pods land at
    once for the provider's reason."""
    return HeldByArgoCd(
        Application(
            SOME_SERVICE,
            history=[Deployed(id=1, revision=SOME_REVISION, deployed_at=BEFORE_THE_INCIDENT,
                              source=DONT_CARE_SOURCE)],
            renderings={SOME_REVISION: [Container(name=SOME_SERVICE,
                                                  image=f"{SOME_SERVICE}:dont-care")]},
            replicas=SOME_COUNT,
            pods=[Pod(name=f"{SOME_SERVICE}-dont-care", node="dont-care-node",
                      created_at=BEFORE_THE_INCIDENT)],
            sync_policy=SYNCING_ITSELF
        ),
        signed_in_as=ARGUS, now=THE_ESTATE_S_TIME, rollouts_land_at_once=True
    )


@contextmanager
def _a_running_write_tier() -> Generator[_AWriteTierOfItsOwn]:
    """`argus-write-mcp` as its root starts it, on the suite's database, pointed
    at two doubles served from this process."""
    provider = InTurn(serving_a_provider(_a_provider()))
    platform = InTurn(serving_a_platform(_a_platform()))

    with (
        served(provider) as provider_url,
        served(platform) as platform_url,
        TemporaryDirectory(prefix="argus-telemetry-", ignore_cleanup_errors=True) as telemetry
    ):
        port = a_free_port()
        endpoint = as_handed(WriteMcpEndpoint)(write_mcp_host=LOOPBACK, write_mcp_port=port)
        tier = subprocess.Popen(
            [sys.executable, "-m", "apps.write_mcp"],
            env=os.environ | {
                "WRITE_MCP_HOST": LOOPBACK,
                "WRITE_MCP_PORT": str(port),
                "TELEMETRY_DIRECTORY": telemetry,
                "UNLEASH_BASE_URL": provider_url,
                "UNLEASH_ADMIN_TOKEN": DONT_CARE_TOKEN,
                "UNLEASH_FRONTEND_TOKEN": DONT_CARE_TOKEN,
                "UNLEASH_ACTOR": ARGUS,
                "UNLEASH_PROJECT": _a_provider().project,
                "UNLEASH_ENVIRONMENT": SOME_ENVIRONMENT,
                "ARGOCD_BASE_URL": platform_url,
                "ARGOCD_APPLICATION_PATH": APPLICATION,
                "ARGOCD_RESOURCE_PATH": RESOURCE,
                "ARGOCD_RESOURCE_ACTION_PATH": RESOURCE_ACTION,
                "ARGOCD_RESOURCE_TREE_PATH": RESOURCE_TREE,
                "ARGOCD_ROLLBACK_PATH": ROLLBACK,
                "ARGOCD_MANIFESTS_PATH": MANIFESTS,
                "ARGOCD_ACTOR": ARGUS,
                # None: these cases change flags and deployments, and ask the code host
                # for nothing.
                "TARGET_REPOSITORIES": "[]",
                # Empty on purpose: the double takes no credential, and an
                # inherited one would be sent to it.
                "ARGOCD_AUTH_TOKEN": ""
            },
            # Where there is no `.env`, so it reads what is named above and never a
            # developer's own.
            cwd=telemetry
        )

        try:
            _wait_until_it_answers(tier, f"{endpoint.write_mcp_url}/mcp")
            yield _AWriteTierOfItsOwn(provider=provider, platform=platform, endpoint=endpoint)
        finally:
            tier.terminate()
            tier.wait(timeout=LONG_ENOUGH_TO_STOP_SECONDS)


def _wait_until_it_answers(tier: subprocess.Popen[bytes], url: str) -> None:
    """Waits for the tier to answer at all - a knock that is no session is
    refused, and a refusal is an answer - and says at once that it never will
    where its process has ended."""
    deadline = time.monotonic() + LONG_PAST_ANY_START_SECONDS

    while time.monotonic() < deadline:
        if tier.poll() is not None:
            raise RuntimeError(f"the write tier ended with [{tier.returncode}] before it answered")

        try:
            httpx2.get(url)
        except httpx2.TransportError:
            time.sleep(A_MOMENT_BETWEEN_KNOCKS_SECONDS)
        else:
            return

    raise TimeoutError(f"the write tier did not answer within {LONG_PAST_ANY_START_SECONDS:.0f}s")
