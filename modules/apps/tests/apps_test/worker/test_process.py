"""What the worker's process may not be started on, what it waits out, and what it
ends of.

How a run is taken, walked and settled is `orchestrator.worker`'s, and tested
there; how often a pass is made is `background_loop`'s.
"""

from __future__ import annotations

import signal
import subprocess
import sys
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final
from unittest.mock import Mock, create_autospec

import pytest
from apps.starting.told import what_a_process_was_told
from apps.worker.assembling import Configuration, Vendors
from apps.worker.process import (
    SaysWhatItWasTold,
    fit_to_start_on,
    keep_taking_runs,
    told_as_the_tiers_were,
)
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    dont_care_sleep,
    the_answer_was,
    the_error_mentioned,
    these_were_collected,
)
from core import utc_now
from core.models import Alert
from core.stored import NewerShape
from incident_memory import IncidentMemorySettings
from incident_record.repository import incidents, runs
from llm_anthropic import context_window_of
from mcp_transport import McpUnreachable
from mitigation_contract import WriteTierUnreachable
from postgres import RunState, StoreError, connect_from_env
from revenue_source.stripe_settings import StripeSettings

from apps_test.framework.assembling import a_configuration
from apps_test.framework.passes import (
    A_REFUSAL,
    MORE_THAN_THE_TRIES,
    THE_DATABASE_OUT_OF_REACH,
    TheCaseIsOver,
    passes_that_fail_with,
)
from apps_test.framework.repositories import SOME_OTHER_SERVICE, SOME_SERVICE, declaring

ANOTHER_EMBEDDING_MODEL = "kuki/another-embedding-model"
DONT_CARE_PAUSE = 2.5

# What a child says once it is walking its incident.
WALKING: Final = "walking"

# How long, in seconds, a child is given to end once it is stopped: what a container and
# the stack's own sessions give one before they kill it.
AS_LONG_AS_A_STACK_WAITS: Final = 10

# The child: the worker's process as its `main` runs it - telemetry, the pools and the
# loop, each the real one - but for the walk, which waits for an answer that never comes.
# Waited for as a tool server's answer is, from a thread of the client's own: on Windows
# nothing but the answer ends that wait.
_A_WORKER_WAITING_FOR_AN_ANSWER: Final = f"""
import sys
from concurrent.futures import Future
from apps.worker.assembling import the_pools_for
from apps.worker.process import take_runs_until_told_to_stop
from core import Holding, TelemetrySettings
from incident_record import ended_by_a_person_via, incident_reads_over
from orchestrator import JoinedRules, RunSettings, Worker
from postgres import DatabaseSettings
from telemetry import start_telemetry


def walk(incident_id):
    print("{WALKING}", flush=True)
    Future().result()


def unwind(incident_id):
    raise AssertionError("nothing is put back for a run given back")


def no_rule_is_read(rule, *, service):
    raise AssertionError("no rule is asked for a run given back")


holding = Holding()

with (
    start_telemetry(TelemetrySettings(
        telemetry_directory=sys.argv[1],
        otel_exporter_otlp_endpoint="",
        otel_exporter_otlp_headers="",
        log_level="INFO"
    ), "argus-worker", also=()) as telemetry,
    the_pools_for(DatabaseSettings(), holding, pause=1.0) as pools
):
    print(telemetry.run_directory, flush=True)
    take_runs_until_told_to_stop(Worker(
        connections=pools.record.connection,
        walk=walk,
        unwind=unwind,
        ended_by_a_person=ended_by_a_person_via(pools.record.connection),
        ask_after=JoinedRules(reads=incident_reads_over(pools.record.connection),
                              read_rule=no_rule_is_read, reporting_lag_minutes=0),
        holding=holding,
        settings=RunSettings()
    ), pause=1.0)
"""


def _remembering(*, searching: bool) -> Configuration:
    """The process's settings, with memory on or off and embedded with another model
    than its floor was measured for."""
    return replace(a_configuration(), memory=as_handed(IncidentMemorySettings)(
        incident_memory_enabled=searching,
        incident_memory_embedding_model=ANOTHER_EMBEDDING_MODEL
    ))


def _a_tier_told(*answers: Mapping[str, str] | Exception) -> Mock:
    """A tier answering each time it is asked with the next of `answers`, or raising it
    where it is a failure."""
    tier: Mock = create_autospec(SaysWhatItWasTold, instance=True)
    tier.what_it_was_told.side_effect = answers

    return tier


def _watching_two_services() -> Configuration:
    return replace(a_configuration(), repository=declaring(SOME_SERVICE, SOME_OTHER_SERVICE))


def _reading_an_account(service_key: str = "") -> Vendors:
    """Every vendor as it is by default, but for a payment account that is read."""
    return replace(Vendors.read(as_handed), revenue=as_handed(StripeSettings)(
        stripe_api_key="sk_test_dont_care", stripe_service_key=service_key
    ))


