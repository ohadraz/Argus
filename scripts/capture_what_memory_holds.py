"""What long-term memory is filed with and asked with, captured from a running suite.

The memory floor (`incident_memory_similarity_floor`) decides which earlier
incidents a walk is told about, and it can only be set from the texts recall
really compares: what a later incident asks with, against what an earlier one
was filed under. Neither survives an e2e run - each case empties every table as
it ends - so this reads them while the suite runs, beside one
`nox -s "e2e_replay(mode='both')"`, and keeps them.

Two sides, as recall has them:

- **asked with**: each round's best candidate, rebuilt through the shipped
  `what_it_looked_like` from the incident's alert. Every round, not the first
  alone, because recall is asked once per round with that round's best answer
  (`orchestrator.walk.investigating`), and a query made after a round was
  refuted is a query recall really makes.
- **filed under**: the record's `described_as`, read as filed - the alert and the
  hypothesis the walk ended on, which is not the one it began with.

Each incident is labelled by the scenario the shop was staging when it was first
seen, read from the shop itself (`/scenario/status`) - never by its alert, which
most cases share, or by its record, which is Argus's own conclusion and wrong
exactly where a walk concluded wrongly.

Polled well under a second apart: a case empties its tables as it ends, and a
walk files its record at its very end, so a slower poll would lose records and
read the loss as a smaller sample. So the run ends by naming every incident seen
whose record was never captured, beside whether any of its actions reached an
outcome - an incident with none files nothing, and its absence is no miss.

Free: it reads the stack's postgres and the shop, and spends nothing. Stops on
Ctrl+C, or by itself once the stack has been gone for `--gone-for` seconds.
Writes `.e2e-reports/memory-sample.json` after every change, so a run cut short
keeps what it saw. Run as a module from the repository's root:

    uv run python -m scripts.capture_what_memory_holds
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx
import psycopg
from incident_memory.composing import VERDICTS_THAT_JUDGE_AN_ACTION
from incident_memory.describing import what_it_looked_like
from incident_record.repository import hypotheses, incidents
from postgres import DatabaseSettings

REPO_ROOT = Path(__file__).resolve().parents[1]
THE_SAMPLE = REPO_ROOT / ".e2e-reports" / "memory-sample.json"

# The shop, where the e2e stack serves it (`tests/e2e/framework/argus.py`).
THE_SHOP = "http://localhost:8080"

# Well under a second: a record lives from the walk's last node to the case's
# teardown, and the teardown's own waits are half a second apart.
POLL_SECONDS = 0.2

# How long the stack may be unreachable before the run counts as over.
GONE_FOR_SECONDS = 120.0


@dataclass
class Query:
    """One round's best candidate, as recall was asked with it."""

    number: int
    text: str


@dataclass
class Seen:
    """One incident, as much of it as recall reads."""

    incident_id: str
    scenario: str | None
    service: str
    alert_name: str
    # The alert's own words alone, as both texts begin - what a measurement
    # without the prefix takes off the front of each.
    alert_said: str
    queries: dict[int, Query] = field(default_factory=dict)
    filed_as: str | None = None
    actions_judged: int = 0


