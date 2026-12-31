"""How an incident starts: a new one, or the one the alert already belongs to.

A rule that fires again while Argus is still on its incident is that incident
going on, not a second one beside it. So is a reminder of a firing an incident
already holds - the monitor saying again that an alert it told Argus about is
still firing - however that incident ended, unless Argus said it mitigated it:
an alarm still going contradicts that, and the contradiction is a new incident.

An alert of another rule joins the incident going on for its service, since one
fault is often seen by several rules. It is kept with that incident until the
incident's run settles, and then taken up by another where its rule still fires.

Everything else is a new incident - a rule whose incident ended firing anew, a
rule firing for another service, and an alert naming no rule and no firing an
incident holds, which has nothing to be joined by.

A new incident keeps the trace its alert arrived in. Every walk of it, every
unwind and every withdrawal continues that trace, so the incident's whole story
is one trace, and it starts at the alert.

An incident and its walk are one write: an incident nothing will ever walk is
one its rule joins for good, silencing it. And deliveries for one service are
taken one at a time, so a delivery arriving while another is still writing
finds that one's incident rather than opening a second beside it.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    attempting,
    calling,
    one_record_was_logged,
    the_same_error_reached_the_caller,
)
from core import utc_now
from core.models import (
    ALERT_FIRING,
    NOTIFICATION_KEY,
    Alert,
    IncidentStatus,
    Reference,
    Urgency,
)
from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import AlertAcknowledged, AlertJoined, IncidentEvent, Publisher
from incident_record import events_into_connection, start_incident
from incident_record.intake import Enqueue, take_up
from incident_record.repository import events, incidents, joined_alerts, references, runs
from opentelemetry import context, propagate
from postgres import UnitOfWork, connect_from_env, unit_of_work
from postgres.driver import driver_of

from incident_record_test.framework.transactions import failing_on_its_connection

# Two carriers as a W3C propagator writes them: what the alert arrived in, and
# what a later alert for the same incident arrived in.
SOME_TRACE_CONTEXT = {
    "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
}
SOME_OTHER_TRACE_CONTEXT = {
    "traceparent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
}

# One firing of one alert, as a monitor names it.
SOME_FIRING = Reference(source="some-monitor", kind=ALERT_FIRING,
                        value="fp-1@2026-10-14T15:59:00Z")

# Two rules watching one service: whichever fires first opens the incident.
SOME_SERVICE = "kuki-service"
AN_ALERT_OF_ONE_RULE = Alert(service=SOME_SERVICE, alert_name="HighErrorRate",
                             rule="errors-rule")
AN_ALERT_OF_ANOTHER = Alert(service=SOME_SERVICE, alert_name="HighLatency",
                            rule="latency-rule")

# A page of the history holding every incident a case opens.
MORE_THAN_THERE_ARE = 1000

# How long a delivery caught writing is held, at most, for another to be seen
# waiting on it. Only a delivery nobody waits for - the failure the case is
# there to show - is held for all of it.
LONGEST_HOLD_SECONDS = 5.0
HOW_OFTEN_TO_LOOK_SECONDS = 0.01


@pytest.mark.component
def test_a_rule_firing_again_joins_the_incident_it_opened() -> None:
    # The rule resolved and fired again while Argus was still on it.
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule="some-rule")

    Scenario() \
        .given(
            first := _started(some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(all_of(
            _it_is(first),
            _incidents_were_opened_for(some_service, count=1)
        ))


@pytest.mark.component
def test_a_rule_firing_after_its_incident_ended_opens_a_new_one() -> None:
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule="some-rule")

    Scenario() \
        .given(
            first := _an_incident_that_ended(some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(all_of(
            _it_is_not(first),
            _incidents_were_opened_for(some_service, count=2)
        ))


@pytest.mark.component
def test_a_rule_firing_for_another_service_opens_its_own_incident() -> None:
    # A rule watching several services pages for each one, and the service
    # paged for is what an incident investigates.
    some_rule = "some-rule"
    some_other_service = "buki-service"
    an_alert_for_one_service = Alert(
        service="kuki-service", alert_name="HighErrorRate", rule=some_rule
    )
    an_alert_for_another = Alert(
        service=some_other_service, alert_name="HighErrorRate", rule=some_rule
    )

    Scenario() \
        .given(
            first := _started(an_alert_for_one_service)
        ) \
        .when(
            lambda: _started(an_alert_for_another)
        ) \
        .then(all_of(
            _it_is_not(first),
            _incidents_were_opened_for(some_other_service, count=1)
        ))


@pytest.mark.component
def test_alerts_naming_no_rule_each_open_their_own_incident() -> None:
    # Nothing to join them by: an alert's name is a title several rules share.
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate")

    Scenario() \
        .given(
            first := _started(some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(all_of(
            _it_is_not(first),
            _incidents_were_opened_for(some_service, count=2)
        ))


@pytest.mark.component
@pytest.mark.parametrize("ending", [IncidentStatus.DISPROVEN,
                                    IncidentStatus.WITHDRAWN,
                                    IncidentStatus.ESCALATED,
                                    IncidentStatus.RECOMMENDED,
                                    IncidentStatus.RESOLVED])
def test_a_reminder_of_a_firing_joins_the_incident_it_opened_however_it_ended(
        ending: IncidentStatus) -> None:
    # None of these endings says the alarm stopped, so the alarm still going
    # is what each predicts - and a second walk would pay again for an answer
    # the incident already has.
    some_service = "kuki-service"
    some_alert = _a_reminder_of(SOME_FIRING, service=some_service)

    Scenario() \
        .given(
            first := _an_incident_ended_as(ending, some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(all_of(
            _it_is(first),
            _incidents_were_opened_for(some_service, count=1)
        ))


@pytest.mark.component
@pytest.mark.parametrize("still", [IncidentStatus.ACKNOWLEDGED,
                                   IncidentStatus.INVESTIGATING,
                                   IncidentStatus.MITIGATING,
                                   IncidentStatus.FIXING])
def test_a_reminder_of_a_firing_joins_the_incident_it_opened_while_it_is_still_going(
        still: IncidentStatus) -> None:
    # A reminder names no rule, so only its firing can join it - and the
    # incident walking that firing is the one it is about.
    some_service = "kuki-service"
    some_alert = _a_reminder_of(SOME_FIRING, service=some_service)

    Scenario() \
        .given(
            first := _an_incident_walked_to(still, some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(all_of(
            _it_is(first),
            _incidents_were_opened_for(some_service, count=1)
        ))


@pytest.mark.component
def test_a_reminder_of_a_firing_argus_said_it_mitigated_opens_a_new_incident() -> None:
    # Argus said the symptom stopped, and the alarm says it has not.
    some_service = "kuki-service"
    some_alert = _a_reminder_of(SOME_FIRING, service=some_service)

    Scenario() \
        .given(
            first := _an_incident_ended_as(IncidentStatus.MITIGATED, some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(all_of(
            _it_is_not(first),
            _incidents_were_opened_for(some_service, count=2)
        ))


@pytest.mark.component
def test_a_reminder_after_a_mitigation_was_contradicted_joins_the_incident_that_followed() -> None:
    # The firing is held by the incident Argus mitigated and by the one its
    # reminder opened. The later incident is the latest word about it, and it
    # was escalated, which the alarm going on does not contradict.
    some_service = "kuki-service"
    some_alert = _a_reminder_of(SOME_FIRING, service=some_service)

    Scenario() \
        .given(
            _an_incident_ended_as(IncidentStatus.MITIGATED, some_alert),
            second := _an_incident_ended_as(IncidentStatus.ESCALATED, some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(all_of(
            _it_is(second),
            _incidents_were_opened_for(some_service, count=2)
        ))


@pytest.mark.component
def test_a_firing_held_by_another_services_incident_opens_this_services_own() -> None:
    # One alert group spans every service its rule watches, so an incident
    # holds firings its notification carried for other services.
    some_other_service = "buki-service"

    Scenario() \
        .given(
            first := _an_incident_ended_as(IncidentStatus.ESCALATED,
                                           _a_reminder_of(SOME_FIRING, service="kuki-service"))
        ) \
        .when(
            lambda: _started(_a_reminder_of(SOME_FIRING, service=some_other_service))
        ) \
        .then(all_of(
            _it_is_not(first),
            _incidents_were_opened_for(some_other_service, count=1)
        ))


@pytest.mark.component
def test_a_reminder_joining_the_incident_it_belongs_to_gives_it_its_names_too() -> None:
    # A reminder can carry firings the first notification did not - an alert
    # of the group that started since - and the group's key with them.
    the_later_firing = Reference(source="some-monitor", kind=ALERT_FIRING,
                                 value="fp-2@2026-10-14T17:20:00Z")

    Scenario() \
        .given(
            first := _an_incident_ended_as(IncidentStatus.ESCALATED, _a_reminder_of(SOME_FIRING))
        ) \
        .when(
            lambda: _started(_a_reminder_of(SOME_FIRING, the_later_firing))
        ) \
        .then(all_of(
            _it_is(first),
            _it_is_found_by(the_later_firing)
        ))


@pytest.mark.component
def test_a_reminder_joining_the_incident_it_belongs_to_is_logged(
        caplog: pytest.LogCaptureFixture) -> None:
    # The alert opened nothing, and somebody asking where it went needs the
    # incident it went to - and why an ended one, which is the firing.
    some_alert = _a_reminder_of(SOME_FIRING)

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            _an_incident_ended_as(IncidentStatus.ESCALATED, some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(
            _it_was_logged_naming_it(caplog, "alert joined the incident of its firing",
                                     status=IncidentStatus.ESCALATED)
        )


@pytest.mark.component
def test_an_incident_keeps_the_trace_its_alert_arrived_in() -> None:
    Scenario() \
        .given(
            some_alert := Alert(service="kuki-service", alert_name="HighErrorRate")
        ) \
        .when(
            lambda: _started(some_alert, trace_context=SOME_TRACE_CONTEXT)
        ) \
        .then(
            _its_trace_is(SOME_TRACE_CONTEXT)
        )


@pytest.mark.component
def test_an_alert_joining_an_open_incident_leaves_its_trace_as_it_was() -> None:
    # The incident's trace is the first alert's. A later alert for it is a
    # request of its own, in a trace of its own, and an incident whose trace
    # moved with every alert would scatter its walk across all of them.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate", rule="some-rule")

    Scenario() \
        .given(
            _started(some_alert, trace_context=SOME_TRACE_CONTEXT)
        ) \
        .when(
            lambda: _started(some_alert, trace_context=SOME_OTHER_TRACE_CONTEXT)
        ) \
        .then(
            _its_trace_is(SOME_TRACE_CONTEXT)
        )


@pytest.mark.component
def test_an_incident_is_found_by_the_names_its_alert_gave_it() -> None:
    # The alert is the only moment Argus hears what the monitor will call this
    # incident to the paging tool. A name not written down here is one no
    # later word from that tool can be matched by.
    Scenario() \
        .given(
            some_name := Reference(source="some-monitor", kind="some-kind", value="k-1"),
            some_alert := Alert(
                service="kuki-service", alert_name="HighErrorRate", references=(some_name,)
            )
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(
            _it_is_found_by(some_name)
        )


@pytest.mark.component
def test_an_alert_joining_an_open_incident_gives_it_its_names_too() -> None:
    # A rule firing again can come from a new alert group, which the monitor
    # pages for under a new key. That page is about this incident, so its key
    # has to find this incident as well.
    some_rule = "some-rule"
    the_later_name = Reference(source="some-monitor", kind="some-kind", value="k-2")

    Scenario() \
        .given(
            _started(Alert(
                service="kuki-service", alert_name="HighErrorRate", rule=some_rule,
                references=(Reference(source="some-monitor", kind="some-kind", value="k-1"),)
            ))
        ) \
        .when(
            lambda: _started(Alert(
                service="kuki-service", alert_name="HighErrorRate", rule=some_rule,
                references=(the_later_name,)
            ))
        ) \
        .then(
            _it_is_found_by(the_later_name)
        )


@pytest.mark.component
def test_an_incident_started_outside_any_trace_keeps_none() -> None:
    # Started by something that traces nothing - a test, a script. Its walks
    # are then traced from the run that walks it.
    Scenario() \
        .given(
            some_alert := Alert(service="kuki-service", alert_name="HighErrorRate")
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(
            _its_trace_is({})
        )


@pytest.mark.component
def test_an_incident_opens_at_the_moment_its_acknowledgement_says() -> None:
    # One instant for the row and the line opening its account, taken once:
    # every reader measuring from the row measures what the account says.
    Scenario() \
        .given(
            some_alert := Alert(service="kuki-service", alert_name="HighErrorRate")
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(
            _it_opened_when_its_account_did()
        )


@pytest.mark.component
def test_an_incident_opened_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # Nothing is walking it yet, so there is no walk to say which incident a
    # line is about - the line names it itself.
    some_service = "kuki-service"

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            some_alert := Alert(service=some_service, alert_name="HighErrorRate")
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(
            _it_was_logged_naming_it(caplog, "incident opened", service=some_service)
        )


@pytest.mark.component
@pytest.mark.parametrize(("references", "warned_of"), [
    ((), 1),
    ((Reference(source="some-monitor", kind=NOTIFICATION_KEY, value="some-key"),), 1),
    ((SOME_FIRING,), 0)
], ids=["naming-nothing", "naming-its-page-alone", "naming-a-firing"])
def test_an_alert_that_names_no_firing_is_warned_of(
        references: tuple[Reference, ...], warned_of: int,
        caplog: pytest.LogCaptureFixture) -> None:
    # It is an incident all the same. But its reminders look like new alerts, so once
    # the incident has ended each of them opens another, and only this line says why.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            an_alert := Alert(service="kuki-service", alert_name="HighErrorRate",
                              references=references)
        ) \
        .when(
            lambda: _started(an_alert)
        ) \
        .then(
            _it_was_warned_of_no_firing(caplog, times=warned_of)
        )


@pytest.mark.component
def test_an_alert_joining_an_open_incident_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # The alert opened nothing, and somebody asking where it went needs the
    # incident it went to.
    some_rule = "some-rule"
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate", rule=some_rule)

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            _started(some_alert)
        ) \
        .when(
            lambda: _started(some_alert)
        ) \
        .then(
            _it_was_logged_naming_it(caplog, "alert joined open incident", rule=some_rule)
        )


@pytest.mark.component
def test_an_alert_of_another_rule_joins_the_incident_going_on_for_its_service() -> None:
    # One fault is often seen by several rules, and is walked, and paid for, once.
    Scenario() \
        .given(
            first := _started(AN_ALERT_OF_ONE_RULE)
        ) \
        .when(
            lambda: _started(AN_ALERT_OF_ANOTHER)
        ) \
        .then(all_of(
            _it_is(first),
            _incidents_were_opened_for(SOME_SERVICE, count=1),
            _runs_in_line_are(1),
            _what_it_keeps_is(AN_ALERT_OF_ANOTHER),
            _those_said_to_have_joined_are(AN_ALERT_OF_ANOTHER)
        ))


@pytest.mark.component
def test_a_joined_rule_firing_again_is_said_once_and_its_newest_alert_kept() -> None:
    a_later_one = AN_ALERT_OF_ANOTHER.model_copy(update={"summary": "slower still"})

    Scenario() \
        .given(
            first := _started(AN_ALERT_OF_ONE_RULE),
            _started(AN_ALERT_OF_ANOTHER)
        ) \
        .when(
            lambda: _started(a_later_one)
        ) \
        .then(all_of(
            _it_is(first),
            _what_it_keeps_is(a_later_one),
            _those_said_to_have_joined_are(AN_ALERT_OF_ANOTHER)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("opened_at", "joining_at", "expected"), [
    (Urgency.LAST, Urgency.FIRST, Urgency.FIRST),
    (Urgency.FIRST, Urgency.LAST, Urgency.FIRST)
], ids=["raised-by-a-more-urgent-one", "never-lowered"])
def test_an_incident_is_as_urgent_as_the_most_urgent_alert_in_it(opened_at: Urgency,
                                                                 joining_at: Urgency,
                                                                 expected: Urgency) -> None:
    Scenario() \
        .given(
            _started(AN_ALERT_OF_ONE_RULE.model_copy(update={"urgency": opened_at}))
        ) \
        .when(
            lambda: _started(AN_ALERT_OF_ANOTHER.model_copy(update={"urgency": joining_at}))
        ) \
        .then(
            _its_urgency_is(expected)
        )


@pytest.mark.component
def test_an_alert_of_another_rule_gives_the_incident_none_of_its_names() -> None:
    # Its page has a key of its own, and whoever resolves that page says nothing of the
    # fault the incident was opened for.
    its_page_key = Reference(source="some-monitor", kind=NOTIFICATION_KEY, value="page-2")

    Scenario() \
        .given(
            _started(AN_ALERT_OF_ONE_RULE)
        ) \
        .when(
            lambda: _started(AN_ALERT_OF_ANOTHER.model_copy(
                update={"references": (SOME_FIRING, its_page_key)}
            ))
        ) \
        .then(all_of(
            _nothing_is_found_by(its_page_key),
            _nothing_is_found_by(SOME_FIRING)
        ))


@pytest.mark.component
def test_an_alert_naming_no_rule_joins_no_incident_another_rule_opened() -> None:
    # Nothing could be asked, at the end, whether it still fires.
    Scenario() \
        .given(
            first := _started(AN_ALERT_OF_ONE_RULE)
        ) \
        .when(
            lambda: _started(Alert(service=SOME_SERVICE, alert_name="HighLatency"))
        ) \
        .then(all_of(
            _it_is_not(first),
            _incidents_were_opened_for(SOME_SERVICE, count=2)
        ))


@pytest.mark.component
def test_an_alert_of_another_rule_joins_no_incident_that_has_ended() -> None:
    Scenario() \
        .given(
            first := _an_incident_ended_as(IncidentStatus.MITIGATED, AN_ALERT_OF_ONE_RULE)
        ) \
        .when(
            lambda: _started(AN_ALERT_OF_ANOTHER)
        ) \
        .then(all_of(
            _it_is_not(first),
            _incidents_were_opened_for(SOME_SERVICE, count=2)
        ))


@pytest.mark.component
@pytest.mark.parametrize("arriving", [
    AN_ALERT_OF_ONE_RULE,
    Alert(service=SOME_SERVICE, alert_name="HighErrorRate", references=(SOME_FIRING,)),
    AN_ALERT_OF_ANOTHER
], ids=["its-own-rule-s", "a-reminder-of-its-firing", "another-rule-s"])
def test_no_alert_joins_an_open_incident_nobody_is_on(arriving: Alert) -> None:
    # Its run failed and its escalation could not be written, so it reads as going on for
    # good. What joined it would be looked at by nobody.
    Scenario() \
        .given(
            abandoned := _an_open_incident_whose_run_failed(
                AN_ALERT_OF_ONE_RULE.model_copy(update={"references": (SOME_FIRING,)})
            )
        ) \
        .when(
            lambda: _started(arriving)
        ) \
        .then(all_of(
            _it_is_not(abandoned),
            _it_was_opened_for(arriving),
            _it_is_put_in_line(),
            _incidents_were_opened_for(SOME_SERVICE, count=2)
        ))


@pytest.mark.component
def test_an_alert_of_another_rule_joins_the_older_incident_argus_is_still_on() -> None:
    a_third_rule_s = Alert(service=SOME_SERVICE, alert_name="Saturation", rule="saturation-rule")

    Scenario() \
        .given(
            older := _started(Alert(service=SOME_SERVICE, alert_name="HighErrorRate")),
            _an_open_incident_whose_run_failed(
                Alert(service=SOME_SERVICE, alert_name="HighErrorRate", urgency=Urgency.FIRST))
        ) \
        .when(
            lambda: _started(a_third_rule_s)
        ) \
        .then(all_of(
            _it_is(older),
            _what_it_keeps_is(a_third_rule_s)
        ))


@pytest.mark.component
def test_a_reminder_of_an_incident_nobody_is_on_joins_no_older_one_holding_its_firing() -> None:
    # The newest incident holding a firing is the latest word about it, so an older one is
    # not asked in its place.
    the_later_firing = Reference(source="some-monitor", kind=ALERT_FIRING,
                                 value="fp-2@2026-10-14T17:20:00Z")

    Scenario() \
        .given(
            older := _an_incident_ended_as(IncidentStatus.ESCALATED, _a_reminder_of(SOME_FIRING)),
            abandoned := _an_open_incident_whose_run_failed(
                _a_reminder_of(the_later_firing).model_copy(update={"urgency": Urgency.FIRST}))
        ) \
        .when(
            lambda: _started(_a_reminder_of(SOME_FIRING, the_later_firing))
        ) \
        .then(all_of(
            _it_is_not(older),
            _it_is_not(abandoned),
            _it_is_put_in_line()
        ))


@pytest.mark.component
@pytest.mark.parametrize("ending", [IncidentStatus.MITIGATED, IncidentStatus.WITHDRAWN])
def test_a_joined_rule_firing_after_the_end_and_before_its_run_settles_opens_nothing(
        ending: IncidentStatus) -> None:
    # What becomes of the rule's alert is decided as the run settles, which a code fix and
    # a write-up come before.
    a_later_one = AN_ALERT_OF_ANOTHER.model_copy(update={"summary": "slower still"})

    Scenario() \
        .given(
            first := _started(AN_ALERT_OF_ONE_RULE),
            _started(AN_ALERT_OF_ANOTHER),
            calling(lambda: _ended(first, ending))
        ) \
        .when(
            lambda: _started(a_later_one)
        ) \
        .then(all_of(
            _it_is(first),
            _what_it_keeps_is(a_later_one),
            _incidents_were_opened_for(SOME_SERVICE, count=1)
        ))


@pytest.mark.component
def test_an_alert_of_another_rule_joining_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            _started(AN_ALERT_OF_ONE_RULE)
        ) \
        .when(
            lambda: _started(AN_ALERT_OF_ANOTHER)
        ) \
        .then(
            _it_was_logged_naming_it(caplog, "alert of another rule joined open incident",
                                     rule=AN_ALERT_OF_ANOTHER.rule)
        )


@pytest.mark.component
def test_a_joined_alert_taken_up_opens_an_incident_of_its_own_with_its_walk_in_line() -> None:
    Scenario() \
        .given(
            settled := _an_incident_ended_as(IncidentStatus.MITIGATED, AN_ALERT_OF_ONE_RULE)
        ) \
        .when(
            lambda: _taken_up(AN_ALERT_OF_ANOTHER, no_longer_with=settled)
        ) \
        .then(all_of(
            _it_is_not(settled),
            _it_was_opened_for(AN_ALERT_OF_ANOTHER),
            _it_is_put_in_line(),
            _it_opened_when_its_account_did()
        ))


@pytest.mark.component
def test_a_joined_alert_taken_up_joins_what_goes_on_for_its_service() -> None:
    a_third_rule_s = Alert(service=SOME_SERVICE, alert_name="Saturation", rule="saturation-rule")

    Scenario() \
        .given(
            settled := _an_incident_ended_as(IncidentStatus.MITIGATED, AN_ALERT_OF_ONE_RULE),
            going_on := _started(a_third_rule_s)
        ) \
        .when(
            lambda: _taken_up(AN_ALERT_OF_ANOTHER, no_longer_with=settled)
        ) \
        .then(all_of(
            _it_is(going_on),
            _what_it_keeps_is(AN_ALERT_OF_ANOTHER)
        ))


@pytest.mark.component
def test_a_joined_alert_taken_up_never_goes_back_to_the_incident_it_is_settled_from() -> None:
    # One whose escalation could not be written still reads as going on, and so does its
    # run until the settling is written.
    Scenario() \
        .given(
            settled := _started(AN_ALERT_OF_ONE_RULE)
        ) \
        .when(
            lambda: _taken_up(AN_ALERT_OF_ANOTHER, no_longer_with=settled)
        ) \
        .then(all_of(
            _it_is_not(settled),
            _it_was_opened_for(AN_ALERT_OF_ANOTHER)
        ))


@pytest.mark.component
def test_an_incident_opened_for_a_joined_alert_keeps_no_trace_of_the_settled_one() -> None:
    # Settled inside the walk's own span, whose trace is the settled incident's story.
    Scenario() \
        .given(
            settled := _an_incident_ended_as(IncidentStatus.MITIGATED, AN_ALERT_OF_ONE_RULE)
        ) \
        .when(
            lambda: _taken_up_inside(SOME_TRACE_CONTEXT, AN_ALERT_OF_ANOTHER,
                                     no_longer_with=settled)
        ) \
        .then(
            _its_trace_is_not_that_of(SOME_TRACE_CONTEXT)
        )


@pytest.mark.component
def test_an_incident_whose_walk_could_not_be_put_in_line_is_not_opened() -> None:
    # An incident with no walk is one nobody looks at - and, never ending, one
    # its rule firing again joins for good, which silences the rule. So the row
    # and its walk are one write: both, or neither.
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule="some-rule")
    some_failure = RuntimeError("the line refused the walk")

    Scenario() \
        .given(
            some_alert
        ) \
        .when(
            attempting(lambda: start_incident(some_alert, connect_from_env,
                                              events_into_connection,
                                              enqueue=_failing_with(some_failure)))
        ) \
        .then(all_of(
            the_same_error_reached_the_caller(some_failure),
            _incidents_were_opened_for(some_service, count=0)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("first_alert", "second_alert"), [
    (Alert(service="kuki-service", alert_name="HighErrorRate", rule="some-rule"),
     Alert(service="kuki-service", alert_name="HighErrorRate", rule="some-rule")),
    (Alert(service="kuki-service", alert_name="HighErrorRate", references=(SOME_FIRING,)),
     Alert(service="kuki-service", alert_name="HighErrorRate", references=(SOME_FIRING,))),
    (Alert(service="kuki-service", alert_name="HighErrorRate", rule="some-rule",
           references=(SOME_FIRING,)),
     Alert(service="kuki-service", alert_name="HighErrorRate", references=(SOME_FIRING,))),
    (AN_ALERT_OF_ONE_RULE, AN_ALERT_OF_ANOTHER)
], ids=["a rule firing twice", "a firing reminded of twice",
        "a rule's firing, then a reminder naming no rule", "two rules of one service"])
def test_a_delivery_arriving_while_another_is_writing_its_incident_joins_it(
        first_alert: Alert, second_alert: Alert) -> None:
    # A monitor sends a delivery again when it believes the first went
    # unanswered, and two of its replicas can each send one. Each finding no
    # incident because the other had not finished writing would leave the
    # service with two incidents walking one fault. The last two pairs are why
    # they wait for each other by service alone: a reminder names no rule, and
    # two rules are not one, so waiting by rule as well would leave the second
    # waiting for nobody.
    Scenario() \
        .given(
            first := _a_delivery_caught_writing(first_alert)
        ) \
        .when(
            lambda: _started(second_alert)
        ) \
        .then(all_of(
            _it_is_the_one(first),
            _incidents_were_opened_for(second_alert.service, count=1)
        ))


@pytest.mark.component
def test_an_incident_whose_account_fails_still_opens_and_is_put_in_line() -> None:
    # The account is written inside the write that opens the incident and puts
    # its walk in line, so one that fails there must fail alone - not abort the
    # transaction and take the incident and its walk with it.
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule="some-rule")

    Scenario() \
        .given(
            some_alert
        ) \
        .when(
            lambda: start_incident(some_alert, connect_from_env, failing_on_its_connection)
        ) \
        .then(all_of(
            _incidents_were_opened_for(some_service, count=1),
            _it_is_put_in_line()
        ))


class _ADeliveryCaughtWriting:
    """A delivery of an alert, stopped inside its own write - the incident
    created and its account being written, nothing committed - until another
    delivery is seen waiting for it, or `LONGEST_HOLD_SECONDS` have passed.

    Stopped in the account because that is the one seam inside the write a
    caller hands in. The account is still written; it is only late.
    """

    def __init__(self, alert: Alert) -> None:
        self._inside = threading.Event()
        self._answered: list[str] = []
        self._raised: list[Exception] = []
        self._delivering = threading.Thread(target=lambda: self._deliver(alert), daemon=True)
        self._delivering.start()

        if not self._inside.wait(LONGEST_HOLD_SECONDS):
            raise AssertionError(
                "Expected the first delivery to reach its incident's account; it did not."
            )

    def _deliver(self, alert: Alert) -> None:
        try:
            self._answered.append(
                start_incident(alert, connect_from_env, self._held_while_writing)
            )
        except Exception as raised:
            self._raised.append(raised)

    def _held_while_writing(self, work: UnitOfWork) -> Publisher:
        def publisher(event: IncidentEvent) -> None:
            events.record(driver_of(work), event)
            self._inside.set()
            _until_another_waits()

        return publisher

    def answer(self) -> str:
        """The incident the first delivery landed in, once it has."""
        self._delivering.join(2 * LONGEST_HOLD_SECONDS)

        if self._raised:
            raise AssertionError(
                f"Expected the first delivery to land in an incident; it raised "
                f"[{self._raised[0]!r}]."
            ) from self._raised[0]

        if not self._answered:
            raise AssertionError("Expected the first delivery to have finished; it had not.")

        return self._answered[0]


def _a_delivery_caught_writing(alert: Alert) -> _ADeliveryCaughtWriting:
    return _ADeliveryCaughtWriting(alert)


def _until_another_waits() -> None:
    """Returns once any session is waiting for an advisory lock, or once
    `LONGEST_HOLD_SECONDS` have passed with none."""
    deadline = time.monotonic() + LONGEST_HOLD_SECONDS

    with connect_from_env() as conn:
        while time.monotonic() < deadline:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
                )
                waiting = cursor.fetchone()

            if waiting is not None and waiting[0] > 0:
                return

            time.sleep(HOW_OFTEN_TO_LOOK_SECONDS)


def _it_is_the_one(first: _ADeliveryCaughtWriting) -> Assertion[str]:
    """That the alert landed in the incident the first delivery opened."""
    def assertion(incident_id: str) -> bool:
        return _it_is(first.answer())(incident_id)

    return assertion


def _it_is_put_in_line() -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            run = runs.get_run_for_incident(conn, incident_id)

        if run is None:
            raise AssertionError(
                f"Expected the incident [{incident_id}] to have its walk in line; it has none."
            )

        return True

    return assertion


def _failing_with(failure: Exception) -> Enqueue:
    def enqueue(_conn: psycopg.Connection, _incident_id: str) -> str:
        raise failure

    return enqueue


def _it_opened_when_its_account_did() -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)
            acknowledged = [event.at for event in events.get_by_incident(conn, incident_id)
                            if isinstance(event, AlertAcknowledged)]

        opened_at = incident.created_at if incident is not None else None
        if acknowledged != [opened_at]:
            raise AssertionError(
                f"Expected the incident to open at the moment its acknowledgement says, "
                f"it opened at [{opened_at}] and was acknowledged at {acknowledged}."
            )

        return True

    return assertion


def _it_is_found_by(reference: Reference) -> Assertion[str]:
    """That a tool using this name for the incident would reach it."""
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            found = [incident.id for incident in references.get_incidents_by_values(
                conn, reference.kind, [reference.value]
            )]

        if found != [incident_id]:
            raise AssertionError(
                f"Expected the name {reference} to find the incident "
                f"[{incident_id}], and it found [{found}]."
            )

        return True

    return assertion


def _started(alert: Alert, trace_context: dict[str, str] | None = None) -> str:
    if trace_context is None:
        return start_incident(alert, connect_from_env, events_into_connection)

    return start_incident(alert, connect_from_env, events_into_connection,
                          trace_context=trace_context)


def _taken_up(alert: Alert, *, no_longer_with: str) -> str:
    with unit_of_work(connect_from_env) as work:
        return take_up(work, alert, no_longer_with)


def _taken_up_inside(trace_context: dict[str, str], alert: Alert, *, no_longer_with: str) -> str:
    current = context.attach(propagate.extract(trace_context))

    try:
        return _taken_up(alert, no_longer_with=no_longer_with)
    finally:
        context.detach(current)


def _ended(incident_id: str, status: IncidentStatus) -> None:
    with connect_from_env() as conn:
        if status == IncidentStatus.WITHDRAWN:
            incidents.withdraw(conn, incident_id, at=utc_now())
        else:
            incidents.transition(conn, incident_id, status, at=utc_now())

        conn.commit()


def _runs_in_line_are(count: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            row = conn.execute("SELECT count(*) FROM incident_run").fetchone()

        in_line = row[0] if row is not None else None

        if in_line != count:
            raise AssertionError(f"Expected [{count}] runs in line, got [{in_line}].")

        return True

    return assertion


def _what_it_keeps_is(*expected: Alert) -> Assertion[str]:
    """That these alerts of other rules, whole, are the ones kept with the incident."""
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            kept = [each.alert
                    for each in joined_alerts.get_unsettled_by_incident(conn, incident_id)]

        if kept != list(expected):
            raise AssertionError(f"Expected the incident to keep [{list(expected)}], got "
                                 f"[{kept}].")

        return True

    return assertion


def _those_said_to_have_joined_are(*expected: Alert) -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            said = [event.alert for event in events.get_by_incident(conn, incident_id)
                    if isinstance(event, AlertJoined)]

        if said != list(expected):
            raise AssertionError(f"Expected the account to say [{list(expected)}] joined, got "
                                 f"[{said}].")

        return True

    return assertion


def _its_urgency_is(expected: Urgency) -> Assertion[str]:
    """Asked of the column the queue is ordered by; the alert's own never changes."""
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            row = conn.execute("SELECT urgency FROM incident WHERE id = %s",
                               (incident_id,)).fetchone()

        actual = row[0] if row is not None else None

        if actual != expected:
            raise AssertionError(f"Expected the incident to be walked at urgency "
                                 f"[{expected!r}], got [{actual}].")

        return True

    return assertion


