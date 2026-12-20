"""What a page says by a colour, a mark or a tooltip, said in words as well.

A colour is nothing to somebody who cannot see it, and a tooltip opens only
under a mouse. So the words are read off the text of the page a browser builds,
where an attribute does not count.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Final
from xml.etree.ElementTree import Element

import html5lib
import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import to_iso, utc_now
from core.events import IncidentEvent, LogsRetrieved, MetricsRetrieved
from core.models import (
    Alert,
    Detection,
    MetricBucket,
    PostmortemDocument,
    ReviewCriterion,
)
from incident_record.repository import events, incidents, postmortems
from postgres import connect_from_env

from web_app_test.framework.reading import page_at

DONT_CARE_ALERT: Final = Alert(service="dont-care-service", alert_name="DontCareAlert")
SOME_MINUTE: Final = datetime(2026, 10, 11, 14, 11, tzinfo=UTC)
THE_MINUTE_AFTER: Final = SOME_MINUTE + timedelta(minutes=1)
SOME_REACH: Final = timedelta(minutes=5)
AN_ORDINARY_ERROR_RATE: Final = 0.0
AN_ELEVATED_ERROR_RATE: Final = 0.2
SOME_STAMP: Final = to_iso(SOME_MINUTE)
SOME_LOG_LINE: Final = f"{SOME_STAMP} ERROR some payment was refused"
SOME_LOG_LINE_WITH_NO_STAMP: Final = "ERROR some payment was refused"

AN_INCIDENTS_PAGE: Final = "/incidents/{}"
A_POSTMORTEM: Final = "/incidents/{}/postmortem"

A_MINUTE_OF_THE_METRICS: Final = ".//tr[@data-bucket]"
A_LOG_LINE: Final = ".//tr[@data-level]"
A_CHECK_OF_THE_REVIEW: Final = ".//li[@data-met]"


@pytest.mark.component
def test_an_elevated_minute_is_said_to_be_one_and_no_other_is() -> None:
    incident_id = _an_incident_that_read(_metrics(
        _a_bucket(SOME_MINUTE, AN_ORDINARY_ERROR_RATE),
        _a_bucket(THE_MINUTE_AFTER, AN_ELEVATED_ERROR_RATE)
    ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(AN_INCIDENTS_PAGE.format(incident_id))
        ) \
        .then(
            _each(A_MINUTE_OF_THE_METRICS, "elevated", said=[False, True])
        )


@pytest.mark.component
def test_a_log_line_is_said_with_the_whole_stamp_it_was_written_with() -> None:
    # A line with no stamp is listed first, and says nothing in its place.
    incident_id = _an_incident_that_read(_logs(SOME_LOG_LINE_WITH_NO_STAMP, SOME_LOG_LINE))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(AN_INCIDENTS_PAGE.format(incident_id))
        ) \
        .then(all_of(
            _each(A_LOG_LINE, SOME_STAMP, said=[False, True]),
            _each(A_LOG_LINE, "None", said=[False, False])
        ))


@pytest.mark.component
@pytest.mark.parametrize("met, meaning", [
    (True, "met:"), (False, "not met:"), (None, "for a person:")
], ids=["met", "not-met", "left-for-a-person"])
def test_a_check_of_the_review_says_what_its_mark_means(*, met: bool | None,
                                                        meaning: str) -> None:
    some_criterion = "the cause is named"
    incident_id = _an_incident_reviewed_by(ReviewCriterion(criterion=some_criterion, met=met))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(A_POSTMORTEM.format(incident_id))
        ) \
        .then(
            _the_one_check_is_heard_as(f"{meaning} {some_criterion}")
        )


def _an_incident_that_read(read: IncidentEvent) -> str:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        events.record(conn, read.model_copy(update={"incident_id": incident_id}))

    return incident_id


def _an_incident_reviewed_by(check: ReviewCriterion) -> str:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        postmortems.record(conn, incident_id, _a_postmortem_reviewed_by(check), at=utc_now())

    return incident_id


def _metrics(*buckets: MetricBucket) -> MetricsRetrieved:
    return MetricsRetrieved(incident_id="", window_start=to_iso(SOME_MINUTE - SOME_REACH),
                            window_end=to_iso(SOME_MINUTE + SOME_REACH), buckets=list(buckets))


def _logs(*lines: str) -> LogsRetrieved:
    return LogsRetrieved(incident_id="", window_start=to_iso(SOME_MINUTE - SOME_REACH),
                         window_end=to_iso(SOME_MINUTE + SOME_REACH), lines=list(lines))


def _a_bucket(minute: datetime, error_rate: float) -> MetricBucket:
    return MetricBucket(bucket_id=to_iso(minute), error_rate=error_rate, p50_ms=120, p95_ms=240,
                        p99_ms=420, request_volume=200, memory_used_bytes=440 * 1024**2,
                        process_start_time_seconds=1_756_000_000.0, cpu_used_cores=0.77,
                        cpu_limit_cores=3.0)


def _a_postmortem_reviewed_by(check: ReviewCriterion) -> PostmortemDocument:
    return PostmortemDocument(
        root_cause=None,
        executive_summary=None,
        customer_loss_estimate=None,
        estimate_currency=None,
        engineer_minutes=None,
        responders=None,
        tokens_spent=None,
        assumptions=[],
        detection=Detection(alerted_at=SOME_MINUTE, rule=None, onset_at=None, gap=None),
        hypotheses=[],
        resolution=[],
        timeline=[],
        action_items=[],
        review=[check]
    )


def _each(element: str, words: str, *, said: list[bool]) -> Assertion[str]:
    """Which of them say the words, in the order the page has them."""
    def assertion(page: str) -> bool:
        found = [words in _words_of(each) for each in _as_a_browser_builds(page).findall(element)]

        if found != said:
            raise AssertionError(
                f"Expected [{words}] to be said by each [{element}] as {said}, got {found}."
            )

        return True

    return assertion


def _the_one_check_is_heard_as(expected: str) -> Assertion[str]:
    """Its mark left out, as a screen reader is told to leave it."""
    def assertion(page: str) -> bool:
        heard = [" ".join(_words_of(part) for part in check if part.get("aria-hidden") != "true")
                 for check in _as_a_browser_builds(page).findall(A_CHECK_OF_THE_REVIEW)]

        if heard != [expected]:
            raise AssertionError(f"Expected one check, heard as [{expected}], got {heard}.")

        return True

    return assertion


def _words_of(element: Element) -> str:
    return " ".join("".join(element.itertext()).split())


def _as_a_browser_builds(page: str) -> Element:
    document: Element = html5lib.parse(page, namespaceHTMLElements=False)

    return document