def main() -> None:
    """Polls until the stack is gone, keeping each incident's two sides."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gone-for", type=float, default=GONE_FOR_SECONDS)
    arguments = parser.parse_args()

    seen: dict[str, Seen] = {}
    # None until the stack first answers: it is waited for as long as it takes
    # to come up, and counted as gone only once it has been here.
    last_reached: float | None = None
    database = DatabaseSettings().database_url

    try:
        while last_reached is None or time.monotonic() - last_reached < arguments.gone_for:
            try:
                if _one_look(database, seen):
                    _written(seen)
                last_reached = time.monotonic()
            # `psycopg.Error` whole: a database whose schema job has not run yet
            # has no tables, which is starting up too.
            except (psycopg.Error, httpx.TransportError, KeyError, ValueError) as failed:
                # Said once the stack has answered: before that, failing to
                # reach it is what starting up looks like.
                if last_reached is not None:
                    print(f"a look failed: {failed!r}", flush=True)

            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        pass

    _written(seen)
    _the_misses_said(seen)


def _one_look(database: str, seen: dict[str, Seen]) -> bool:
    """One poll: the shop's scenario, then every incident's two sides. True
    where anything new was kept."""
    scenario = httpx.get(f"{THE_SHOP}/scenario/status", timeout=2.0).json()["active_scenario"]
    changed = False

    with psycopg.connect(database, connect_timeout=2) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM incident")
            ids = [str(incident_id) for (incident_id,) in cursor.fetchall()]

        for incident_id in ids:
            if incident_id not in seen:
                incident = incidents.get(conn, incident_id)

                if incident is None:
                    continue

                seen[incident_id] = Seen(incident_id=incident_id,
                                         scenario=scenario,
                                         service=incident.alert.service,
                                         alert_name=incident.alert.alert_name,
                                         alert_said=what_it_looked_like(incident.alert, None))
                print(f"seen {incident_id} [{scenario}]", flush=True)
                changed = True

            changed |= _the_rounds_kept(conn, seen[incident_id])

        with conn.cursor() as cursor:
            cursor.execute("SELECT incident_id, record->>'described_as' FROM incident_memory")
            for incident_id, described_as in cursor.fetchall():
                kept = seen.get(str(incident_id))

                if kept is not None and kept.filed_as != described_as:
                    kept.filed_as = described_as
                    print(f"filed {incident_id}", flush=True)
                    changed = True

            # The actions a record is filed for: a subject named and a verdict
            # that judges it (`incident_memory.composing`). Any other outcome
            # files nothing, and an incident with none is no miss.
            cursor.execute(
                "SELECT incident_id, count(*) FROM action "
                "WHERE outcome = ANY(%s) AND subject <> '' GROUP BY incident_id",
                ([verdict.value for verdict in VERDICTS_THAT_JUDGE_AN_ACTION],)
            )
            for incident_id, outcomes in cursor.fetchall():
                kept = seen.get(str(incident_id))

                if kept is not None and kept.actions_judged != outcomes:
                    kept.actions_judged = outcomes
                    changed = True

    return changed


def _the_rounds_kept(conn: psycopg.Connection[Any], kept: Seen) -> bool:
    """Each round's best candidate not yet kept, as the text recall asked with.

    A round's best is its candidate ranked first; its number says which round,
    since numbers count across rounds. The alert is read again for each, which
    is cheap and keeps the text exactly what the walk built.
    """
    incident = incidents.get(conn, kept.incident_id)

    if incident is None:
        return False

    changed = False

    for candidate in hypotheses.get_all_by_incident(conn, kept.incident_id):
        if candidate.rank == 1 and candidate.number not in kept.queries:
            kept.queries[candidate.number] = Query(
                number=candidate.number,
                text=what_it_looked_like(incident.alert, candidate)
            )
            changed = True

    return changed


def _written(seen: dict[str, Seen]) -> None:
    THE_SAMPLE.parent.mkdir(exist_ok=True)
    THE_SAMPLE.write_text(
        json.dumps([{**asdict(kept), "queries": [asdict(query) for query in
                                                 sorted(kept.queries.values(),
                                                        key=lambda query: query.number)]}
                    for kept in seen.values()], indent=2),
        encoding="utf-8"
    )


def _the_misses_said(seen: dict[str, Seen]) -> None:
    """How much was seen, and every incident whose record was never captured."""
    filed = sum(1 for kept in seen.values() if kept.filed_as is not None)
    print(f"{len(seen)} incidents seen, {filed} records captured, "
          f"written to {THE_SAMPLE}")

    for kept in seen.values():
        if kept.filed_as is None:
            why = ("no action with a subject was judged, so none was filed"
                   if kept.actions_judged == 0
                   else f"MISSED: {kept.actions_judged} action(s) with a subject were judged")
            print(f"  no record: {kept.incident_id} [{kept.scenario}] - {why}")


if __name__ == "__main__":
    main()