@pytest.mark.unit
def test_the_worker_is_refused_a_token_bound_past_its_model_s_window() -> None:
    # Which bounds are refused is `test_assembling`'s. This holds that the start asks.
    vendors = Vendors.read(as_handed)
    the_model = vendors.model_settings.investigation_model
    as_read = a_configuration()
    settings = replace(as_read, investigation=as_read.investigation.model_copy(
        update={"investigation_max_tokens": context_window_of(the_model)}))

    Scenario() \
        .given(settings) \
        .when(attempting(lambda: fit_to_start_on(settings, vendors))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(the_model)
        ))


@pytest.mark.unit
def test_the_worker_is_refused_a_memory_searched_under_another_model_s_floor() -> None:
    # Which floors are refused is `test_floors`'s. This holds that the start asks.
    settings = _remembering(searching=True)

    Scenario() \
        .given(settings) \
        .when(attempting(lambda: fit_to_start_on(settings, Vendors.read(as_handed)))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"[{ANOTHER_EMBEDDING_MODEL}]")
        ))


@pytest.mark.unit
def test_the_worker_is_refused_several_services_whose_takings_are_one() -> None:
    # Which sources are refused is `test_services`'s. This holds that the start asks, and
    # of the takings a postmortem's loss is worked out from.
    settings = _watching_two_services()

    Scenario() \
        .given(settings) \
        .when(attempting(lambda: fit_to_start_on(settings, _reading_an_account()))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("STRIPE_API_KEY")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("settings", [
    pytest.param(a_configuration(), id="as-declared"),
    pytest.param(replace(a_configuration(), repository=declaring(SOME_SERVICE)),
                 id="one-service"),
    # It searches none, so there is no floor for the model to be held to.
    pytest.param(_remembering(searching=False), id="another-model-and-no-memory")
])
def test_what_the_worker_may_start_on_is_handed_back(settings: Configuration) -> None:
    vendors = Vendors.read(as_handed)

    Scenario() \
        .given(settings) \
        .when(lambda: fit_to_start_on(settings, vendors)) \
        .then(the_answer_was((settings, vendors)))


@pytest.mark.unit
@pytest.mark.parametrize("vendors", [
    # No account is read, so the takings of no two services are added together, and a
    # postmortem says its loss is unknown.
    pytest.param(lambda: Vendors.read(as_handed), id="no-account"),
    pytest.param(lambda: _reading_an_account(service_key="deployed_service"),
                 id="charges-that-name-their-service")
])
def test_the_worker_starts_on_several_services_whose_takings_are_never_mixed(
    vendors: Callable[[], Vendors]
) -> None:
    settings = _watching_two_services()

    Scenario() \
        .given(declared := vendors()) \
        .when(lambda: fit_to_start_on(settings, declared)) \
        .then(the_answer_was((settings, declared)))


@pytest.mark.unit
@pytest.mark.parametrize("told_otherwise", ["read", "write"])
def test_the_worker_is_refused_a_tier_told_otherwise_than_itself(told_otherwise: str) -> None:
    # What is compared is `test_told`'s. This holds that each of the two tiers is asked.
    settings = _watching_two_services()
    told_of_one = what_a_process_was_told(declaring(SOME_SERVICE))
    told_of_both = what_a_process_was_told(settings.repository)

    Scenario() \
        .given(tiers := {tier: _a_tier_told(told_of_one if tier == told_otherwise
                                            else told_of_both)
                         for tier in ("read", "write")}) \
        .when(attempting(lambda: told_as_the_tiers_were(
            settings, tiers["read"], tiers["write"], pause=DONT_CARE_PAUSE, sleep=dont_care_sleep
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"to the {told_otherwise} tier")
        ))


@pytest.mark.unit
def test_the_worker_waits_for_a_tier_that_is_not_up_and_then_starts() -> None:
    # The two start side by side, and nothing can be compared before both are there.
    some_pause = 2.5
    settings = a_configuration()
    the_same = what_a_process_was_told(settings.repository, settings.windows)
    waited = Kept[float]()

    Scenario() \
        .given(a_tier_coming_up := _a_tier_told(McpUnreachable("no session"), the_same)) \
        .when(attempting(lambda: told_as_the_tiers_were(
            settings, a_tier_coming_up, _a_tier_told(the_same), pause=some_pause,
            sleep=waited.take
        ))) \
        .then(all_of(
            the_answer_was(None),
            these_were_collected(waited, [some_pause])
        ))


@pytest.mark.unit
@pytest.mark.parametrize("met", [
    # A worker that ended of an outage would leave every incident after it in the
    # queue until something started it again.
    pytest.param(THE_DATABASE_OUT_OF_REACH, id="a-database-out-of-reach"),
    # During an upgrade the older worker meets rows of the newer one's, and nobody
    # is at fault: a worker of that release takes those runs, and this one the others.
    pytest.param(NewerShape("a row a newer Argus wrote"), id="a-row-a-newer-release-wrote"),
    # A new version of the write server is some seconds of this. Met on a run's last try,
    # it leaves the pass: the run's next claim puts its changes back.
    pytest.param(WriteTierUnreachable("no session"), id="the-write-server-away")
])
def test_the_worker_waits_out_what_is_nobodys_fault(met: Exception) -> None:
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(the_passes := passes_that_fail_with(met, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_taking_runs(the_passes, pause=some_pause,
                                                  sleep=waited.take),
                         even=TheCaseIsOver)) \
        .then(all_of(
            an_error_was_raised(TheCaseIsOver),
            these_were_collected(waited, [some_pause] * MORE_THAN_THE_TRIES)
        ))


@pytest.mark.unit
def test_the_worker_ends_of_a_database_that_keeps_refusing_it() -> None:
    # Asked again it refuses again, and a worker that went on would take nothing
    # and look alive.
    dont_care_pause = 2.5

    Scenario() \
        .given(the_passes := passes_that_fail_with(A_REFUSAL, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_taking_runs(the_passes, pause=dont_care_pause,
                                                  sleep=dont_care_sleep),
                         even=TheCaseIsOver)) \
        .then(an_error_was_raised(StoreError))


@pytest.mark.component
def test_the_worker_s_process_gives_its_run_back_when_it_is_stopped(
    a_clean_database: None, tmp_path: Path
) -> None:
    # How every stack stops a process, met in the middle of a walk. Only a real process
    # can show it: the signal is heard while the walk waits, the run is back in line for
    # the next worker, and the process has still said it stopped by the time it is gone.
    with _an_incident_walked_by_a_process_writing_under(tmp_path) as walked:
        Scenario() \
            .given(walked) \
            .when(lambda: _stopped_by_its_signal(walked.process)) \
            .then(all_of(
                _its_run_waits_given_back_once(walked.incident_id),
                _its_logs_say("run given back", walked.run_directory),
                _its_logs_say("service stopped", walked.run_directory)
            ))


@dataclass(frozen=True)
class _Walked:
    """An incident, the child walking it, and the directory the child's telemetry goes to."""

    incident_id: str
    process: subprocess.Popen[str]
    run_directory: Path


@contextmanager
def _an_incident_walked_by_a_process_writing_under(directory: Path) -> Generator[_Walked]:
    """A new incident, its run taken by a child that is waiting for an answer by now. The
    child is killed as the block ends, had it not ended."""
    with connect_from_env() as conn:
        incident_id = incidents.create(
            conn, Alert(service="kuki-service", alert_name="HighErrorRate"), at=utc_now()
        )
        runs.enqueue(conn, incident_id)

    process = subprocess.Popen(
        [sys.executable, "-c", _A_WORKER_WAITING_FOR_AN_ANSWER, str(directory)],
        stdout=subprocess.PIPE,
        text=True,
        creationflags=_a_group_of_its_own()
    )

    try:
        assert process.stdout is not None
        run_directory = Path(process.stdout.readline().strip())
        said = process.stdout.readline().strip()

        if said != WALKING:
            raise AssertionError(
                f"Expected the worker's process to be walking the incident, and it said [{said}]."
            )

        yield _Walked(incident_id, process, run_directory)
    finally:
        process.kill()
        process.communicate()


def _a_group_of_its_own() -> int:
    """On Windows, what lets CTRL_BREAK reach the child and nothing else."""
    if sys.platform == "win32":
        return subprocess.CREATE_NEW_PROCESS_GROUP

    return 0


def _stopped_by_its_signal(process: subprocess.Popen[str]) -> None:
    """Stopped the way a stack stops it, and waited out."""
    if sys.platform == "win32":
        process.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        process.send_signal(signal.SIGTERM)

    process.wait(timeout=AS_LONG_AS_A_STACK_WAITS)


def _its_run_waits_given_back_once(incident_id: str) -> Assertion[Any]:
    def assertion(_stopped: Any) -> bool:
        with connect_from_env() as conn:
            run = runs.get_run_for_incident(conn, incident_id)

        found = None if run is None else (run.state, run.handed_back)

        if found != (RunState.QUEUED, 1):
            raise AssertionError(
                f"Expected the run queued again, given back once, got (state, times) [{found}]."
            )

        return True

    return assertion


def _its_logs_say(message: str, run_directory: Path) -> Assertion[Any]:
    def assertion(_stopped: Any) -> bool:
        logged = (run_directory / "logs.jsonl").read_text(encoding="utf-8")

        if f'"{message}"' not in logged:
            raise AssertionError(
                f"Expected the process's logs to say [{message}] once it was stopped, got "
                f"[{logged}]."
            )

        return True

    return assertion
