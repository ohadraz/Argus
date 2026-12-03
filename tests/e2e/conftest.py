from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import time
import warnings
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import httpx2
import pytest
from anthropic_double.server import DEFAULT_BASE_URL as ANTHROPIC_DOUBLE_BASE_URL
from code_host.github import GitHubReads, GitHubReadSettings
from core import get_settings
from core.embedding import collection_for
from core.models import CodeSearch
from github_double.server import DEFAULT_BASE_URL as GITHUB_DOUBLE_BASE_URL
from incident_memory.filing import UnreadableRecord, get_undelivered
from incident_record.repository import incidents
from incident_record.repository.runs import RunState
from postgres import connect_from_env
from psycopg import sql
from qdrant_client import QdrantClient
from repository_index.building import IndexSettings
from repository_index.records import get as the_index_recorded_for
from slack_double.server import DEFAULT_BASE_URL as SLACK_DOUBLE_BASE_URL
from vector_store_qdrant.settings import QdrantSettings

from tests.e2e.framework.argus import (
    ARGUS_WEB_BASE_URL,
    INVESTIGATION_TIMEOUT_SECONDS,
    JUDGE_ANTHROPIC_DOUBLE_BASE_URL,
    REQUEST_TIMEOUT_SECONDS,
    THE_INDEX_CATCHES_UP_SECONDS,
)
from tests.e2e.framework.chat import INTENT_ANTHROPIC_DOUBLE_BASE_URL
from tests.e2e.framework.worker import the_worker_resumes
from tests.e2e.framework.world import the_target_environment_was_put_back

# The one table that is not the suite's to empty. The rates are fetched from
# outside and cached here, and they do not change between cases - a teardown
# that dropped them would send the next case back out to the source for the
# same figures.
_KEPT_TABLES = ("exchange_rate",)

# Every double this suite stands up in place of somebody else's service, at its
# own address. The on-call double and the shop's stand-in are not here: they
# are the Target Environment's, and put back with it.
_THE_DOUBLES: Final = (
    ANTHROPIC_DOUBLE_BASE_URL,
    JUDGE_ANTHROPIC_DOUBLE_BASE_URL,
    INTENT_ANTHROPIC_DOUBLE_BASE_URL,
    SLACK_DOUBLE_BASE_URL,
    GITHUB_DOUBLE_BASE_URL
)

# How long a withdrawn walk may still take to stop.
#
# Withdrawal is asked before a node runs, so the wait is one node's worth: the
# node already in flight when the button was pressed runs to its own end.
# Mitigation's verification is the longest of those by the clock, but it asks
# the question inside its own wait and stops within a poll of it - which leaves
# an investigation as the longest thing that cannot be interrupted, and the
# framework already derives that bound from the settings.
#
# Derived rather than chosen, so the day a setting moves this moves with it.
# Nothing is expected to come near it: under replay a withdrawn walk stops in
# under a second, and reaching this bound is what a wedged stack looks like.
_SETTLING_TIMEOUT_SECONDS = max(
    INVESTIGATION_TIMEOUT_SECONDS,
    get_settings().mitigation_verification_timeout_seconds
)
_SETTLING_POLL_SECONDS = 0.5

# More records than one case's walks ever file, which is one per incident. Only
# whether any are waiting is asked, and which ones is what a failure names.
_AS_MANY_AS_A_CASE_FILES = 100

# Who the teardown reads what waits as: a reader that parks nothing, so a record
# the stack's deliverer parked is waiting still to it - and a case that left one
# fails loudly here rather than passing for delivered.
_A_READER_THAT_PARKS_NOTHING = "the e2e teardown"

# Set by `-- --hold`, which holds each case's world open once the case is done
# and before it is put back, so what the case left - the database, the page -
# can be read. Named in the noxfile too, which sets it; nothing reads it but
# this fixture.
_HOLD_VARIABLE = "ARGUS_E2E_HOLD"
_THE_REPOSITORY = Path(__file__).resolve().parents[2]
_THE_HOLDER = _THE_REPOSITORY / "scripts" / "hold_the_stack.py"

