"""The front door: what is happening now, as a browser gets it.

Nothing is stubbed. A request reaches the real app, reads the events the real
repository recorded against a real Postgres, and comes back as the HTML a
person watching the demo beside the shop's console would be looking at. The
assertions are on data attributes the templates carry deliberately - a page
contract - rather than on prose, which is free to change without any of these
tests having an opinion.
"""
from __future__ import annotations

from typing import Final

import httpx2
import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from core import parse_iso, to_iso, utc_now
from core.models import Alert, IncidentStatus
from evidence_contract import DatedEntry, MetricBucket, RuleReading
from fastapi.testclient import TestClient
from fix_contract import FixOutcome
from incident_events import (
    AlertAcknowledged,
    FixAttempted,
    HypothesisFormed,
    IncidentEvent,
    LogsRetrieved,
    MetricsRetrieved,
    OnsetDetected,
)
from incident_record.repository import events, incidents
from investigation_contract import FailureMode
from postgres import connect_from_env

from web_pages_test.framework.application import app
from web_pages_test.framework.assertions import (
    it_is_at_another_version_than,
    the_page_does_not_say,
    the_page_keeps_asking,
    the_page_links_to,
    the_page_says,
    the_page_shows,
)
from web_pages_test.framework.incidents import (
    a_running_incident,
    a_worker_takes_the_run,
    an_incident_waiting_for_a_worker,
    argus_is_done_with,
    with_no_readable_alert,
)
from web_pages_test.framework.reading import page_at

DONT_CARE_SERVICE = "dont-care-service"
SOME_SERVICE = "some-service"
DONT_CARE_MESSAGE = "dont care what the line said"
SOME_MESSAGE = "account page request failed"
DONT_CARE_DETAIL = "dont care what the node said"

# The first and last minutes of a read, and one between them: the window it
# asked about runs from the first to the last.
SOME_FIRST_MINUTE = "2026-08-30T10:12:00Z"
A_MINUTE_BETWEEN = "2026-08-30T10:13:00Z"
SOME_LAST_MINUTE = "2026-08-30T10:14:00Z"
# The minute the walk found the departure began: any minute would do.
DONT_CARE_ONSET = SOME_LAST_MINUTE

# The rate the page marks a minute at - the figure the shop's console reddens
# a row at - and a rate either side of it.
THE_RATE_A_MINUTE_IS_MARKED_AT = 0.05
AN_ERROR_RATE_UNDER_THE_MARK = THE_RATE_A_MINUTE_IS_MARKED_AT - 0.04
AN_ERROR_RATE_OVER_THE_MARK = THE_RATE_A_MINUTE_IS_MARKED_AT + 0.26
DONT_CARE_ERROR_RATE = 0.01

# What the service had between its replicas, and some use well inside it; a
# saturated minute uses the capacity itself.
SOME_CPU_CAPACITY = 3.0
SOME_CPU_USED = 0.77

# Two values of the paging rule's series, one per minute.
SOME_RULE_READING = 0.9
ANOTHER_RULE_READING = 0.4

# A cache answering most lookups, and one answering none - a reading, not the
# blank of a service with no cache.
SOME_HIT_RATIO = 0.87
NO_HITS = 0.0

DONT_CARE_STARTED_AT = 1_756_000_000.0
SOME_PROCESS_STARTED_AT = 1_756_000_000.0
# Its replacement, begun a minute and a half on: any later moment would do.
A_REPLACEMENT_STARTED_AT = SOME_PROCESS_STARTED_AT + 90

# Which way the paging rule's series gets worse: the page shows the series
# alike either way.
DONT_CARE_DIRECTION: Final = "below"