def _nothing_is_found_by(reference: Reference) -> Assertion[object]:
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            found = [incident.id for incident in references.get_incidents_by_values(
                conn, reference.kind, [reference.value]
            )]

        if found:
            raise AssertionError(f"Expected the name [{reference}] to find no incident, got "
                                 f"[{found}].")

        return True

    return assertion


def _it_was_opened_for(alert: Alert) -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)

        opened_for = incident.alert if incident is not None else None

        if opened_for != alert:
            raise AssertionError(f"Expected an incident opened for [{alert}], got one for "
                                 f"[{opened_for}].")

        return True

    return assertion


def _its_trace_is_not_that_of(other: dict[str, str]) -> Assertion[str]:
    """That the incident keeps none of the trace `other` names: neither its id, nor
    anything else carried with it."""
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)

        kept = incident.trace_context if incident is not None else None
        the_other_trace = other["traceparent"].split("-")[1]

        if kept is None or the_other_trace in str(kept):
            raise AssertionError(f"Expected the incident to keep nothing of the trace "
                                 f"[{the_other_trace}], got [{kept}].")

        return True

    return assertion


def _an_incident_that_ended(alert: Alert) -> str:
    incident_id = _started(alert)

    with connect_from_env() as conn:
        incidents.withdraw(conn, incident_id, at=utc_now())
        conn.commit()

    return incident_id