# Every double standing in for the model, by the role of whoever asks it, so a
# report says which of them served a recording to a question it did not answer.
_THE_MODEL_DOUBLES: Final = (
    ("walk", ANTHROPIC_DOUBLE_BASE_URL),
    ("judge", JUDGE_ANTHROPIC_DOUBLE_BASE_URL),
    ("intent", INTENT_ANTHROPIC_DOUBLE_BASE_URL)
)

# Where a run's divergence reports are written, one file per mode - read by
# `scripts/check_question_matching.py`, and uploaded by CI. Hidden, so the
# repository's blanket rule keeps it out of git.
_THE_REPORTS = _THE_REPOSITORY / ".e2e-reports"


@dataclass(frozen=True)
class _DivergenceReport:
    """Where this session reports what the model doubles were asked that their
    recordings did not answer, and what every line of it is stamped with: the
    commit the run's recordings and code are at, and whether the tree held
    anything that commit does not - a report from a dirty tree describes
    recordings and briefs no commit holds."""

    path: Path
    mode: str
    commit: str | None
    clean: bool


@pytest.fixture(scope="session")
def the_divergence_report() -> _DivergenceReport:
    """This session's divergence report, emptied as the session starts, so it
    holds this run's cases alone.

    One file per mode, so a local replay running each mode as a session of its
    own keeps every mode's lines. Never fails the session: a report that cannot
    be begun is said as a warning, and the cases run as they would without it.
    """
    mode = get_settings().code_search.value
    path = _THE_REPORTS / f"divergence-{mode}.jsonl"

    try:
        commit = _git("rev-parse", "HEAD")
        changed = _git("status", "--porcelain", "--untracked-files=no")
        _THE_REPORTS.mkdir(exist_ok=True)
        path.write_text("", encoding="utf-8")
    except (OSError, subprocess.CalledProcessError) as failure:
        warnings.warn(f"The divergence report was not begun: {failure!r}.", stacklevel=1)
        return _DivergenceReport(path, mode, None, False)

    return _DivergenceReport(path, mode, commit, changed == "")


