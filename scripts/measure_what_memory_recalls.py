"""Where the memory floor separates incidents of one cause from incidents of another.

`incident_memory_similarity_floor` decides which earlier incidents a walk is
told about. Too low, and a walk is handed an incident of another cause and
reorders its candidates on it; too high, and the incident that already tried
the action it is about to try is never recalled. Which figure does neither is
read off a sample here rather than argued.

The sample is `.e2e-reports/memory-sample.json`, written by
`scripts/capture_what_memory_holds.py` beside one e2e replay: for each incident,
the texts recall asked with (each round's best candidate) and the text its
record was filed under. Every pair recall could make is scored - a query of one
incident against the record of another, on the same service, since recall
narrows by service before it compares - with the shipped embedder, as cosine,
which is what the store ranks by.

Each pair is same-cause or different-cause by `PLANTED_CAUSE`, the cause each
scenario plants, written here and checked by a reader - never by what Argus
concluded, which is wrong exactly where a walk was.

Run twice over: the texts as shipped, and with the alert's own words taken off
the front of both - most cases send the same alert, so the prefix pulls every
pair together, and whether it costs the floor its separation is the second
question this answers. A record filed under the alert alone has nothing left
without it and is left out of that run, and said to be.

Free: the embedder runs in this process. Rows go to
`measurements/what_memory_recalls.tsv`. Run as a module from the repository's
root, since it reads the suite's own measuring helpers:

    uv run python -m scripts.measure_what_memory_recalls
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from embedding_fastembed import an_embedder
from incident_memory.settings import IncidentMemorySettings

from tests.framework.measuring import the_measurement_of

REPO_ROOT = Path(__file__).resolve().parents[1]
THE_SAMPLE = REPO_ROOT / ".e2e-reports" / "memory-sample.json"
WHAT_THIS_MEASURES = "what_memory_recalls"

# The floors swept, as the design set them.
CANDIDATE_FLOORS = tuple(round(0.40 + 0.05 * step, 2) for step in range(11))

# What each scenario of the shop plants, at the grain a responder means by "the
# same incident again": what is wrong in the shop and the change that made it
# so. Read from the shop's own `scenarios.py`; where two scenarios share a
# label, the reason is beside it.
PLANTED_CAUSE: dict[str, str] = {
    # The monthly-spend flag on, failing account pages with nothing bought this
    # month, and its revert ending it. The statement panel is the same flag
    # breaking the same pages; the unreachable platform's flag is what ends it,
    # with a revision beside it that cannot be returned.
    "feature-flag-toggle": "monthly-spend flag on",
    "monthly-statement-panel": "monthly-spend flag on",
    # The same flag, and its revert refuted: its record demotes the very revert
    # that ends the three above, so recalling it from them is a false friend.
    "flag-revert-leaves-a-flap": "monthly-spend flag on, revert does not hold",
    "control-plane-unreachable": "monthly-spend flag on",
    # The fallback flag off, exposing the same path; in the competing changes
    # the feature flag beside it is the coincidence.
    "fallback-disabled": "fallback flag off",
    "competing-flag-changes": "fallback flag off",
    # The flag is the herring and the shop names no cause of its own.
    "flag-toggle-red-herring": "unexplained, flag a herring",
    "slow-canary-rollout": "typical-purchase flag on, slow",
    "resource-leak": "memory leak",
    "upstream-dependency-failure": "payment provider down",
    "pricing-service-degraded": "io-pricing slow",
    "cache-misconfigured": "cache port moved by a deployment",
    "bad-deployment": "slow revision deployed",
    "cpu-saturation": "demand above capacity",
    "autoscaler-flapping": "autoscaler scale-down window zero",
    "half-finished-rollout": "rollout paused between two cache shapes",
    # The same fault reached two ways - and which change to undo is the whole
    # difference, so they are two causes.
    "silent-data-corruption": "monthly total not carried, by a flag",
    "monthly-totals-falling-behind": "monthly total not carried, by a deployment",
    # The same failover, dated and undated.
    "cache-failed-over": "stale cache after a failover",
    "cache-failed-over-undated": "stale cache after a failover",
    # The same port renamed and the scraper not, and two causes by the rule
    # above: the blind spot ends on a rollback, and the drift must not be rolled
    # back - the scrape config goes forward.
    "monitoring-blind-spot": "metrics port renamed, rolled back",
    "monitoring-configuration-drift": "metrics port renamed on purpose, scraper rolled forward",
    "categoriser-model-upgraded": "categoriser upgraded",
    "scorer-replica-rescheduled": "scorer moved to a rounding GPU"
}


@dataclass(frozen=True)
class Pair:
    """One query against one record, and what decides which group it is in."""

    asking: str
    filed: str
    asking_scenario: str
    filed_scenario: str
    same_cause: bool
    score: float


def main() -> None:
    """Scores the sample both ways and says where each floor falls."""
    sample = json.loads(THE_SAMPLE.read_text(encoding="utf-8"))
    labelled, unlabelled = _labelled(sample)

    print(f"{len(sample)} incidents, {len(labelled)} labelled; "
          f"{sum(1 for seen in labelled if seen['filed_as'])} with a record, "
          f"{sum(len(seen['queries']) for seen in labelled)} queries.")

    for seen in unlabelled:
        print(f"  unlabelled: {seen['incident_id']} [{seen['scenario']}]")

    embed = an_embedder(IncidentMemorySettings().incident_memory_embedding_model)
    rows: list[dict[str, object]] = []

    for variant, prefixed in (("as shipped", True), ("without the alert", False)):
        pairs = _scored(labelled, embed, prefixed=prefixed)
        rows.extend(_said(variant, pairs))

    print(f"\nrecorded to {the_measurement_of(WHAT_THIS_MEASURES, rows)}")


def _labelled(sample: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The incidents whose scenario has a planted cause, and the rest."""
    labelled = [seen for seen in sample if seen["scenario"] in PLANTED_CAUSE]
    unlabelled = [seen for seen in sample if seen["scenario"] not in PLANTED_CAUSE]

    return labelled, unlabelled


