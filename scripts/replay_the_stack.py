"""Holds a replaying stack open, and replays whatever scenario the shop's
console stages.

`stack` holds the stack open on the real model, so every incident staged costs
an investigation. This is the stack `e2e_replay` runs instead - the model, the
grounding judge and the repository's reads all doubles - with the console
driving it rather than a case: a scenario staged there is answered from the
recording the e2e suite replays for it, so a person can watch a whole walk for
nothing. Slack, PagerDuty and the repository's writes are as `.env` configures
them, as for `stack`: a walk reaches a person, and hands them a pull request
they can open.

The console fires its alert the moment it stages, so nothing can be loaded
between the two. Everything that has to come first is therefore done before
anybody clicks:

- every scenario's recorded anchor is kept by the shop's stand-in, so
  whichever is staged draws the world its recording saw;
- the walk's model is held, so the walk's first question waits at the double.

When a staged scenario appears, the deployment its case stages, if any, is put
into the repository double, its recording's answers are loaded, and the held
question let go. In time, because the walk reads the repository only when its
model asks to, and its model has not yet been answered. When the walk has
stopped, its incident is resolved at the page's own door, the Target
Environment and every double the suite empties between cases are put back the
way the stack booted them, and the model held again for the next. Long-term
memory is forgotten too, once the walk's record has reached it: a recording
was captured with nothing remembered, and a walk that recalled the last one
would be asked what its recording never was. Argus's own record is otherwise
left as it is, so the walks already watched stay on its page.

Every read of the repository is the double's, but a walk's pull request is
opened on the real repository `.env` names, so a person can open it. A fix is
committed onto the commit the read side says `main` is, and GitHub refuses one
it does not hold - so the double's `main` is pointed at the real commit its
fixture was snapshotted from, at boot and each time the double is emptied.

A scenario with no recording here is one whose case needs more than a click
and a deployment - a person writing in the thread - or has none. Its walk is
refused rather than answered from somebody else's.
"""

from __future__ import annotations

import signal
import threading
import time
from http import HTTPStatus
from types import FrameType
from typing import Final

import httpx2
import psycopg
from anthropic_double.server import DEFAULT_BASE_URL as ANTHROPIC_DOUBLE_BASE_URL
from github_double.repository import DEFAULT_BASE_BRANCH, DEFAULT_FILES
from github_double.server import DEFAULT_BASE_URL as GITHUB_DOUBLE_BASE_URL
from incident_record.repository import incidents, runs

from scripts.hold_the_stack import ARGUS_PAGE, RELEASE, SHOP_CONSOLE, wait_until_told_to_stop
from scripts.snapshot_the_shop import SNAPSHOT_COMMIT_FILE
from tests.e2e.framework.argus import (
    DATABASE_URL,
    GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL,
    RECORDED_ACCELERATOR_HETEROGENEITY,
    RECORDED_AUTOSCALER_FLAPPING,
    RECORDED_BAD_DEPLOYMENT,
    RECORDED_CACHE_MISCONFIGURED,
    RECORDED_CONTROL_PLANE_UNREACHABLE,
    RECORDED_CPU_SATURATION,
    RECORDED_DEPLOY_CAUSED_CORRUPTION,
    RECORDED_FALLBACK_DISABLED,
    RECORDED_FLAG_REVERT_LEAVES_A_FLAP,
    RECORDED_FLAG_TOGGLE,
    RECORDED_FLAG_TOGGLE_RED_HERRING,
    RECORDED_HALF_FINISHED_ROLLOUT,
    RECORDED_MONITORING_BLIND_SPOT,
    RECORDED_MONITORING_CONFIGURATION_DRIFT,
    RECORDED_OUTPUT_QUALITY_DEGRADATION,
    RECORDED_PRICING_SERVICE_DEGRADED,
    RECORDED_RESOURCE_LEAK,
    RECORDED_SILENT_DATA_CORRUPTION,
    RECORDED_SLOW_CANARY_ROLLOUT,
    RECORDED_STATE_DIVERGENCE,
    RECORDED_UNDATED_STATE_DIVERGENCE,
    RECORDED_UPSTREAM_DEPENDENCY_FAILURE,
    REQUEST_TIMEOUT_SECONDS,
    TARGET_SERVICE_BASE_URL,
    stored_as,
    the_anchor_file_for,
    the_held_model_answers_from,
    the_model_is_held,
)
from tests.e2e.framework.chat import INTENT_ANTHROPIC_DOUBLE_BASE_URL
from tests.e2e.framework.deployments import (
    THE_AVERAGE_SLOWED,
    THE_CACHE_ENTRY_RESHAPED,
    THE_CACHE_PORT_MOVED,
    THE_CATEGORISER_UPGRADED,
    THE_METRICS_PORT_RENAMED,
    THE_MONTH_BOUNDARY_MOVED,
    THE_MONTH_STOPPED_BEING_CARRIED,
    THE_PORTS_NAMED_FOR_THEIR_PROTOCOL,
    DeploymentPair,
    the_deployment_was_staged,
)
from tests.e2e.framework.emptying import every_record_was_delivered, long_term_memory_was_forgotten
from tests.e2e.framework.flags import (
    only_the_boot_flags_were_left_in_the_provider,
    the_boot_flags_were_put_back,
    the_flag_provider_forgot_every_change,
)
from tests.e2e.framework.world import the_shops_stand_in_was_put_back