def _git(*arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=_THE_REPOSITORY, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture(autouse=True)
def a_world_each_case_leaves_as_it_found_it(
    request: pytest.FixtureRequest,
    the_divergence_report: _DivergenceReport
) -> Iterator[None]:
    """Puts Argus and the Target Environment back the way the stack starts them.

    Every case, not only the ones that obviously dirty something. Argus now
    changes the world it investigates - it turns flags off, turns them on, and
    puts them back when a mitigation is refuted - so the state a case ends in
    is rarely the state it arranged, and rarely something the case itself can
    predict.

    A case ends when its own assertion holds, not when the walk does: the
    webhook answers as soon as the run is queued, so the walk a case started is
    usually still running while this executes. That is what the first three
    steps are about, and why they come before everything else:

    - every incident still live is withdrawn, through the same door a human
      would press. Nothing here waits for a walk to finish of its own accord,
      because a walk left running would seed itself from the next case's
      recordings and write rows the next case would read as its own;
    - the runs are then waited out. Withdrawal only marks - the walk finds out
      by reading the incident back and unwinds what it changed itself - so the
      moment the mark lands is not the moment the writing stops. Waiting is
      what lets everything below assume it is the only writer;
    - every table is emptied, `exchange_rate` excepted. What to empty is asked
      of the database rather than listed here: a list would be a second
      statement of the schema, and the day a table is added the suite would
      keep passing while quietly leaking its rows into the next case.

    Then the Target Environment, which is a state a fresh stack boots into
    rather than a quiet one: the shop's feature flag off, the kill switch on,
    and nothing recorded as having been switched. Its steps are
    `the_target_environment_was_put_back`'s, shared with the recorder so the
    two cannot drift - the recorder's own copy once missed the on-call double,
    and a page staged for one recording linked itself to the next. The order
    is the point:

    - the Target Service's scenario is reset, which ends whatever condition it
      was staging and has the last word on the flags it owns;
    - where the shop is served through its stand-in, that stand-in forgets any
      anchor a case staged and never seeded from, so the next case's seed draws
      the world its own recording saw;
    - the on-call double forgets every incident a case staged. Two cases
      paging for the same alert group stage the same key, and the one found
      first would answer for both;
    - both boot flags are put back where the stack starts them. Healthy is not
      the same state for the two of them, so this restores each to its own -
      switching everything off would leave the kill switch withdrawn and the
      shop failing for a reason nothing in the history explains;
    - every flag the environment did not boot with is deleted. The provider is
      shared with the demo, and a flag a case brought into existence is one
      somebody would have to explain in front of an audience;
    - the provider's record of which flags changed is erased. This is the one
      that would otherwise couple the cases to their order: a flag toggled in
      one case is evidence in the next, whatever state the flag itself was left
      in. It goes last because every step above is itself a change the provider
      records.
    - and then, before the doubles forget it, what each model double served -
      and which of it went to a question its recording did not answer - is
      appended to the session's divergence report. Read once every run has
      stopped, so it holds every question the case's walks asked. Report-only:
      a line that cannot be written is a warning, never the case's failure.
    - and then every double that is the suite's alone is emptied - the walk's
      model, its judge's, the intent reader's, Slack and GitHub. They are the
      parties here that are neither Argus nor the Target Environment, and each
      keeps what a case left in it: answers seeded and never asked for, a call
      held, record mode, messages posted, people staged, the branches a fix
      wrote and the pull requests it opened. A case reading "was a fix
      proposed" or "what did Slack hear" would otherwise be answered by every
      earlier case as well as its own.
    - and last, the index is waited for until it describes the deployed commit
      again. Emptying the tables took its row, and the catch-up loop rebuilds
      it in its own time - so the next case's Code-Fix would otherwise be told
      the index was never built, if it asked before the loop woke, and be
      answered differently from its recording. Waited for here rather than
      left, so every case starts as the first one does: after a pass that
      finished.

    Before any of it, the worker is resumed: a case may have paused it
    (`framework.worker`), and a suspended worker claims nothing - so a run it
    left queued would never stop, the wait below would time out on it, and every
    later case would have nobody to walk it.

    And after all of it, the case fails if any walk it started failed. A case
    asserts what it is about and stops, which is usually before its walk ends -
    so a walk that went on to fail afterwards, in a write-up refused and never
    answered again, failed inside a passing case and said so only in the
    worker's log. Read once the runs have stopped, so a walk failing in its last
    node is not missed, and raised only once the world is put back, so a failed
    walk costs its own case and never the next one.

    And it fails if a synopsis any of them wrote gave its overview up. That
    leaves a reason and lets the walk end like any other, so it too is said
    nowhere a passing case looks.

    Teardown rather than setup, so a failing case leaves nothing behind for a
    human to clear before rerunning.
    """
    yield

    the_worker_resumes()
    _every_live_incident_was_withdrawn()
    _every_run_came_to_a_stop()
    failed = _the_runs_that_failed()
    given_up = _the_synopses_given_up()
    _every_reader_caught_up()
    _every_record_was_delivered()
    # Held here, where `--hold` asks: after every run has stopped and every
    # reader has caught up, so what is held is the case finished, and before
    # the tables are emptied, which is what destroys it.
    if os.environ.get(_HOLD_VARIABLE):
        subprocess.run([sys.executable, str(_THE_HOLDER)], check=False)
    _every_table_was_emptied()
    _long_term_memory_was_forgotten()
    the_target_environment_was_put_back()
    _what_was_asked_was_reported(the_divergence_report, request.node.nodeid)
    _every_double_was_emptied()
    # Before either raise, so a case whose walk failed still hands the next one
    # an index that is current.
    _the_index_describes_what_is_deployed()

    if failed:
        raise AssertionError(
            f"Expected every walk this case started to end without failing, and "
            f"[{len(failed)}] failed: {failed}."
        )
    if given_up:
        raise AssertionError(
            f"Expected every executive synopsis this case's walks wrote to carry its "
            f"overview, and [{len(given_up)}] were given up: {given_up}."
        )


def _every_live_incident_was_withdrawn() -> None:
    """Withdraws whatever Argus is still working on, at the human's own door.

    Over HTTP rather than by calling the Orchestrator in-process: the walk to
    be stopped is running in the worker, and the endpoint is the seam that was
    built for somebody outside it to press.

    A refusal is not checked, and deliberately: the only way this asks to
    withdraw an incident that cannot be is that the walk ended between the read
    and the call, which is the outcome being asked for anyway.
    """
    with connect_from_env() as conn:
        live = [
            incident
            for incident in incidents.get_recent(conn)
            if not incident.status.is_terminal()
        ]

    for incident in live:
        httpx2.post(
            f"{ARGUS_WEB_BASE_URL}/incidents/{incident.id}/withdraw",
            timeout=REQUEST_TIMEOUT_SECONDS
        )


def _every_run_came_to_a_stop() -> None:
    """Waits until nothing is walking, and says so loudly if something still is.

    Loudly because the alternative is worse than a slow suite: a table emptied
    under a running walk is a table the walk fills back in, and the case that
    then fails is the next one, on evidence it never arranged.
    """
    deadline = time.monotonic() + _SETTLING_TIMEOUT_SECONDS

    while True:
        still_going = _the_runs_still_going()

        if not still_going:
            return

        if time.monotonic() >= deadline:
            raise AssertionError(
                f"Every incident was withdrawn, and [{len(still_going)}] run(s) "
                f"were still going [{_SETTLING_TIMEOUT_SECONDS}s] later: "
                f"{still_going}. The next case would have run against a walk "
                f"that is still writing."
            )

        time.sleep(_SETTLING_POLL_SECONDS)


def _the_runs_still_going() -> list[str]:
    """The runs a worker is walking or is about to, by id.

    Queued counts as going: a queued run is one a worker is free to claim at
    any moment, and one claimed after the tables were emptied would walk an
    incident that no longer exists.
    """
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM incident_run WHERE state = ANY(%s)",
            ([RunState.QUEUED, RunState.RUNNING],)
        )

        return [str(run_id) for (run_id,) in cursor.fetchall()]