# The rest of a minute's figures, and of a hypothesis, that no test here reads.
DONT_CARE_ALERT_NAME = "HighErrorRate"
DONT_CARE_P50_MS = 120
DONT_CARE_P95_MS = 240
DONT_CARE_P99_MS = 420
DONT_CARE_REQUEST_VOLUME = 200
DONT_CARE_MEMORY_USED_BYTES = 440 * 1024**2
DONT_CARE_HYPOTHESIS_ID = "00000000-0000-0000-0000-0000000000aa"
DONT_CARE_SUMMARY = "dont care"
DONT_CARE_CONFIDENCE = 0.9
DONT_CARE_FLAG = "dont-care-flag"
DONT_CARE_RANK = 1
DONT_CARE_NUMBER = 1

# What the header says of an incident no worker has taken, and of one being
# worked on.
WAITING: Final = "waiting to be started"
LIVE: Final = '<span class="live">live</span>'

# What the front page says over the last incident there was.
NOTHING_NOW: Final = "Nothing is happening now"

# What a browser says it can unpack, and what a packed answer says it was packed with.
WHAT_IT_TAKES: Final = "Accept-Encoding"
HOW_IT_WAS_SENT: Final = "Content-Encoding"
COMPRESSED: Final = "gzip"


@pytest.mark.component
def test_the_front_page_says_when_nothing_is_happening() -> None:
    # Argus is idle most of the time, and a screen left open during a demo has
    # to say that rather than show an empty frame that reads as broken.
    Scenario() \
        .given(
            calling(_no_incidents_recorded)
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_shows("idle", "true")
        )


@pytest.mark.component
@pytest.mark.parametrize("asked_for", ["/now", "/incidents/{}/walk"],
                         ids=["the-front-page-s", "an-incident-s"])
def test_the_answer_to_a_poll_is_sent_compressed_to_a_browser_that_takes_it(
    asked_for: str
) -> None:
    # Each answer says the whole story again, every two seconds. Sent as it is,
    # it never arrives on a slow line in the time a poll has.
    incident_id = a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: _answered_to_a_browser_that_takes(COMPRESSED, asked_for.format(incident_id))
        ) \
        .then(
            _it_was_sent(COMPRESSED)
        )


@pytest.mark.component
def test_the_front_page_keeps_asking_so_an_incident_arrives_on_its_own() -> None:
    # Somebody opens this screen before staging the scenario. If the page only
    # showed what existed when it was opened, the incident they are waiting for
    # would never appear.
    Scenario() \
        .given(
            calling(_no_incidents_recorded)
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_keeps_asking()
        )


@pytest.mark.component
def test_the_front_page_shows_the_incident_that_has_not_finished() -> None:
    # Not simply the newest: an incident that resolved after this one opened
    # has nothing left to watch, and the one still running is the only thing
    # anybody came to this page for.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        still_running = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        already_finished = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _finished(conn, already_finished)

    Scenario() \
        .given(
            still_running, already_finished
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_shows("live-incident", still_running)
        )


@pytest.mark.component
def test_the_front_page_shows_the_incident_being_worked_on_and_not_a_newer_one_that_waits(
) -> None:
    # A worker takes the most urgent first, and the older of two as urgent, so the
    # newest most often has nothing to tell yet.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        being_worked_on = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        waiting = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _taken_up(conn, being_worked_on)

    Scenario() \
        .given(
            being_worked_on, waiting
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", being_worked_on),
            the_page_shows("also-open", waiting)
        ))


@pytest.mark.component
def test_an_incident_no_worker_has_taken_is_said_to_wait_and_not_to_be_live() -> None:
    incident_id = a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", incident_id),
            the_page_says(WAITING),
            the_page_does_not_say(LIVE)
        ))


@pytest.mark.component
def test_an_incident_being_worked_on_is_said_to_be_live_and_not_to_wait() -> None:
    incident_id = a_running_incident()

    Scenario() \
        .given(
            calling(lambda: _was_taken_up(incident_id))
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", incident_id),
            the_page_says(LIVE),
            the_page_does_not_say(WAITING)
        ))