# Each scenario the console can stage, and the recording its e2e case replays -
# only those whose case arranges nothing but the scenario, the model's answers
# and the deployment below, since that is all this script arranges.
RECORDED_FOR: Final = {
    "feature-flag-toggle": RECORDED_FLAG_TOGGLE,
    "flag-toggle-red-herring": RECORDED_FLAG_TOGGLE_RED_HERRING,
    "fallback-disabled": RECORDED_FALLBACK_DISABLED,
    "pricing-service-degraded": RECORDED_PRICING_SERVICE_DEGRADED,
    "autoscaler-flapping": RECORDED_AUTOSCALER_FLAPPING,
    "cpu-saturation": RECORDED_CPU_SATURATION,
    "silent-data-corruption": RECORDED_SILENT_DATA_CORRUPTION,
    "slow-canary-rollout": RECORDED_SLOW_CANARY_ROLLOUT,
    "upstream-dependency-failure": RECORDED_UPSTREAM_DEPENDENCY_FAILURE,
    "resource-leak": RECORDED_RESOURCE_LEAK,
    "bad-deployment": RECORDED_BAD_DEPLOYMENT,
    "cache-misconfigured": RECORDED_CACHE_MISCONFIGURED,
    "half-finished-rollout": RECORDED_HALF_FINISHED_ROLLOUT,
    "control-plane-unreachable": RECORDED_CONTROL_PLANE_UNREACHABLE,
    "monitoring-blind-spot": RECORDED_MONITORING_BLIND_SPOT,
    "monitoring-configuration-drift": RECORDED_MONITORING_CONFIGURATION_DRIFT,
    RECORDED_OUTPUT_QUALITY_DEGRADATION: RECORDED_OUTPUT_QUALITY_DEGRADATION,
    RECORDED_DEPLOY_CAUSED_CORRUPTION: RECORDED_DEPLOY_CAUSED_CORRUPTION,
    RECORDED_ACCELERATOR_HETEROGENEITY: RECORDED_ACCELERATOR_HETEROGENEITY,
    RECORDED_FLAG_REVERT_LEAVES_A_FLAP: RECORDED_FLAG_REVERT_LEAVES_A_FLAP,
    RECORDED_STATE_DIVERGENCE: RECORDED_STATE_DIVERGENCE,
    RECORDED_UNDATED_STATE_DIVERGENCE: RECORDED_UNDATED_STATE_DIVERGENCE
}

# The deployment a scenario's case stages in the repository double, for the
# scenarios whose case stages one. Staged as each is walked rather than all at
# boot, because four of them say `main` holds their revision and a branch's head
# reaches back through one history.
DEPLOYED_FOR: Final[dict[str, DeploymentPair]] = {
    "bad-deployment": THE_AVERAGE_SLOWED,
    "cache-misconfigured": THE_CACHE_PORT_MOVED,
    "half-finished-rollout": THE_CACHE_ENTRY_RESHAPED,
    "control-plane-unreachable": THE_MONTH_BOUNDARY_MOVED,
    "monitoring-blind-spot": THE_METRICS_PORT_RENAMED,
    "monitoring-configuration-drift": THE_PORTS_NAMED_FOR_THEIR_PROTOCOL,
    RECORDED_OUTPUT_QUALITY_DEGRADATION: THE_CATEGORISER_UPGRADED,
    RECORDED_DEPLOY_CAUSED_CORRUPTION: THE_MONTH_STOPPED_BEING_CARRIED
}