def _the_runs_that_failed() -> list[str]:
    """Each failed run, as its incident and the reason it was failed with.

    The reason as the worker recorded it, so the case that fails here says what
    went wrong without anybody opening the worker's log.
    """
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT incident_id, failure_reason FROM incident_run WHERE state = %s",
            (RunState.FAILED,)
        )

        return [f"incident [{incident_id}]: {reason}"
                for incident_id, reason in cursor.fetchall()]


def _the_synopses_given_up() -> list[str]:
    """Each executive synopsis written without its overview, as its incident
    and the reason the overview was given up.

    An overview given up leaves its reason and lets the walk end like any
    other, so a replay whose overview no longer matches its recording passed
    every case that did not read the synopsis itself.
    """
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT incident_id, withheld_because FROM executive_synopsis "
            "WHERE overview IS NULL"
        )

        return [f"incident [{incident_id}]: {reason}"
                for incident_id, reason in cursor.fetchall()]


def _every_reader_caught_up() -> None:
    """Waits until every reader of the event log - the relay and the
    intent reader - has nothing left to do about this case.

    The wait above covers the worker, which is not the only long-lived process
    writing here. The relay and the intent reader each read the same incident on
    a poll loop of their own: a line the relay has read but not yet said is an
    `incident_reference` insert, and a message the intent reader has read but not
    yet understood is an event, that lands after the tables are emptied,
    against an incident that no longer exists. That is a foreign key violation.
    `watch_forever` is designed to fail the relay on one - so it does not merely
    lose a message, it takes the relay down for the rest of the run, and every
    later case waits for messages nobody is left to post - and the intent reader
    keeps its place in front of one and tries it again on every look, so every
    later case waits behind a message that can never be understood.

    Loudly, for the reason the runs are waited for loudly: the case that pays
    for this is a later one, on evidence it never arranged.
    """
    deadline = time.monotonic() + _SETTLING_TIMEOUT_SECONDS

    while True:
        behind = _the_lines_the_slowest_reader_has_not_reached()

        if behind == 0:
            return

        if time.monotonic() >= deadline:
            raise AssertionError(
                f"A reader was still [{behind}] line(s) behind the event log "
                f"[{_SETTLING_TIMEOUT_SECONDS}s] after every run stopped. "
                f"Emptying the tables now would kill it on a foreign key to an "
                f"incident this teardown is about to remove."
            )

        time.sleep(_SETTLING_POLL_SECONDS)


