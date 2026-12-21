"""Holds a replaying stack open, and replays whatever scenario the shop's
console stages.

`stack` holds the stack open on the real model, so every incident staged costs
an investigation. This is the same stack as `e2e_replay` instead - the model,
the grounding judge, Slack, GitHub and PagerDuty all doubles - with the
console driving it rather than a case: a scenario staged there is answered from
the recording the e2e suite replays for it, so a person can watch a whole walk
for nothing.

The console fires its alert the moment it stages, so nothing can be loaded
between the two. Everything that has to come first is therefore done before
anybody clicks:

- every scenario's recorded anchor is kept by the shop's stand-in, so
  whichever is staged draws the world its recording saw;
- the walk's model is held, so the walk's first question waits at the double.

When a staged scenario appears, its recording's answers are loaded and the
held question let go. When the walk has taken them all and stopped, the
Target Environment is put back the way the stack booted it, as between two
cases, and the model held again for the next. Argus's own record is left as it
is, so the walks already watched stay on its page.

A scenario with no recording here is one whose case needs more than a click -
a deployment staged, a person paged - or has none. Its walk is refused rather
than answered from somebody else's.
"""

from __future__ import annotations

import threading
import time
from typing import Final

import httpx2
import psycopg
from anthropic_double.server import DEFAULT_BASE_URL as ANTHROPIC_DOUBLE_BASE_URL
from incident_record.repository import runs

from scripts.hold_the_stack import ARGUS_PAGE, RELEASE, SHOP_CONSOLE, wait_until_told_to_stop
from tests.e2e.framework.argus import (
    DATABASE_URL,
    RECORDED_ACCELERATOR_HETEROGENEITY,
    RECORDED_AUTOSCALER_FLAPPING,
    RECORDED_CPU_SATURATION,
    RECORDED_FALLBACK_DISABLED,
    RECORDED_FLAG_REVERT_LEAVES_A_FLAP,
    RECORDED_FLAG_TOGGLE,
    RECORDED_FLAG_TOGGLE_RED_HERRING,
    RECORDED_PRICING_SERVICE_DEGRADED,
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
from tests.e2e.framework.world import the_target_environment_was_put_back

# Each scenario the console can stage, and the recording its e2e case replays -
# only those whose case arranges nothing but the scenario and the model's
# answers, since the console can arrange nothing else.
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
    RECORDED_ACCELERATOR_HETEROGENEITY: RECORDED_ACCELERATOR_HETEROGENEITY,
    RECORDED_FLAG_REVERT_LEAVES_A_FLAP: RECORDED_FLAG_REVERT_LEAVES_A_FLAP,
    RECORDED_STATE_DIVERGENCE: RECORDED_STATE_DIVERGENCE,
    RECORDED_UNDATED_STATE_DIVERGENCE: RECORDED_UNDATED_STATE_DIVERGENCE
}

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

    every_scenario_draws_its_recorded_world()
    the_model_is_held()()
    threading.Thread(target=replay_what_the_console_stages, daemon=True).start()

    try:
        wait_until_told_to_stop()
    except KeyboardInterrupt:
        print()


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
        the_held_model_answers_from(recording)()
        _until_the_walk_has_stopped()
        the_target_environment_was_put_back()
        every_scenario_draws_its_recorded_world()
        the_model_is_held()()
        last_seeded_at = _the_shops_seed()[1]
        print(f"  [{scenario}] walked. Stage the next.", flush=True)


def _the_shops_seed() -> tuple[str | None, str | None]:
    """The scenario the shop has staged, and the instant it was staged at."""
    response = httpx2.get(f"{TARGET_SERVICE_BASE_URL}/scenario/status",
                          timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    status = response.json()

    return status.get("active_scenario"), status.get("seeded_at")


def _until_the_walk_has_stopped() -> None:
    """Waits until the model has given every answer loaded for the walk, and no
    run is waiting or being walked.

    Both, because neither says it alone: a run settles only after its last
    answer, and before the alert lands there is no run yet to be unsettled.
    """
    while _answers_still_queued() or _runs_still_going():
        time.sleep(_LOOK_EVERY_SECONDS)


def _answers_still_queued() -> bool:
    response = httpx2.get(f"{ANTHROPIC_DOUBLE_BASE_URL}/double-control/state",
                          timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()

    return bool(response.json()["queued"])


def _runs_still_going() -> bool:
    with psycopg.connect(DATABASE_URL) as conn:
        return bool(runs.get_unsettled_runs(conn))


if __name__ == "__main__":
    main()