@pytest.mark.component
def test_the_front_page_says_how_the_incident_it_showed_ended_while_argus_finishes_it() -> None:
    # The page has moved on to the one still open, so nothing else on it says how
    # the first one ended.
    _no_incidents_recorded()
    the_one_it_showed = an_incident_waiting_for_a_worker()
    a_worker_takes_the_run()
    still_open = an_incident_waiting_for_a_worker()

    Scenario() \
        .given(
            calling(lambda: _it_was_mitigated(the_one_it_showed))
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", still_open),
            the_page_shows("being-finished", the_one_it_showed),
            the_page_links_to(f"/incidents/{the_one_it_showed}"),
            the_page_says(f"({IncidentStatus.MITIGATED})")
        ))


@pytest.mark.component
def test_the_front_page_stops_naming_an_ended_incident_once_argus_is_done_with_it() -> None:
    # At a new version: a page keeps what it shows at a reply under the old one.
    _no_incidents_recorded()
    the_one_it_showed = an_incident_waiting_for_a_worker()
    its_run = a_worker_takes_the_run()
    still_open = an_incident_waiting_for_a_worker()
    _it_was_mitigated(the_one_it_showed)
    while_it_was_being_finished = page_at("/now")

    Scenario() \
        .given(
            calling(lambda: argus_is_done_with(its_run))
        ) \
        .when(
            lambda: page_at("/now")
        ) \
        .then(all_of(
            the_page_shows("live-incident", still_open),
            the_page_shows("being-finished"),
            it_is_at_another_version_than(while_it_was_being_finished)
        ))


@pytest.mark.component
def test_the_front_page_links_to_every_other_incident_that_is_open() -> None:
    # One notification about several services opens an incident for each, and the
    # page shows the newest alone.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        the_oldest, the_second, finished, the_newest = (
            incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
            for _each in range(4))
        _finished(conn, finished)

    Scenario() \
        .given(
            the_newest
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", the_newest),
            the_page_shows("also-open", the_second, the_oldest),
            the_page_links_to(f"/incidents/{the_second}"),
            the_page_links_to(f"/incidents/{the_oldest}")
        ))


@pytest.mark.component
def test_the_front_page_says_nothing_of_others_where_one_incident_is_open() -> None:
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", incident_id),
            the_page_does_not_say("also open")
        ))


@pytest.mark.component
def test_the_front_page_links_to_the_others_where_the_newest_cannot_be_read() -> None:
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        readable = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        unreadable = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        with_no_readable_alert(conn, unreadable)

    Scenario() \
        .given(
            unreadable
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("unreadable", unreadable),
            the_page_shows("also-open", readable)
        ))


@pytest.mark.component
def test_with_nothing_running_the_front_page_shows_the_newest_one_as_finished() -> None:
    # A resolved incident vanishing the moment it resolves would take it off
    # the screen exactly when everyone in the room is looking at it.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _finished(conn, incident_id)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", incident_id),
            the_page_shows("running", "false")
        ))


@pytest.mark.component
def test_the_front_page_says_nothing_is_happening_once_argus_is_done_with_the_last_one() -> None:
    # At a new version: a page keeps what it shows at a reply under the old one.
    _no_incidents_recorded()
    incident_id = an_incident_waiting_for_a_worker()
    its_run = a_worker_takes_the_run()
    _it_was_mitigated(incident_id)
    while_it_was_being_finished = page_at("/now")

    Scenario() \
        .given(
            calling(lambda: argus_is_done_with(its_run))
        ) \
        .when(
            lambda: page_at("/now")
        ) \
        .then(all_of(
            the_page_shows("live-incident", incident_id),
            the_page_says(NOTHING_NOW),
            it_is_at_another_version_than(while_it_was_being_finished)
        ))


@pytest.mark.component
def test_the_front_page_does_not_say_nothing_is_happening_while_argus_finishes_the_last_one(
) -> None:
    _no_incidents_recorded()
    incident_id = an_incident_waiting_for_a_worker()
    a_worker_takes_the_run()

    Scenario() \
        .given(
            calling(lambda: _it_was_mitigated(incident_id))
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", incident_id),
            the_page_does_not_say(NOTHING_NOW)
        ))


