"""Which calls wait for each other: those of one run, and no others."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from argus_testkit import Assertion, Scenario
from write_mcp_server.turns import TurnsByRun

SOME_RUN = "6f1c1d2e-0000-4000-8000-000000000001"
ANOTHER_RUN = "6f1c1d2e-0000-4000-8000-000000000002"


@pytest.mark.unit
@pytest.mark.parametrize("asked_for", [
    pytest.param(SOME_RUN, id="one-run"),
    # A call that names no run is a question from outside a walk, or a change
    # about to be refused. They are one queue of their own.
    pytest.param(None, id="no-run-named")
])
def test_two_calls_for_the_same_run_are_answered_one_after_the_other(
    asked_for: str | None
) -> None:
    happened: list[str] = []

    Scenario() \
        .given(turns := TurnsByRun()) \
        .when(lambda: asyncio.run(_both_taken(turns, asked_for, asked_for, happened))) \
        .then(_happened_in_order(happened, ["began", "ended", "began", "ended"]))


@pytest.mark.unit
@pytest.mark.parametrize("the_other", [
    pytest.param(ANOTHER_RUN, id="another-run"),
    pytest.param(None, id="no-run-named")
])
def test_calls_for_different_runs_are_answered_side_by_side(the_other: str | None) -> None:
    happened: list[str] = []

    Scenario() \
        .given(turns := TurnsByRun()) \
        .when(lambda: asyncio.run(_both_taken(turns, SOME_RUN, the_other, happened))) \
        .then(_happened_in_order(happened, ["began", "began", "ended", "ended"]))


@pytest.mark.unit
def test_a_call_that_failed_gives_its_turn_to_the_next() -> None:
    happened: list[str] = []

    Scenario() \
        .given(turns := TurnsByRun()) \
        .when(lambda: asyncio.run(_one_taken_after_a_failure(turns, happened))) \
        .then(_happened_in_order(happened, ["failed", "began", "ended"]))


@pytest.mark.unit
def test_a_call_cancelled_while_it_waits_leaves_the_turn_with_whoever_holds_it() -> None:
    # Counted out as though it had held the turn, it would drop the queue from
    # under the call that does - and the next one asked would find an empty one,
    # and begin beside it.
    happened: list[str] = []

    Scenario() \
        .given(turns := TurnsByRun()) \
        .when(lambda: asyncio.run(_one_taken_after_a_waiting_one_is_cancelled(turns, happened))) \
        .then(_happened_in_order(happened, ["began", "ended", "began", "ended"]))


@pytest.mark.unit
def test_a_server_asked_from_a_second_loop_answers_there_too() -> None:
    # A lock that was waited on belongs to the loop it was waited on in, and
    # refuses another's.
    happened: list[str] = []

    Scenario() \
        .given(turns := TurnsByRun()) \
        .when(lambda: [asyncio.run(_both_taken(turns, SOME_RUN, SOME_RUN, happened))
                       for _ in range(2)]) \
        .then(_happened_in_order(happened, ["began", "ended"] * 4))


async def _taken(turns: TurnsByRun, run_id: str | None, happened: list[str]) -> None:
    """One call, which leaves the loop to any other that can go on before it ends."""
    async with turns.of(run_id):
        happened.append("began")
        await _the_others_go_as_far_as_they_can()
        happened.append("ended")


async def _both_taken(turns: TurnsByRun,
                      run_id: str | None,
                      another_run_id: str | None,
                      happened: list[str]) -> None:
    await asyncio.gather(_taken(turns, run_id, happened), _taken(turns, another_run_id, happened))


async def _one_taken_after_a_failure(turns: TurnsByRun, happened: list[str]) -> None:
    try:
        async with turns.of(SOME_RUN):
            raise RuntimeError("the change failed")
    except RuntimeError:
        happened.append("failed")

    await _taken(turns, SOME_RUN, happened)


async def _one_taken_after_a_waiting_one_is_cancelled(turns: TurnsByRun,
                                                      happened: list[str]) -> None:
    dont_care_happened: list[str] = []

    async with asyncio.TaskGroup() as calls, turns.of(SOME_RUN):
        happened.append("began")
        waiting = asyncio.create_task(_taken(turns, SOME_RUN, dont_care_happened))
        await _the_others_go_as_far_as_they_can()
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
        calls.create_task(_taken(turns, SOME_RUN, happened))
        await _the_others_go_as_far_as_they_can()
        happened.append("ended")


async def _the_others_go_as_far_as_they_can() -> None:
    """Lets every other task on the loop run until it has to wait."""
    for _ in range(5):
        await asyncio.sleep(0)


def _happened_in_order(happened: list[str], expected: list[str]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if happened != expected:
            raise AssertionError(f"Expected {expected} in that order, got {happened}.")

        return True

    return assertion