def _a_reminder_of(*firings: Reference, service: str = "kuki-service") -> Alert:
    """An alert naming no rule - so nothing but its firings can join it to an
    incident - carrying these firings as the monitor stamped them."""
    return Alert(service=service, alert_name="HighErrorRate", references=firings)


def _an_incident_walked_to(status: IncidentStatus, alert: Alert) -> str:
    """An incident `alert` opened, which the walk has since moved to `status`
    - or left where intake put it, where that is `status` already."""
    incident_id = _started(alert)

    if status != IncidentStatus.ACKNOWLEDGED:
        with connect_from_env() as conn:
            incidents.transition(conn, incident_id, status, at=utc_now())
            conn.commit()

    return incident_id


def _an_incident_ended_as(status: IncidentStatus, alert: Alert) -> str:
    """An incident `alert` opened, ended as `status` through the door that
    ending comes through: a person's through theirs, Argus's through the
    walk's."""
    incident_id = _started(alert)

    with connect_from_env() as conn:
        match status:
            case IncidentStatus.RESOLVED:
                incidents.resolve(conn, incident_id, at=utc_now())
            case IncidentStatus.WITHDRAWN:
                incidents.withdraw(conn, incident_id, at=utc_now())
            case _:
                incidents.transition(conn, incident_id, status, at=utc_now())
                conn.commit()

    return incident_id


