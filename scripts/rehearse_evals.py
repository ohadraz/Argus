#!/usr/bin/env python3
"""Runs every paid eval case once against the Anthropic double, for nothing, and
fails where a case ends in anything but a verdict.

Between paid runs nothing else executes the evals' own code: what builds each
case, reads the answer, scores it and files the sample. A fixture renamed under
them, or an answer read the wrong way, would otherwise be found after the
samples were paid for. Each file is given one prepared answer, and each of its
cases takes one sample of it. Whether the answer was right for the case says
nothing here, so a case that holds and a case that misses its bar are both a
verdict. Any other error, and a skip, is a case that no longer runs - a failed
assertion that is not the bar's own included, since a case can refuse what it is
built from before the model is asked.

One case of each file does have to hold: the one the prepared answer was written
for, which no answer that went unread would satisfy. An eval that can no longer
read what it is told misses its bars in good order, and would pass otherwise.

Not covered: what a case hands a tool. The answer comes on the model's first
turn, so no tool is ever called, and the logs, the diffs and the rollouts a case
prepares for a later read are never read.

Run from a throwaway copy of `tests/` and the root `pyproject.toml`, as they
stand and not as they were last committed. The evals file their samples under
the repository root they find themselves in (`tests/framework/pooling.py`), and
a prepared answer must never join the ones that were paid for. The workspace's
packages are the checkout's own.

Nothing here can spend: the model's address is the double's, on this machine,
and the key is no key.

    uv run python scripts/rehearse_evals.py

Exits 0 when every case came to a verdict, and 1 with each that did not.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Final, NamedTuple
from xml.etree import ElementTree

import httpx2
import uvicorn
from anthropic_double.server import app

THE_REPOSITORY: Final = Path(__file__).resolve().parents[1]

# What the copy holds: the suites, and the configuration pytest reads.
THE_SUITES: Final = "tests"
THE_CONFIGURATION: Final = "pyproject.toml"

# The one eval that asks no model, which `nox -s grade_fixes` runs.
THE_FREE_EVAL: Final = "tests/eval/test_recorded_fixes_hold_up.py"
THE_EVALS: Final = "tests/eval/test_*.py"

# How a case ends: pytest's JUnit report has one of these inside a case that did
# not pass.
FAILURE: Final = "failure"
ERROR: Final = "error"
SKIPPED: Final = "skipped"

# What a missed bar says, in the words of the testkit's `at_least`, which every
# score goes through - so with one sample a case, a miss always says this. Looked
# for anywhere in the message, since a case with several bars checks them through
# `all_of`, whose own line comes first. Reworded there, it matches nothing here,
# and every miss is reported.
A_MISSED_BAR: Final = "Expected at least 1 of 1 to pass"

STARTING_TIMEOUT_SECONDS: Final = 60.0
SECONDS_BETWEEN_LOOKS: Final = 0.05
A_REQUEST_TIMEOUT_SECONDS: Final = 10.0


def _answered(tool: str, given: dict[str, Any]) -> dict[str, Any]:
    """The Messages API's answer that calls `tool` with `given`."""
    return {
        "id": "msg_prepared", "type": "message", "role": "assistant", "model": "prepared",
        "stop_reason": "tool_use", "stop_sequence": None,
        "content": [{"type": "tool_use", "id": "toolu_prepared", "name": tool, "input": given}],
        "usage": {"input_tokens": 1, "output_tokens": 1,
                  "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    }


class Prepared(NamedTuple):
    """The one answer a file's cases are all given, and the case that holds only
    where that answer was read."""

    answer: dict[str, Any]
    held_by: str


# One for each file that asks the real model. A new paid eval needs one here, and
# `main` refuses to run without it.
THE_PREPARED: Final[dict[str, Prepared]] = {
    # An answer nobody can read is taken as `other`, so this is anything else.
    "tests/eval/test_intent_eval.py": Prepared(
        _answered("submit_meaning", {"meaning": "resolve"}),
        "a-fix-made-by-hand-is-resolve"),
    "tests/eval/test_answering_eval.py": Prepared(
        _answered("submit_answer", {"answer": "The takings fell short by 4,486.73 USD.",
                                    "rests_on": ["T26"], "record_is_silent": False}),
        "the-money-lost-is-the-postmortems"),
    "tests/eval/test_grounding_judge_eval.py": Prepared(
        _answered("judge_claims", {"supported": [], "flags": [
            {"quote": "spend_summary.py:52", "why": "The record says line 47.", "rows": []}]}),
        "a-wrong-number-is-flagged"),
    # A chain left as it was handed is what an unread answer gives, so this one
    # moves two steps: back into order, where they were handed scrambled.
    "tests/eval/test_ordering_eval.py": Prepared(
        _answered("order_chain", {"order": [1, 3, 2, 4]}),
        "flag-toggle-red-herring-scrambled"),
    "tests/eval/test_investigator_eval.py": Prepared(
        _answered("final_answer", {"hypotheses": [{
            "summary": "The flag checkout-v2 was switched on just before errors rose.",
            "failure_mode": "feature-flag-toggle", "confidence": 0.9,
            "supporting_evidence": [{"claim": "checkout-v2 switched on", "at": None}],
            "subject": "checkout-v2", "from_state": "off", "to_state": "on",
            "faulting_service": None
        }]}),
        "test_a_flag_toggled_on_before_the_error_spike_is_identified")
}


class Rehearsed(NamedTuple):
    """One file's cases: those that held, by name, how many missed their bar, and
    each that came to no verdict, with what it ended in."""

    held: list[str]
    missed: int
    broken: list[str]


def main() -> int:
    paid = {path.relative_to(THE_REPOSITORY).as_posix() for path in THE_REPOSITORY.glob(THE_EVALS)}
    unprepared = paid - {THE_FREE_EVAL} - THE_PREPARED.keys()
    gone = THE_PREPARED.keys() - paid

    if unprepared or gone:
        for file in sorted(unprepared):
            print(f"FAILED {file} has no prepared answer in {Path(__file__).name}")
        for file in sorted(gone):
            print(f"FAILED {file} has a prepared answer and is not there")
        return 1

    failures = []

    with _a_copy_of_the_suites() as copy, _the_double() as model:
        for file, prepared in THE_PREPARED.items():
            rehearsed = _rehearsed(file, prepared.answer, copy=copy, model=model)
            print(f"{file}: {len(rehearsed.held)} held, {rehearsed.missed} missed, "
                  f"{len(rehearsed.broken)} came to no verdict", flush=True)
            failures += [f"{file}: {broken}" for broken in rehearsed.broken]
            if not any(prepared.held_by in held for held in rehearsed.held):
                failures.append(f"{file}: {prepared.held_by} did not hold on the answer "
                                f"written for it, so nothing shows that answer was read")

    for failure in failures:
        print(f"FAILED {failure}")

    return 1 if failures else 0


def _rehearsed(file: str, answer: dict[str, Any], *, copy: Path, model: str) -> Rehearsed:
    """Every case of `file`, one sample each, answered with `answer` every time
    the model is asked."""
    httpx2.post(f"{model}/double-control/reset",
                timeout=A_REQUEST_TIMEOUT_SECONDS).raise_for_status()
    httpx2.post(f"{model}/double-control/seed", json={"body": answer, "repeat": None},
                timeout=A_REQUEST_TIMEOUT_SECONDS).raise_for_status()

    report = copy / "report.xml"
    report.unlink(missing_ok=True)
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", file, "-q", "--no-header", "--tb=short",
         "-p", "no:cacheprovider", f"--junitxml={report}"],
        cwd=copy, check=False, capture_output=True, encoding="utf-8", errors="replace",
        env={**os.environ,
             "ANTHROPIC_BASE_URL": model,
             "ANTHROPIC_API_KEY": "the-double-never-reads-this",
             "EVAL_RUNS_PER_CASE": "1",
             "PYTHONIOENCODING": "utf-8"}
    )

    if not report.exists():
        return Rehearsed([], 0, [f"pytest wrote no report:\n{ran.stdout}{ran.stderr}"])

    return _read(report)