@pytest.mark.component
def test_the_front_page_does_not_say_nothing_is_happening_while_argus_finishes_an_older_one(
) -> None:
    # The newest is done with, as one withdrawn at once is, and an older one is not.
    _no_incidents_recorded()
    an_older_one = an_incident_waiting_for_a_worker()
    the_newest = a_running_incident()

    Scenario() \
        .given(
            calling(lambda: _it_was_mitigated(an_older_one)),
            calling(lambda: _it_was_mitigated(the_newest))
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", the_newest),
            the_page_shows("being-finished", an_older_one),
            the_page_does_not_say(NOTHING_NOW)
        ))


@pytest.mark.component
def test_the_front_page_does_not_say_nothing_is_happening_while_an_incident_is_open() -> None:
    incident_id = a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("live-incident", incident_id),
            the_page_does_not_say(NOTHING_NOW)
        ))


@pytest.mark.component
def test_the_front_page_narrates_what_argus_did_in_the_order_it_did_it() -> None:
    # The account is a sequence. A page that reordered it would be telling a
    # different story from the one that was recorded.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, AlertAcknowledged(incident_id=incident_id,
                                          alert=_an_alert(DONT_CARE_SERVICE)))
        _recorded(conn, OnsetDetected(incident_id=incident_id, onset=DONT_CARE_ONSET))
        _recorded(conn, _a_hypothesis_formed_for(incident_id))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_shows(
                "line", "alert-acknowledged", "onset-detected", "hypothesis-formed"
            )
        )


@pytest.mark.component
def test_a_metrics_retrieval_is_shown_as_a_table_with_the_bad_minutes_marked() -> None:
    # The shop's console reddens the same minutes. Two screens side by side in
    # a demo that mark different ones make a reader translate between them.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=AN_ERROR_RATE_UNDER_THE_MARK),
            _a_bucket(SOME_LAST_MINUTE, error_rate=AN_ERROR_RATE_OVER_THE_MARK)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_shows("bucket", SOME_FIRST_MINUTE, SOME_LAST_MINUTE),
            the_page_shows("elevated", "false", "true")
        ))


@pytest.mark.component
def test_a_metrics_retrieval_read_for_a_rule_shows_the_rules_series() -> None:
    # On an incident in what the service answers, the only column that moved.
    # A page leaving it out would show a reader five flat series and no reason
    # anybody was paged.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      rule_reading=RuleReading(value=SOME_RULE_READING,
                                               worse_when=DONT_CARE_DIRECTION)),
            _a_bucket(SOME_LAST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      rule_reading=RuleReading(value=ANOTHER_RULE_READING,
                                               worse_when=DONT_CARE_DIRECTION))
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            all_of(
                the_page_shows("rule-reading", "0.9", "0.4"),
                # A rule fires; a person is paged - and the column is the
                # series of the rule that fired.
                the_page_says("alert rule's series")
            )
        )


@pytest.mark.component
def test_a_metrics_retrieval_read_for_no_rule_shows_no_rules_series() -> None:
    # Not a column of blanks: a window read for no rule has no such series, and
    # an empty column under a heading reads as a series that went missing.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE),
            _a_bucket(SOME_LAST_MINUTE, error_rate=DONT_CARE_ERROR_RATE)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            all_of(
                the_page_shows("rule-reading"),
                the_page_does_not_say("alert rule's series")
            )
        )


@pytest.mark.component
def test_a_metrics_retrieval_shows_the_cpu_against_its_capacity() -> None:
    # The resource a saturation is read in. An investigation citing CPU as its
    # evidence leads a reader to a minute that has to show it.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      cpu_used_cores=SOME_CPU_USED, cpu_limit_cores=SOME_CPU_CAPACITY),
            _a_bucket(SOME_LAST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      cpu_used_cores=SOME_CPU_CAPACITY, cpu_limit_cores=SOME_CPU_CAPACITY)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_shows("cpu", "0.8 of 3.0 cores", "3.0 of 3.0 cores, saturated")
        )


