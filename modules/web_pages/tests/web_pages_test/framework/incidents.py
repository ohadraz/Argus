"""Incidents staged whole, for the cases about everything a page can hold."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Final

import psycopg
from core import to_iso, utc_now
from core.models import Alert
from core.stored import NOT_RECORDED
from evidence_contract import ChangeEvent, ChangeKind, DatedEntry, FlagChange, MetricBucket
from incident_events import (
    ChangesRetrieved,
    FlagChangesRetrieved,
    LogsRetrieved,
    MetricsRetrieved,
)
from incident_record import Run
from incident_record.repository import events, incidents, postmortems, runs
from investigation_contract import ChannelReading
from postgres import connect_from_env
from postmortem_contract import (
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    CitedChange,
    CitedEvidence,
    PostmortemDocument,
    TimelineEntry,
    TimelineMarker,
)

from web_pages_test.framework.sections import (
    a_detection,
    a_hypothesis_weighed,
    a_timed_entry,
    an_action_step,
    as_an_earlier_release_left_it,
    some_evidence,
)

DONT_CARE_ALERT: Final = Alert(service="dont-care-service", alert_name="DontCareAlert")
DONT_CARE_WORDS: Final = "dont care"
DONT_CARE_WORKER: Final = "dont-care-worker"
A_GENEROUS_LEASE: Final = timedelta(minutes=5)
SOME_MINUTE: Final = datetime(2026, 10, 11, 14, 11, tzinfo=UTC)
THE_MINUTE_AFTER: Final = SOME_MINUTE + timedelta(minutes=1)
SOME_REACH: Final = timedelta(minutes=5)
SOME_PROCESS_STARTED_AT: Final = 1_756_000_000.0
A_REPLACEMENT_STARTED_AT: Final = THE_MINUTE_AFTER.timestamp()

# One label for each of the postmortem's tables, so each has a row to head.
THE_LABELS_IT_CITES_BY: Final = ["A1", "C1", "M1", "T1", "P1", "L1", "D1", "S1", "R1", "U1",
                                 "Q1"]
THE_NUMBER_OF_AN_ACTION_ITEM: Final = "AI-1"


def an_incident_waiting_for_a_worker(opened_at: datetime | None = None) -> str:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=opened_at or utc_now())
        runs.enqueue(conn, incident_id)

        return incident_id


def a_worker_takes_the_run() -> Run:
    """The one run that is waiting, taken as a worker takes it."""
    with connect_from_env() as conn:
        taken = runs.claim(conn, DONT_CARE_WORKER, A_GENEROUS_LEASE)

    if taken is None:
        raise AssertionError("Expected a run waiting to be taken, there was none.")

    return taken


def argus_is_done_with(the_run: Run) -> None:
    with connect_from_env() as conn:
        runs.finish(conn, the_run)


def an_incident_with_every_table(*,
                                 alerted_at: datetime = SOME_MINUTE,
                                 broken: tuple[datetime, datetime] | None = None,
                                 by_an_earlier_release: bool = False) -> str:
    """An incident that read one of everything, and a postmortem with a row in
    every table it can have. Its head is dated by when the service was `broken`,
    from and to, and by when it was alerted of where nobody knows that. Written
    `by_an_earlier_release`, no section of it recorded what it came to carry since."""
    written = _a_postmortem_with_every_table(alerted_at, broken)
    opens, closes = (to_iso(SOME_MINUTE - SOME_REACH), to_iso(SOME_MINUTE + SOME_REACH))

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        for read in (
            MetricsRetrieved(incident_id=incident_id, window_start=opens, window_end=closes,
                             buckets=[_a_bucket(SOME_MINUTE, SOME_PROCESS_STARTED_AT),
                                      _a_bucket(THE_MINUTE_AFTER, A_REPLACEMENT_STARTED_AT)]),
            LogsRetrieved(incident_id=incident_id, window_start=opens, window_end=closes,
                          entries=[DatedEntry(at=SOME_MINUTE, text=f"ERROR {DONT_CARE_WORDS}")]),
            ChangesRetrieved(incident_id=incident_id, window_start=opens, window_end=closes,
                             changes=[]),
            FlagChangesRetrieved(incident_id=incident_id,
                                 changes=[FlagChange(flag="dont-care-flag", enabled=True,
                                                     occurred_at=SOME_MINUTE)],
                                 window_start=NOT_RECORDED,
                                 window_end=NOT_RECORDED)
        ):
            events.record(conn, read)
        postmortems.record(conn, incident_id,
                           (as_an_earlier_release_left_it(written) if by_an_earlier_release
                            else written),
                           at=utc_now())

    return incident_id


def _a_bucket(minute: datetime, process_started_at: float) -> MetricBucket:
    return MetricBucket(bucket_id=minute, error_rate=0.2, p50_ms=120, p95_ms=240,
                        p99_ms=420, request_volume=200, memory_used_bytes=440 * 1024**2,
                        process_start_time_seconds=process_started_at, cpu_used_cores=0.77,
                        cpu_limit_cores=3.0)


def _a_postmortem_with_every_table(alerted_at: datetime,
                                   broken: tuple[datetime, datetime] | None
                                   ) -> PostmortemDocument:
    said, candidate, step, line, changed, logged, deployed, read, ran, used, measured = (
        THE_LABELS_IT_CITES_BY)

    return PostmortemDocument(
        root_cause=None,
        executive_summary=None,
        customer_loss_estimate=None,
        estimate_currency=None,
        engineer_minutes=None,
        responders=None,
        tokens_spent=None,
        assumptions=[],
        detection=a_detection(alerted_at=alerted_at, rule=None, onset_at=None, gap=None,
                              said=_evidence(said)),
        hypotheses=[a_hypothesis_weighed(summary=DONT_CARE_WORDS, confidence=None,
                                         result=DONT_CARE_WORDS, label=candidate)],
        resolution=[an_action_step(at=SOME_MINUTE, action=DONT_CARE_WORDS, by=DONT_CARE_WORDS,
                                   has_a_way_back=True, outcome=DONT_CARE_WORDS, label=step)],
        timeline=[a_timed_entry(at=SOME_MINUTE, who=DONT_CARE_WORDS, text=DONT_CARE_WORDS,
                                label=line),
                  *([_a_marker(TimelineMarker.IMPACT_BEGINS, broken[0]),
                     _a_marker(TimelineMarker.IMPACT_ENDS, broken[1])] if broken else [])],
        action_items=[ActionItem(number=THE_NUMBER_OF_AN_ACTION_ITEM, text=DONT_CARE_WORDS,
                                 type=ActionItemType.PREVENT, owner=None, tracking=None,
                                 status=ActionItemStatus.OPEN)],
        changes_read=[_a_change(changed)],
        log_messages_read=[_evidence(logged)],
        deployment_changes_read=[_evidence(deployed)],
        code_read=[_evidence(read)],
        as_it_ran_read=[_evidence(ran)],
        uses_outside_read=[_evidence(used)],
        cause_measured=[_evidence(measured)],
        deploys_reading=ChannelReading.READ,
        flags_reading=ChannelReading.READ,
        logs_reading=ChannelReading.READ
    )


def _a_marker(marker: TimelineMarker, at: datetime) -> TimelineEntry:
    return a_timed_entry(at=at, who=None, text=DONT_CARE_WORDS, marker=marker)


def _evidence(label: str) -> CitedEvidence:
    return some_evidence(label=label, text=DONT_CARE_WORDS)


def _a_change(label: str) -> CitedChange:
    return CitedChange(label=label,
                       change=ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                          occurred_at=SOME_MINUTE,
                                          reference=DONT_CARE_WORDS, summary=DONT_CARE_WORDS),
                       short_reference=DONT_CARE_WORDS)


def a_running_incident() -> str:
    """An incident just opened and nothing done about it yet, as its id."""
    with connect_from_env() as conn:
        return incidents.create(conn, DONT_CARE_ALERT, at=utc_now())


def with_no_readable_alert(conn: psycopg.Connection, incident_id: str) -> None:
    """An empty object where the incident's alert was, missing the service and the
    name every alert has. By hand after the repository wrote it, since the
    repository writes nothing it cannot read."""
    conn.execute("UPDATE incident SET alert_payload = '{}' WHERE id = %s", (incident_id,))