def _every_record_was_delivered() -> None:
    """Waits until every record a walk filed is in long-term memory.

    The deliverer is the last long-lived process writing about a case: it reads
    a filed record and then puts it in the store. One still on its way when the
    collection is dropped below puts it back, holding the record of a case that
    is over - and the next case's walk recalls it, from a store neither case
    mentions. Before the tables are emptied rather than before the drop: the
    rows are what this reads, and emptying them first would make a record in
    flight look delivered.

    A record is marked delivered only once the store holds it, so nothing left
    waiting means nothing left in flight. Loudly, for the reason the readers
    are waited for loudly.
    """
    model = get_settings().incident_memory_embedding_model
    deadline = time.monotonic() + _SETTLING_TIMEOUT_SECONDS

    while True:
        with connect_from_env() as conn:
            # One that cannot be read is waiting too, as its incident. Waiting
            # for the collection the stack's deliverer fills, which is the one
            # dropped below.
            waiting = [filed.incident_id if isinstance(filed, UnreadableRecord)
                       else filed.record.incident_id
                       for filed in get_undelivered(conn, limit=_AS_MANY_AS_A_CASE_FILES,
                                                    deliverer=_A_READER_THAT_PARKS_NOTHING,
                                                    embedded_with=model)]

        if not waiting:
            return

        if time.monotonic() >= deadline:
            raise AssertionError(
                f"The records of {waiting} were still waiting to be delivered "
                f"[{_SETTLING_TIMEOUT_SECONDS}s] after every run stopped. Dropping "
                f"the collection now would leave the deliverer to put them back, "
                f"for the next case to recall."
            )

        time.sleep(_SETTLING_POLL_SECONDS)


def _the_lines_the_slowest_reader_has_not_reached() -> int:
    """How far the slowest reader of the event log still is from its end.

    Counted against every cursor rather than the relay's own name, so a second
    reader added tomorrow is waited for without this being edited. A log with
    events and no cursor at all is fully behind: no reader has looked yet,
    which is not the same as having nothing to do.
    """
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT COALESCE(MAX(seq), 0) FROM incident_event")
        (published,) = cursor.fetchone() or (0,)

        cursor.execute("SELECT COALESCE(MIN(seq), 0) FROM event_cursor")
        (read,) = cursor.fetchone() or (0,)

    return max(int(published) - int(read), 0)


def _every_table_was_emptied() -> None:
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        tables = [
            name for (name,) in cursor.fetchall() if name not in _KEPT_TABLES
        ]

        if tables:
            cursor.execute(
                sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
                    sql.SQL(", ").join(sql.Identifier(table) for table in tables)
                )
            )

        conn.commit()


def _long_term_memory_was_forgotten() -> None:
    """Drops the collection this stack remembers incidents in.

    The one piece of a case's state that outlives Postgres. A record written by
    one case is a record the next case's walk recalls, which would couple two
    cases through a store neither of them mentions - and the corpus a case wants
    is the one its own `given` put there.

    Dropped rather than emptied: an absent collection reads as an empty corpus
    everywhere above the store, and the first write makes it again. Its marks
    went with the tables, emptied just before it - so no mark outlives the
    collection it says something about.
    """
    settings = get_settings()

    store = QdrantClient(url=QdrantSettings().qdrant_url)

    try:
        store.delete_collection(collection_for(settings.incident_memory_collection,
                                               settings.incident_memory_embedding_model))
    finally:
        store.close()