@pytest.mark.component
def test_a_metrics_retrieval_of_a_service_whose_cpu_nobody_reports_shows_no_cpu() -> None:
    # The hit ratio's rule: a column of blanks under a heading reads as a series that
    # went missing.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      cpu_used_cores=None, cpu_limit_cores=None)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            all_of(
                the_page_shows("cpu"),
                the_page_does_not_say("CPU</th>")
            )
        )


@pytest.mark.component
def test_a_metrics_retrieval_of_a_service_whose_memory_nobody_reports_shows_no_memory() -> None:
    # The CPU's rule.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      memory_used_bytes=None)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            all_of(
                the_page_says("CPU</th>"),
                the_page_does_not_say("memory</th>")
            )
        )


@pytest.mark.component
def test_a_metrics_retrieval_of_a_service_whose_cpu_went_unread_for_a_minute_leaves_it_blank(
) -> None:
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      cpu_used_cores=SOME_CPU_USED, cpu_limit_cores=None),
            _a_bucket(SOME_LAST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      cpu_used_cores=None, cpu_limit_cores=None)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_shows("cpu", "0.8 cores", "")
        )


@pytest.mark.component
def test_a_metrics_retrieval_of_a_cached_service_shows_its_hit_ratio() -> None:
    # On a cache nobody can reach, the column that fell: the p50 beside it
    # climbs, and only this says why.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      cache_hit_ratio=SOME_HIT_RATIO),
            _a_bucket(SOME_LAST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      cache_hit_ratio=NO_HITS)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            all_of(
                the_page_shows("hit-ratio", "87.0%", "0.0%"),
                the_page_says("cache hit ratio")
            )
        )


@pytest.mark.component
def test_a_metrics_retrieval_of_a_service_with_no_cache_shows_no_hit_ratio() -> None:
    # The rule's series' rule: a service consulting no cache has no such
    # ratio, and a column of blanks under a heading reads as one that went
    # missing.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE),
            _a_bucket(SOME_LAST_MINUTE, error_rate=DONT_CARE_ERROR_RATE)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            all_of(
                the_page_shows("hit-ratio"),
                the_page_does_not_say("cache hit ratio")
            )
        )


@pytest.mark.component
def test_the_minute_a_new_process_served_is_marked_as_a_restart() -> None:
    # A process start time is a number nobody scans a column of. The minute
    # it moved in is what a reader wants of it - a leak cleared, a crash begun.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_metrics_read_back(
            incident_id,
            _a_bucket(SOME_FIRST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      process_started_at=SOME_PROCESS_STARTED_AT),
            _a_bucket(SOME_LAST_MINUTE, error_rate=DONT_CARE_ERROR_RATE,
                      process_started_at=A_REPLACEMENT_STARTED_AT)
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_shows("restarted", "false", "true")
        )


@pytest.mark.component
def test_a_log_retrieval_is_shown_with_its_levels_distinguished() -> None:
    # Warnings and errors apart from the rest, at a glance, in a page somebody
    # is scanning while the incident is still running.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_logs_read_back(
            incident_id,
            _an_entry(SOME_FIRST_MINUTE, f"INFO {DONT_CARE_SERVICE}: {DONT_CARE_MESSAGE}"),
            _an_entry(A_MINUTE_BETWEEN, f"WARN {DONT_CARE_SERVICE}: {DONT_CARE_MESSAGE}"),
            _an_entry(SOME_LAST_MINUTE, f"ERROR {DONT_CARE_SERVICE}: {DONT_CARE_MESSAGE}")
        ))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_shows("level", "info", "warn", "error")
        )


@pytest.mark.component
def test_the_evidence_shown_is_the_evidence_that_was_read() -> None:
    # Byte for byte, out of the event. A page that re-fetched at render time
    # would show what the log store says now rather than what Argus saw.
    an_entry_that_was_read = _an_entry(SOME_LAST_MINUTE, f"ERROR {SOME_SERVICE}: {SOME_MESSAGE}")

    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, _a_logs_read_back(incident_id, an_entry_that_was_read))

    Scenario() \
        .given(
            an_entry_that_was_read
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_says(str(an_entry_that_was_read))
        )