# Every double the e2e suite empties between cases, but the walk's model, which
# holding the next walk empties. Each keeps what a walk left in it - a fix's
# branch, a message posted, an answer never asked for - and a second walk of the
# same scenario would otherwise find the first one's branch already there.
_EMPTIED_BETWEEN_WALKS: Final = (
    GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL,
    INTENT_ANTHROPIC_DOUBLE_BASE_URL,
    GITHUB_DOUBLE_BASE_URL
)

# A page of the history holding every incident a stack held open is woken for.
_MORE_THAN_A_STACK_OPENS: Final = 1000

# What the page is told ended each walked incident. A conflict is a resolution
# refused because the incident has already ended for its own reason - withdrawn,
# disproven - which is the end being asked for anyway.
_WHY_IT_WAS_RESOLVED: Final = "The replaying stack put the Target Environment back after the walk."

# How often the shop and the walk are looked at. Often enough that a staged
# scenario's walk is let go at once, rarely enough that looking costs nothing.
_LOOK_EVERY_SECONDS: Final = 1.0


def main() -> None:
    print()
    print(f"  The shop's console   {SHOP_CONSOLE}")
    print(f"  Argus's own page     {ARGUS_PAGE}")
    print()
    print("  Stage one of these on the shop's console, and Argus walks it on its")
    print("  recorded answers - one at a time, each once the last has finished:")
    for scenario in RECORDED_FOR:
        print(f"    {scenario}")
    print()
    print("  Press Enter, or interrupt this session, to bring the stack down -")
    print(f"  or, from anywhere, create {RELEASE}")
    print()

    # The free compose demo's way to stop it: `down`, and Ctrl+C on a foreground
    # `up`, end a container with SIGTERM, which would otherwise end it without
    # the stop the other three ways reach.
    signal.signal(signal.SIGTERM, _an_interrupt)
    every_scenario_draws_its_recorded_world()
    the_repositorys_main_is_the_snapshotted_commit()
    the_model_is_held()()
    threading.Thread(target=replay_what_the_console_stages, daemon=True).start()

    try:
        wait_until_told_to_stop()
    except KeyboardInterrupt:
        print()


def _an_interrupt(signum: int, frame: FrameType | None) -> None:
    """Turns a polite stop into the interrupt the wait already ends on."""
    raise KeyboardInterrupt


def every_scenario_draws_its_recorded_world() -> None:
    """Has the shop's stand-in keep each recording's anchor for its scenario,
    so the scenario is seeded as its recording found it however often it is
    staged."""
    for scenario, recording in RECORDED_FOR.items():
        anchor = the_anchor_file_for(stored_as(recording))
        httpx2.post(
            f"{TARGET_SERVICE_BASE_URL}/double-control/anchor",
            json={"anchor": anchor.read_text(encoding="utf-8"), "scenario": scenario},
            timeout=REQUEST_TIMEOUT_SECONDS
        ).raise_for_status()