def _without_the_alert(text: str, alert_said: str) -> str:
    """The text with the alert's own words taken off its front, which is where
    `what_it_looked_like` puts them."""
    if not text.startswith(alert_said):
        raise AssertionError(f"Expected the text to begin with [{alert_said}], and it is [{text}].")

    return text[len(alert_said):].lstrip("\n")


def _scored(labelled: list[dict[str, Any]], embed: Any, *, prefixed: bool) -> list[Pair]:
    """Every pair recall could make: a query of one incident against the record
    of another on the same service."""
    def text(said: str, seen: dict[str, Any]) -> str:
        return said if prefixed else _without_the_alert(said, seen["alert_said"])

    asking = [(seen, text(query["text"], seen)) for seen in labelled for query in seen["queries"]]
    filed = [(seen, text(seen["filed_as"], seen)) for seen in labelled if seen["filed_as"]]
    left_out = [seen["incident_id"] for seen, said in filed if not said]

    if left_out:
        print(f"\n{len(left_out)} record(s) filed under the alert alone, left out without it: "
              f"{left_out}")

    filed = [(seen, said) for seen, said in filed if said]
    vectors = dict(zip([said for _, said in asking + filed],
                       embed([said for _, said in asking + filed]), strict=True))

    return [
        Pair(asking=asked, filed=held,
             asking_scenario=query_seen["scenario"], filed_scenario=record_seen["scenario"],
             same_cause=(PLANTED_CAUSE[query_seen["scenario"]]
                         == PLANTED_CAUSE[record_seen["scenario"]]),
             score=sum(a * b for a, b in zip(vectors[asked], vectors[held], strict=True)))
        for query_seen, asked in asking
        for record_seen, held in filed
        if query_seen["incident_id"] != record_seen["incident_id"]
        and query_seen["service"] == record_seen["service"]
    ]


def _said(variant: str, pairs: list[Pair]) -> list[dict[str, object]]:
    """Each group's spread, the sweep, and the floor the rule picks - with every
    different-cause pair that floor admits, by name."""
    same = sorted(pair.score for pair in pairs if pair.same_cause)
    different = sorted(pair.score for pair in pairs if not pair.same_cause)
    one_scenario = sum(1 for pair in pairs if pair.same_cause
                       and pair.asking_scenario == pair.filed_scenario)

    print(f"\n=== {variant}: {len(pairs)} pairs ===")
    print(f"same cause      {len(same):>5} pairs ({one_scenario} of them one scenario "
          f"against itself) {_spread(same)}")
    print(f"different cause {len(different):>5} pairs {_spread(different)}")
    print(f"same-cause pairs by cause: {_by_cause(pairs)}")

    print("\nfloor  keeps of same  admits of different")
    rows: list[dict[str, object]] = []

    for floor in CANDIDATE_FLOORS:
        kept = sum(1 for score in same if score >= floor)
        admitted = sum(1 for score in different if score >= floor)
        print(f" {floor:.2f}   {kept:>5} of {len(same):<5} {admitted:>5} of {len(different)}")
        rows.append({
            "variant": variant,
            "floor": f"{floor:.2f}",
            "in_use": floor == IncidentMemorySettings().incident_memory_similarity_floor,
            "same_cause_kept": kept,
            "same_cause_pairs": len(same),
            "different_cause_admitted": admitted,
            "different_cause_pairs": len(different)
        })

    if same:
        floor = same[0]
        friends = sorted((pair for pair in pairs if not pair.same_cause and pair.score >= floor),
                         key=lambda pair: -pair.score)
        print(f"\nhighest floor keeping every same-cause pair: {floor:.3f} - "
              f"admitting {len(friends)} different-cause pair(s)")

        for pair in friends:
            print(f"  {pair.score:.3f}  asked from [{pair.asking_scenario}] "
                  f"recalls [{pair.filed_scenario}]")

        weakest = min((pair for pair in pairs if pair.same_cause), key=lambda pair: pair.score)
        print(f"weakest same-cause pair: {weakest.score:.3f} "
              f"[{weakest.asking_scenario}] -> [{weakest.filed_scenario}]")
        print(f"  asked:  {weakest.asking!r}")
        print(f"  filed:  {weakest.filed!r}")

    return rows


def _spread(scores: list[float]) -> str:
    if not scores:
        return "none"

    return (f"min {scores[0]:.3f}  median {statistics.median(scores):.3f}  "
            f"max {scores[-1]:.3f}")


def _by_cause(pairs: list[Pair]) -> dict[str, int]:
    counted: dict[str, int] = {}

    for pair in pairs:
        if pair.same_cause:
            cause = PLANTED_CAUSE[pair.asking_scenario]
            counted[cause] = counted.get(cause, 0) + 1

    return dict(sorted(counted.items(), key=lambda item: -item[1]))


if __name__ == "__main__":
    main()