@pytest.mark.component
def test_what_code_fix_said_of_the_code_is_shown_with_the_line_about_it() -> None:
    # "Found no code-level fix" alone sends a reader nowhere. What Code-Fix
    # said would have to change instead is the one lead the line has.
    some_explanation = "scrape.yaml would have to name the port http-metrics"

    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, FixAttempted(incident_id=incident_id,
                                     outcome=FixOutcome.NOT_WARRANTED,
                                     detail=DONT_CARE_DETAIL,
                                     explanation=some_explanation))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_says(some_explanation)
        )


@pytest.mark.component
def test_what_code_fix_said_of_the_code_is_shown_formatted() -> None:
    # Code-Fix writes its explanation in Markdown, being a pull request's body.
    # Shown as written, `**` and all, it reads as markup nobody rendered.
    some_claim = "The extra latency is not caused here."
    some_point = "scrape.yaml names the old port"

    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, FixAttempted(incident_id=incident_id,
                                     outcome=FixOutcome.NOT_WARRANTED,
                                     detail=DONT_CARE_DETAIL,
                                     explanation=f"**{some_claim}**\n- {some_point}"))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_says(f"<strong>{some_claim}</strong>"),
            the_page_says(f"<ul><li>{some_point}</li></ul>"),
            the_page_does_not_say(f"**{some_claim}")
        ))


@pytest.mark.component
def test_the_front_page_reaches_the_history_and_the_incidents_own_page() -> None:
    # Both without knowing a URL: somebody watching the live page is one click
    # from an older incident, and one click from this one's whole walk.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_links_to("/history"),
            the_page_links_to(f"/incidents/{incident_id}")
        ))


@pytest.mark.component
def test_the_front_page_of_an_incident_that_ended_links_to_its_postmortem() -> None:
    # It goes on being shown after it ends, and its postmortem is the last thing
    # there is to see of it.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _finished(conn, incident_id)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            the_page_links_to(f"/incidents/{incident_id}/postmortem")
        )


@pytest.mark.component
@pytest.mark.parametrize("status", [IncidentStatus.INVESTIGATING, IncidentStatus.WITHDRAWN],
                         ids=["still-running", "withdrawn"])
def test_the_front_page_links_to_no_postmortem_where_none_may_come_of_it_yet_or_ever(
    status: IncidentStatus
) -> None:
    # A withdrawn incident gets none, so its link would lead to a page saying so.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        incidents.transition(conn, incident_id, status, at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            the_page_links_to(f"/incidents/{incident_id}"),
            the_page_does_not_say(f"/incidents/{incident_id}/postmortem")
        ))


@pytest.mark.component
def test_the_polled_live_fragment_carries_the_incident_on_its_own() -> None:
    # What the poll swaps in. If it did not carry the incident, a page opened
    # before the alert arrived would refresh itself into an empty one forever.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/now")
        ) \
        .then(
            the_page_shows("live-incident", incident_id)
        )


@pytest.mark.component
def test_an_incidents_own_page_narrates_it_too() -> None:
    # The account of a finished incident is the point of recording one. A
    # narration only reachable while the incident is still running would be a
    # replay log nobody can replay.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        incident_id = incidents.create(conn, _an_alert(DONT_CARE_SERVICE), at=utc_now())
        _recorded(conn, OnsetDetected(incident_id=incident_id, onset=DONT_CARE_ONSET))
        _finished(conn, incident_id)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}")
        ) \
        .then(
            the_page_shows("line", "onset-detected")
        )


def _no_incidents_recorded() -> None:
    """`_no_incidents_at_all` on a connection of its own, for a test whose
    world is that alone."""
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)


def _no_incidents_at_all(conn: psycopg.Connection) -> None:
    """An empty database, which is the one state the front page's rule cannot
    be set up into by adding a row.

    "The newest incident, running or not" is a question about every incident
    there is, so a test about what the page does with none of them has to be
    the only incident there is - none.
    """
    with conn.cursor() as cursor:
        cursor.execute("TRUNCATE incident CASCADE")
    conn.commit()