def _an_open_incident_whose_run_failed(alert: Alert) -> str:
    """An incident `alert` opened whose run failed with nothing written of its end, as it
    is left where its escalation could not be. `alert` has to be the most urgent in line,
    since a worker takes that one's."""
    incident_id = _started(alert)

    with connect_from_env() as conn:
        held = runs.claim(conn, "dont-care-worker", timedelta(minutes=5))

        if held is None or str(held.incident_id) != incident_id:
            raise AssertionError(f"Expected the run of [{incident_id}] to be taken, got [{held}].")

        runs.fail(conn, held, "dont care")
        conn.commit()

    return incident_id


def _it_is(expected: str) -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        if incident_id != expected:
            raise AssertionError(
                f"Expected the alert to join the incident [{expected}], got "
                f"[{incident_id}]."
            )

        return True

    return assertion


def _it_is_not(other: str) -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        if incident_id == other:
            raise AssertionError(
                f"Expected the alert to open an incident other than [{other}], got it."
            )

        return True

    return assertion


def _incidents_were_opened_for(service: str, count: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            opened = [
                incident
                for incident in incidents.get_recent(conn, MORE_THAN_THERE_ARE).incidents
                if incident.alert.service == service
            ]

        if len(opened) != count:
            raise AssertionError(
                f"Expected [{count}] incidents for [{service}], got [{len(opened)}]."
            )

        return True

    return assertion


def _it_was_logged_naming_it(caplog: pytest.LogCaptureFixture,
                             message: str,
                             **values: object) -> Assertion[str]:
    """One line saying `message`, naming the incident the alert landed in.

    Asked of the answer rather than fixed beforehand, because which incident
    that is is what the case finds out.
    """
    def assertion(incident_id: str) -> bool:
        return one_record_was_logged(
            caplog, "incident_record.intake", logging.INFO, message,
            values={ARGUS_INCIDENT_ID: incident_id, **values}
        )(incident_id)

    return assertion


def _it_was_warned_of_no_firing(caplog: pytest.LogCaptureFixture,
                                *, times: int) -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        said = [record for record in caplog.records
                if record.name == "incident_record.intake" and "names no firing" in record.message
                and getattr(record, ARGUS_INCIDENT_ID, None) == incident_id]

        if len(said) != times:
            raise AssertionError(
                f"Expected [{times}] warnings that the alert of [{incident_id}] names no "
                f"firing, got {[record.message for record in caplog.records]}."
            )

        return True

    return assertion


def _its_trace_is(expected: dict[str, str]) -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)

        actual = incident.trace_context if incident is not None else "no such incident"

        if actual != expected:
            raise AssertionError(
                f"Expected the incident [{incident_id}] to keep the trace {expected}, "
                f"and it kept {actual}."
            )

        return True

    return assertion