def _the_index_describes_what_is_deployed() -> None:
    """Waits until the index's row says its passages describe the commit the
    deployed branch points at, and says so loudly if it never does.

    The row is written only once a pass has finished (`index_repository`), so a
    row at that commit is an index that is whole. The commit is asked of the
    repository through the adapter the index reads it with, so a stack pointed
    at the real repository is waited for as one pointed at the double is.

    Not where the deployment keeps no index: under `CODE_SEARCH=grep` the loop
    records no row, and waiting for one would fail every case on a mechanism
    that stack does not have - as Code-Fix asks nothing of it there either.
    """
    settings = get_settings()

    if settings.code_search is CodeSearch.GREP:
        return

    repository = GitHubReads(GitHubReadSettings())
    deployed = repository.head_of(settings.deployed_branch)
    recipe = IndexSettings.of(settings).recipe
    deadline = time.monotonic() + THE_INDEX_CATCHES_UP_SECONDS

    while True:
        with connect_from_env() as conn:
            recorded = the_index_recorded_for(conn, repository.repository, recipe)

        indexed = recorded.indexed_sha if recorded is not None else None

        if indexed == deployed:
            return

        if time.monotonic() >= deadline:
            raise AssertionError(
                f"Expected the index to describe [{deployed}], where "
                f"[{settings.deployed_branch}] points, within "
                f"[{THE_INDEX_CATCHES_UP_SECONDS}s] of its row being emptied, and "
                f"it describes [{indexed!r}]. The next case's Code-Fix would be "
                f"told the index is not current, and answered differently from "
                f"its recording."
            )

        time.sleep(_SETTLING_POLL_SECONDS)


def _what_was_asked_was_reported(report: _DivergenceReport, case: str) -> None:
    """Appends one line to the report for `case`: per model double, every
    recording it served, and each it served to a question other than its own,
    with the parts that differed and the question asked, whole.

    Every recording served, not only those that diverged: a case's walks are
    withdrawn wherever they have got to when it ends, so two runs of it can
    serve different recordings - and a recording one run never served says
    nothing about the question the other asked it.

    One line for every case, whatever diverged, so a reader can tell a case
    whose walks asked their recordings' own questions from one that never ran.
    A double nothing is listening for is passed over, as
    `_every_double_was_emptied` passes over one, and is absent from the line.
    Never fails the case: this is a report, and a line it cannot write is said
    as a warning.
    """
    try:
        doubles: dict[str, dict[str, Any]] = {}

        for role, double in _THE_MODEL_DOUBLES:
            try:
                state = httpx2.get(
                    f"{double}/double-control/state", timeout=REQUEST_TIMEOUT_SECONDS
                )
            except httpx2.ConnectError:
                continue

            state.raise_for_status()
            held = state.json()
            doubles[role] = {
                "served": held["served"],
                "diverged": {
                    recording: {"parts": parts, "asked": held["questions_asked"][recording]}
                    for recording, parts in held["diverged"].items()
                }
            }

        line = {"case": case, "mode": report.mode, "commit": report.commit,
                "clean": report.clean, "doubles": doubles}

        with report.path.open("a", encoding="utf-8", newline="\n") as written:
            written.write(json.dumps(line, sort_keys=True) + "\n")
    # Every failure, not a list of them: whatever stops the line - a double
    # answering in a shape this does not expect included - stops only the line.
    except Exception as failure:
        warnings.warn(f"[{case}]'s divergence was not reported: {failure!r}.", stacklevel=1)


def _every_double_was_emptied() -> None:
    """Empties every double in `_THE_DOUBLES`, whether this case touched it or
    not.

    A double cleared only by the next case that seeds it is never cleared for
    a case that does not - which is every case reading Slack, and every case
    that leaves the judge or the intent reader alone.

    A double nothing is listening for is passed over: a run that reaches the
    real model, Slack or GitHub never started that one, and a double that never
    ran holds nothing to clear. Each at its own address rather than the one
    Argus was given, so a run pointed at the real Slack is never sent a reset.
    A double that answers and refuses fails the case, for the reason a stuck
    run does.
    """
    for double in _THE_DOUBLES:
        with contextlib.suppress(httpx2.ConnectError):
            httpx2.post(
                f"{double}/double-control/reset",
                timeout=REQUEST_TIMEOUT_SECONDS
            ).raise_for_status()