def _finished(conn: psycopg.Connection, incident_id: str) -> None:
    incidents.transition(
        conn,
        incident_id,
        IncidentStatus.RESOLVED,
        at=utc_now()
    )


def _taken_up(conn: psycopg.Connection, incident_id: str) -> None:
    incidents.transition(conn, incident_id, IncidentStatus.INVESTIGATING, at=utc_now())


def _was_taken_up(incident_id: str) -> None:
    with connect_from_env() as conn:
        _taken_up(conn, incident_id)


def _it_was_mitigated(incident_id: str) -> None:
    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATED, at=utc_now())


def _recorded(conn: psycopg.Connection, event: IncidentEvent) -> None:
    events.record(conn, event)


def _an_alert(service: str) -> Alert:
    return Alert(service=service, alert_name=DONT_CARE_ALERT_NAME)


def _a_metrics_read_back(incident_id: str, *buckets: MetricBucket) -> MetricsRetrieved:
    """One metrics read that came back with `buckets`, over the window from the
    first of their minutes to the last."""
    return MetricsRetrieved(
        incident_id=incident_id,
        window_start=to_iso(buckets[0].bucket_id),
        window_end=to_iso(buckets[-1].bucket_id),
        buckets=list(buckets)
    )


def _a_logs_read_back(incident_id: str, *entries: DatedEntry) -> LogsRetrieved:
    """One logs read that came back with `entries`, over the window from when the
    first of them was logged to when the last was."""
    return LogsRetrieved(
        incident_id=incident_id,
        window_start=to_iso(entries[0].at),
        window_end=to_iso(entries[-1].at),
        entries=list(entries)
    )


def _an_entry(minute: str, text: str) -> DatedEntry:
    return DatedEntry(at=parse_iso(minute), text=text)


def _a_bucket(minute: str,
              error_rate: float,
              rule_reading: RuleReading | None = None,
              memory_used_bytes: int | None = DONT_CARE_MEMORY_USED_BYTES,
              cpu_used_cores: float | None = SOME_CPU_USED,
              cpu_limit_cores: float | None = SOME_CPU_CAPACITY,
              cache_hit_ratio: float | None = None,
              process_started_at: float = DONT_CARE_STARTED_AT) -> MetricBucket:
    return MetricBucket(
        bucket_id=parse_iso(minute),
        error_rate=error_rate,
        p50_ms=DONT_CARE_P50_MS,
        p95_ms=DONT_CARE_P95_MS,
        p99_ms=DONT_CARE_P99_MS,
        request_volume=DONT_CARE_REQUEST_VOLUME,
        memory_used_bytes=memory_used_bytes,
        process_start_time_seconds=process_started_at,
        cpu_used_cores=cpu_used_cores,
        cpu_limit_cores=cpu_limit_cores,
        cache_hit_ratio=cache_hit_ratio,
        rule_reading=rule_reading
    )


def _a_hypothesis_formed_for(incident_id: str) -> HypothesisFormed:
    return HypothesisFormed(
        incident_id=incident_id,
        hypothesis_id=DONT_CARE_HYPOTHESIS_ID,
        summary=DONT_CARE_SUMMARY,
        failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
        confidence=DONT_CARE_CONFIDENCE,
        subject=DONT_CARE_FLAG,
        rank=DONT_CARE_RANK,
        number=DONT_CARE_NUMBER
    )


def _answered_to_a_browser_that_takes(packing: str, address: str) -> httpx2.Response:
    with TestClient(app) as client:
        return client.get(address, headers={WHAT_IT_TAKES: packing})


def _it_was_sent(expected: str) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        sent = response.headers.get(HOW_IT_WAS_SENT)

        if sent != expected:
            raise AssertionError(f"Expected the answer to be sent as [{expected}], got [{sent}].")

        return True

    return assertion