def _read(report: Path) -> Rehearsed:
    held = []
    missed = 0
    broken = []

    for case in ElementTree.parse(report).iter("testcase"):
        ending = next((found for kind in (ERROR, SKIPPED, FAILURE)
                       if (found := case.find(kind)) is not None), None)
        name = case.get("name", "")
        if ending is None:
            held.append(name)
            continue

        said = ending.get("message", "")
        if ending.tag == FAILURE and A_MISSED_BAR in said:
            missed += 1
        else:
            broken.append(f"{name} ended in [{ending.tag}]: {said}\n"
                          f"{ending.text or ''}")

    return Rehearsed(held, missed, broken)


@contextmanager
def _a_copy_of_the_suites() -> Generator[Path]:
    """`tests/` and the root `pyproject.toml` as they are on disk, in a folder
    that goes when the rehearsal ends."""
    with tempfile.TemporaryDirectory(prefix="argus-evals-") as folder:
        copy = Path(folder)
        shutil.copytree(THE_REPOSITORY / THE_SUITES, copy / THE_SUITES,
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(THE_REPOSITORY / THE_CONFIGURATION, copy / THE_CONFIGURATION)

        yield copy


@contextmanager
def _the_double() -> Generator[str]:
    """The Anthropic double on a port the operating system picks, for as long as
    the block runs, as its base URL.

    Raises where it does not start: a rehearsal of no model would find every
    case broken, for a reason that is not the case's.
    """
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + STARTING_TIMEOUT_SECONDS

    while not server.started:
        if not thread.is_alive() or time.monotonic() >= deadline:
            raise RuntimeError("The Anthropic double did not start, so no eval was rehearsed.")
        time.sleep(SECONDS_BETWEEN_LOOKS)

    port = server.servers[0].sockets[0].getsockname()[1]

    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join()


if __name__ == "__main__":
    sys.exit(main())