def the_repositorys_main_is_the_snapshotted_commit() -> None:
    """Has the repository double's `main` name the real commit its fixture was
    snapshotted from, holding the fixture.

    The write tier is the real repository's, and it commits a fix onto the sha
    the read side answered for `main`. The double's own is derived from the
    fixture and names nothing GitHub holds, so the first question the write
    tier asked about it was a 404 and no walk could propose.
    """
    sha = SNAPSHOT_COMMIT_FILE.read_text(encoding="utf-8").strip()

    httpx2.post(f"{GITHUB_DOUBLE_BASE_URL}/double-control/stage-commit",
                json={"sha": sha, "files": DEFAULT_FILES},
                timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()
    httpx2.post(f"{GITHUB_DOUBLE_BASE_URL}/double-control/point-branch",
                json={"branch": DEFAULT_BASE_BRANCH, "sha": sha},
                timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()


def replay_what_the_console_stages() -> None:
    """Answers each scenario the console stages from its recording, one walk at
    a time, for as long as the stack is up."""
    last_seeded_at = _the_shops_seed()[1]

    while True:
        time.sleep(_LOOK_EVERY_SECONDS)
        scenario, seeded_at = _the_shops_seed()

        if seeded_at is None or seeded_at == last_seeded_at:
            continue

        last_seeded_at = seeded_at
        recording = RECORDED_FOR.get(scenario or "")

        if recording is None:
            print(f"  [{scenario}] has no recording to replay, so its walk is refused.", flush=True)
            the_model_is_held()()
            continue

        print(f"  [{scenario}] staged - Argus walks it on recording [{recording}].", flush=True)
        deployed = DEPLOYED_FOR.get(scenario or "")
        if deployed is not None:
            the_deployment_was_staged(deployed)()
        the_held_model_answers_from(recording)()
        unasked = _until_the_walk_has_stopped()
        _every_walked_incident_was_resolved()
        every_record_was_delivered()
        long_term_memory_was_forgotten()
        _the_target_environment_was_put_back()
        _every_double_was_emptied()
        the_repositorys_main_is_the_snapshotted_commit()
        every_scenario_draws_its_recorded_world()
        the_model_is_held()()
        last_seeded_at = _the_shops_seed()[1]
        if unasked:
            print(f"  [{scenario}] left its recording: it stopped with [{unasked}] "
                  f"recorded answers never asked for.", flush=True)
        print(f"  [{scenario}] walked. Stage the next.", flush=True)


def _the_shops_seed() -> tuple[str | None, str | None]:
    """The scenario the shop has staged, and the instant it was staged at."""
    response = httpx2.get(f"{TARGET_SERVICE_BASE_URL}/scenario/status",
                          timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    status = response.json()

    return status.get("active_scenario"), status.get("seeded_at")


def _until_the_walk_has_stopped() -> int:
    """Waits until no run is waiting or being walked, once the walk has been
    seen going or has taken every answer loaded for it - and answers how many
    of those answers it never asked for.

    Not on the answers alone: a walk that leaves its recording asks other
    questions, ends on whatever it was answered, and leaves the rest queued for
    ever. Nor on the runs alone: before the alert lands there is no run yet to
    be unsettled.
    """
    seen_going = False

    while True:
        going = _runs_still_going()
        unasked = _answers_still_queued()

        if going:
            seen_going = True
        elif seen_going or not unasked:
            return unasked

        time.sleep(_LOOK_EVERY_SECONDS)


def _every_walked_incident_was_resolved() -> None:
    """Resolves every incident a walk left open, at the page's own door.

    Each walk's world is put back once it has stopped, so whatever its incident
    changed is gone - and a change Argus still records as standing holds its
    subject, so the next walk to act on the same thing would be refused beside
    it and leave its recording. Resolving is how a person tells Argus the
    change is theirs now; it starts no walk and rewrites no postmortem, and the
    incident stays on the page saying who ended it and why.
    """
    with psycopg.connect(DATABASE_URL) as conn:
        still_open = [incident.id
                      for incident in incidents.get_recent(conn, _MORE_THAN_A_STACK_OPENS).incidents
                      if incident.status.accepts_resolution()]

    for incident_id in still_open:
        response = httpx2.post(f"{ARGUS_PAGE}/incidents/{incident_id}/resolve",
                               data={"note": _WHY_IT_WAS_RESOLVED},
                               timeout=REQUEST_TIMEOUT_SECONDS)

        if response.status_code != HTTPStatus.CONFLICT:
            response.raise_for_status()


def _the_target_environment_was_put_back() -> None:
    """The Target Environment the way the stack boots it: the e2e suite's
    sequence, in its order, without its step for the on-call double.

    That step empties a double this stack does not run - PagerDuty here is the
    account `.env` names, where nothing stages an incident - and asked of a
    port nothing listens on, it ended the replaying thread after the first
    walk. Spelled out here rather than called whole for that one step, so the
    order is the suite's: see `the_target_environment_was_put_back`.
    """
    httpx2.post(f"{TARGET_SERVICE_BASE_URL}/scenario/reset", timeout=REQUEST_TIMEOUT_SECONDS)
    the_shops_stand_in_was_put_back()
    the_boot_flags_were_put_back()
    only_the_boot_flags_were_left_in_the_provider()
    the_flag_provider_forgot_every_change()


def _every_double_was_emptied() -> None:
    for double in _EMPTIED_BETWEEN_WALKS:
        httpx2.post(f"{double}/double-control/reset",
                    timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()


def _answers_still_queued() -> int:
    response = httpx2.get(f"{ANTHROPIC_DOUBLE_BASE_URL}/double-control/state",
                          timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    queued: int = response.json()["queued"]

    return queued


def _runs_still_going() -> bool:
    with psycopg.connect(DATABASE_URL) as conn:
        return bool(runs.get_unsettled_runs(conn))


if __name__ == "__main__":
    main()
