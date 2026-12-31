"""Grafana's webhook payload, read as the alerts Argus works from.

The outermost edge of the system: a vendor's shape arrives here and nothing
downstream is allowed to know it. So both questions are about the boundary
rather than about the parsing - that the fields Argus needs were found where
Grafana puts them, and that Grafana's own nesting stopped here.

The second is the one with teeth. An `Alert` that carried `labels` through
would let every later reader reach for `alert.labels["service"]` instead of
`alert.service`, and the vendor's shape would be load-bearing everywhere by
the time anybody noticed.

And, where a secret is held, that Grafana is who sent it: what Grafana signs is
the body alone or the body after a timestamp, by how its contact point is set
up, and a delivery signed any other way is refused before it is read.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alert_source import AlertUnreadable, AlertUnverified, OnlyResolved
from alert_source.annotations import (
    ONSET_ANNOTATION,
    STALE_ENTRIES_FOUND_ANNOTATION,
    STALE_ENTRY_KEYS_ANNOTATION,
)
from alert_source.grafana import (
    ALERTS,
    ANNOTATIONS,
    GENERATOR_URL,
    GRAFANA_SOURCE,
    LABELS,
    RESOLVED,
    SERVICE_LABEL,
    SIGNATURE_HEADER,
    STATUS,
    GrafanaAlerts,
    SignedGrafanaAlerts,
    parse_grafana_alert,
    reports_only_resolutions,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    on_a_small_stack,
    one_record_was_logged,
    the_answer_was,
    the_logged_error_left_out,
)
from core import to_iso
from core.models import ALERT_FIRING, NOTIFICATION_KEY, AlarmClaim, Alert, Reference, Urgency

from alert_source_test.framework.builders import FIRING, a_grafana_payload
from alert_source_test.framework.grafana_world import (
    as_grafana_sends,
    as_grafana_signs,
    as_grafana_signs_at,
)

SOME_ALERT = Alert(service="some-service", alert_name="SomeAlert")

SOME_SECRET = "some-webhook-secret"

# What a contact point was told to call the header it sends its timestamp in:
# Grafana has no name of its own for it.
SOME_TIMESTAMP_HEADER = "X-Some-Timestamp"
NOW = datetime(2026, 12, 27, 9, 30, tzinfo=UTC)

# How far from now a delivery may say it was signed and still be believed.
THE_LONGEST_BELIEVED = timedelta(minutes=5)

SOME_RULE = "some-rule"
DONT_CARE_HEADERS: dict[str, str] = {}


@pytest.mark.unit
def test_a_delivery_is_read_as_the_alert_it_carries() -> None:
    # The port's question: the bytes that arrived, read as Argus's own alert.
    some_payload = a_grafana_payload(service="kuki-service", rule_uid=SOME_RULE)

    Scenario() \
        .when(
            lambda: GrafanaAlerts().parse_delivery(json.dumps(some_payload).encode(),
                                                   DONT_CARE_HEADERS)
        ) \
        .then(the_answer_was((parse_grafana_alert(some_payload),)))


@pytest.mark.unit
def test_a_notification_about_two_services_is_an_alert_for_each_naming_its_own_firings() -> None:
    # An incident finds itself again by the firings it holds. Holding another
    # service's, it would be no wrong match today and a wrong record for ever.
    # A resolved alert goes with its own service, and with nobody where that
    # service is not firing.
    some_service, another_service = "some-service", "another-service"
    a_group_key = '{}:{alertname="HighErrorRate"}'

    Scenario() \
        .given(
            notification := _a_notification_carrying(
                a_grafana_payload(service="a-service-that-recovered", fingerprint="aa11",
                                  status=RESOLVED, group_key=a_group_key),
                a_grafana_payload(service=some_service, fingerprint="bb22"),
                a_grafana_payload(service=another_service, fingerprint="cc33"),
                a_grafana_payload(service=some_service, fingerprint="dd44", status=RESOLVED)
            )
        ) \
        .when(
            lambda: GrafanaAlerts().parse_delivery(json.dumps(notification).encode(),
                                                   DONT_CARE_HEADERS)
        ) \
        .then(the_answer_was((
            parse_grafana_alert(_a_notification_carrying(
                a_grafana_payload(service=some_service, fingerprint="bb22",
                                  group_key=a_group_key),
                a_grafana_payload(service=some_service, fingerprint="dd44", status=RESOLVED)
            )),
            parse_grafana_alert(a_grafana_payload(service=another_service, fingerprint="cc33",
                                                  group_key=a_group_key))
        )))


@pytest.mark.unit
def test_a_notification_about_two_rules_of_one_service_is_an_alert_for_each() -> None:
    # The first alone would leave nobody told that the second had fired. Each keeps its
    # own rule's firings, and the one key the group is paged under.
    some_service, another_rule = "some-service", "another-rule"
    a_group_key = '{}:{service="some-service"}'

    Scenario() \
        .given(
            notification := _a_notification_carrying(
                a_grafana_payload(service=some_service, rule_uid=SOME_RULE, fingerprint="aa11",
                                  group_key=a_group_key),
                a_grafana_payload(service=some_service, rule_uid=another_rule,
                                  fingerprint="bb22"),
                a_grafana_payload(service=some_service, rule_uid=SOME_RULE, fingerprint="cc33",
                                  status=RESOLVED)
            )
        ) \
        .when(
            lambda: GrafanaAlerts().parse_delivery(json.dumps(notification).encode(),
                                                   DONT_CARE_HEADERS)
        ) \
        .then(the_answer_was((
            parse_grafana_alert(_a_notification_carrying(
                a_grafana_payload(service=some_service, rule_uid=SOME_RULE, fingerprint="aa11",
                                  group_key=a_group_key),
                a_grafana_payload(service=some_service, rule_uid=SOME_RULE, fingerprint="cc33",
                                  status=RESOLVED)
            )),
            parse_grafana_alert(a_grafana_payload(service=some_service, rule_uid=another_rule,
                                                  fingerprint="bb22", group_key=a_group_key))
        )))


@pytest.mark.unit
def test_an_alert_whose_link_is_none_keeps_no_other_rule_s_of_its_service_from_being_read(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A bracket never closed: no address, so no rule to be told by.
    readable = a_grafana_payload(service="some-service", rule_uid=SOME_RULE)

    Scenario() \
        .given(
            notification := json.dumps(_a_notification_carrying(
                a_grafana_payload(service="some-service", generator_url="http://[some-host"),
                readable
            )).encode()
        ) \
        .when(
            lambda: GrafanaAlerts().parse_delivery(notification, DONT_CARE_HEADERS)
        ) \
        .then(all_of(
            the_answer_was((parse_grafana_alert(readable),)),
            one_record_was_logged(caplog, "alert_source.grafana", logging.WARNING,
                                  "a service's alert could not be read, and opens no incident",
                                  values={"service": "some-service"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize("beside_it", [
    a_grafana_payload(service="another-service", status=RESOLVED),
    a_grafana_payload(service="some-service", rule_uid=SOME_RULE, status=RESOLVED),
    a_grafana_payload(service="some-service", alert_name="AnotherAlert")
], ids=["another-service-that-resolved", "another-rule-that-resolved",
        "one-of-no-rule-either"])
def test_an_alert_beside_the_one_read_that_no_other_rule_is_failing_by_is_no_alert_more(
    beside_it: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            notification := json.dumps(_a_notification_carrying(
                a_grafana_payload(service="some-service", alert_name="SomeAlert"), beside_it
            )).encode()
        ) \
        .when(
            lambda: GrafanaAlerts().parse_delivery(notification, DONT_CARE_HEADERS)
        ) \
        .then(all_of(
            _it_is_read_as(("some-service", "SomeAlert")),
            _nothing_was_logged(caplog)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("unreadable_comes", ["first", "last"])
def test_a_service_whose_alert_cannot_be_read_keeps_no_other_s_from_being_read(
    unreadable_comes: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Refused whole, the delivery would not be sent again, and a service that is
    # failing would open nothing over another rule's mistake.
    held = "kuki-secret"
    readable = a_grafana_payload(service="some-service")
    unreadable = a_grafana_payload(service="another-service", starts_at=held)
    in_order = (unreadable, readable) if unreadable_comes == "first" else (readable, unreadable)

    Scenario() \
        .given(
            notification := json.dumps(_a_notification_carrying(*in_order)).encode()
        ) \
        .when(
            lambda: GrafanaAlerts().parse_delivery(notification, DONT_CARE_HEADERS)
        ) \
        .then(all_of(
            the_answer_was((parse_grafana_alert(readable),)),
            one_record_was_logged(caplog, "alert_source.grafana", logging.WARNING,
                                  "a service's alert could not be read, and opens no incident",
                                  values={"service": "another-service"}),
            _the_log_says_and_leaves_out(caplog, says="started_at: ", leaves_out=held)
        ))


@pytest.mark.unit
def test_an_alert_naming_no_service_beside_one_that_does_is_said_and_left_out(
    caplog: pytest.LogCaptureFixture
) -> None:
    readable = a_grafana_payload(service="some-service")
    naming_none = a_grafana_payload()
    del naming_none[ALERTS][0][LABELS][SERVICE_LABEL]

    Scenario() \
        .given(
            notification := json.dumps(_a_notification_carrying(naming_none, readable)).encode()
        ) \
        .when(
            lambda: GrafanaAlerts().parse_delivery(notification, DONT_CARE_HEADERS)
        ) \
        .then(all_of(
            the_answer_was((parse_grafana_alert(readable),)),
            one_record_was_logged(caplog, "alert_source.grafana", logging.WARNING,
                                  "a service's alert could not be read, and opens no incident",
                                  values={"service": None, "why": repr(KeyError(SERVICE_LABEL))})
        ))


@pytest.mark.unit
def test_a_notification_none_of_whose_services_can_be_read_is_refused_as_the_first_is() -> None:
    naming_no_labels = {ALERTS: [{STATUS: FIRING}]}
    refused_too = a_grafana_payload(starts_at="dont care")

    Scenario() \
        .given(
            notification := json.dumps(
                _a_notification_carrying(naming_no_labels, refused_too)
            ).encode()
        ) \
        .when(attempting(lambda: GrafanaAlerts().parse_delivery(notification,
                                                                DONT_CARE_HEADERS))) \
        .then(all_of(
            an_error_was_raised(AlertUnreadable),
            _it_says(repr(KeyError(LABELS)))
        ))


@pytest.mark.unit
def test_a_delivery_of_resolutions_alone_is_read_as_only_resolved() -> None:
    a_resolution = a_grafana_payload(rule_uid=SOME_RULE, status=RESOLVED)

    Scenario() \
        .when(
            lambda: GrafanaAlerts().parse_delivery(json.dumps(a_resolution).encode(),
                                                   DONT_CARE_HEADERS)
        ) \
        .then(the_answer_was(OnlyResolved()))


@pytest.mark.unit
@pytest.mark.parametrize("body", [
    b"not json at all",
    b"[]",
    json.dumps({ALERTS: [{STATUS: FIRING}]}).encode(),
    json.dumps({ALERTS: FIRING}).encode(),
    json.dumps({ALERTS: [FIRING]}).encode(),
    b"[" * 100_000
], ids=["not-json", "not-an-object", "an-alert-naming-no-service", "alerts-that-are-a-string",
        "alerts-that-are-not-objects", "nested-deeper-than-python-reads"])
def test_a_delivery_not_in_grafana_s_shape_is_unreadable(body: bytes) -> None:
    # The sender's input rather than a fault here: refused, and said why.
    Scenario() \
        .when(attempting(on_a_small_stack(
            lambda: GrafanaAlerts().parse_delivery(body, DONT_CARE_HEADERS)
        ))) \
        .then(an_error_was_raised(AlertUnreadable))


@pytest.mark.unit
def test_a_delivery_it_cannot_read_says_what_was_wrong_as_the_error_that_found_it() -> None:
    # What the sender is told after "the alert could not be read: ", so whoever
    # configured it can find the field.
    an_alert_naming_no_labels = json.dumps({ALERTS: [{STATUS: FIRING}]}).encode()

    Scenario() \
        .when(attempting(lambda: GrafanaAlerts().parse_delivery(an_alert_naming_no_labels,
                                                                DONT_CARE_HEADERS))) \
        .then(all_of(
            an_error_was_raised(AlertUnreadable),
            _it_says(repr(KeyError(LABELS)))
        ))


@pytest.mark.unit
def test_a_field_the_alert_refuses_is_said_by_its_name_and_never_by_what_it_held() -> None:
    # What a notification holds is the estate's, and a refusal goes into the log
    # and back to whoever sent it.
    held = "kuki-secret"
    a_notification = json.dumps(a_grafana_payload(starts_at=held)).encode()

    Scenario() \
        .when(attempting(lambda: GrafanaAlerts().parse_delivery(a_notification,
                                                                DONT_CARE_HEADERS))) \
        .then(all_of(
            an_error_was_raised(AlertUnreadable),
            _it_mentions("started_at: "),
            the_logged_error_left_out(held)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("annotated", [
    pytest.param({ONSET_ANNOTATION: ""}, id="an-onset-its-template-left-empty"),
    pytest.param({STALE_ENTRY_KEYS_ANNOTATION: "product:7,product:8,product:9",
                  STALE_ENTRIES_FOUND_ANNOTATION: "40"}, id="three-keys-of-forty"),
    pytest.param({STALE_ENTRY_KEYS_ANNOTATION: "product:7,red",
                  STALE_ENTRIES_FOUND_ANNOTATION: "1"}, id="one-key-with-a-comma-in-it")
])
def test_an_alert_one_of_whose_annotations_cannot_be_read_is_an_alert_without_it(
    annotated: dict[str, str]
) -> None:
    # Every one of them is optional. Refused over it, the delivery opens nothing,
    # and the service it is about goes on failing with nobody told.
    without_it = a_grafana_payload(service="some-service")
    a_payload = a_grafana_payload(service="some-service")
    a_payload[ALERTS][0][ANNOTATIONS] |= annotated

    Scenario() \
        .when(lambda: GrafanaAlerts().parse_delivery(json.dumps(a_payload).encode(),
                                                     DONT_CARE_HEADERS)) \
        .then(the_answer_was((parse_grafana_alert(without_it),)))


@pytest.mark.unit
@pytest.mark.parametrize(("body", "said"), [
    (b'{"alerts": "kuki-secret \xff"}', "a notification is [utf-8] text: invalid start byte"),
    (json.dumps(a_grafana_payload(group_key="kuki-secret \ud800")).encode(),
     "a notification is [utf-8] text: surrogates not allowed"),
    (json.dumps(a_grafana_payload(generator_url="http://[kuki-secret]/alerting/x")).encode(),
     repr(ValueError(f"[{GENERATOR_URL}] is not a link")))
], ids=["a-body-that-is-not-text", "a-key-that-is-not-text", "a-link-that-is-not-one"])
def test_a_notification_python_cannot_read_is_said_without_what_it_held(body: bytes,
                                                                        said: str) -> None:
    # Python's own errors for these quote the text they were given.
    Scenario() \
        .when(attempting(lambda: GrafanaAlerts().parse_delivery(body, DONT_CARE_HEADERS))) \
        .then(all_of(
            an_error_was_raised(AlertUnreadable),
            _it_says(said),
            the_logged_error_left_out("kuki-secret")
        ))


@pytest.mark.unit
def test_parse_grafana_alert_maps_labels_to_alert_fields() -> None:
    some_service = "checkout"
    some_alert_name = "HighErrorRate"

    Scenario() \
        .given(
            payload := a_grafana_payload(service=some_service, alert_name=some_alert_name)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_read(
                service=some_service, alert_name=some_alert_name, severity="critical"
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("severity", "urgency"),
    [
        pytest.param("critical", Urgency.FIRST, id="critical"),
        pytest.param("Critical", Urgency.FIRST, id="in-another-case"),
        pytest.param("warning", Urgency.LAST, id="warning"),
        pytest.param("info", Urgency.LAST, id="info"),
        pytest.param("sev-kuki", Urgency.UNSAID, id="a-word-of-somebody-s-own"),
        pytest.param(None, Urgency.UNSAID, id="none-named")
    ]
)
def test_how_soon_an_alert_is_walked_is_read_from_its_severity(severity: str | None,
                                                               urgency: Urgency) -> None:
    # A label is free text. A word nobody here knows is no reason to put an incident
    # before one said to be critical, or behind one said to be a warning.
    Scenario() \
        .given(
            payload := a_grafana_payload(severity=severity)
        ) \
        .when(
            lambda: parse_grafana_alert(payload).urgency
        ) \
        .then(
            the_answer_was(urgency)
        )


@pytest.mark.unit
def test_parse_grafana_alert_does_not_leak_grafana_labels_nesting() -> None:
    Scenario() \
        .given(
            payload := a_grafana_payload()
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _nothing_of_grafanas_came_through(LABELS)
        )


@pytest.mark.unit
def test_parse_grafana_alert_reads_an_onset_the_alert_states() -> None:
    # Almost no alert states one, and this is why the field exists at all: a
    # rule that fires on a series reports a minute Argus measures for itself,
    # where a check reporting what it found says when the writing went wrong
    # and fired a week later. `startsAt` is the second of those and cannot be
    # the first, so the onset travels beside it rather than in it.
    stated_onset = "2026-09-22T14:10:00Z"

    Scenario() \
        .given(
            payload := a_grafana_payload(onset=stated_onset)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_read_an_onset_of(stated_onset)
        )


@pytest.mark.unit
def test_parse_grafana_alert_leaves_the_onset_unset_when_none_is_stated() -> None:
    # The ordinary alert, and the branch every existing incident takes. An
    # onset invented here would be a measured minute's rival with none of its
    # evidence - and worse, it would be `startsAt`, which is when somebody
    # noticed rather than when it began.
    Scenario() \
        .given(
            payload := a_grafana_payload()
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_read_an_onset_of(None)
        )


@pytest.mark.unit
def test_parse_grafana_alert_reads_the_stale_cache_keys_an_alert_names() -> None:
    # One annotation holding a comma-separated list, which is what a check
    # templating its finding into an alert actually produces. The keys are
    # addresses rather than descriptions: the format belongs to whoever wrote the
    # cache, so the parser lifts them and composes none.
    #
    # The count travels beside them and is not redundant. Split this list on the
    # wrong character and it comes out longer than the count; truncate it and it
    # comes out shorter. Either way neither is used, and the log says so.
    the_keys = ("io:summary:s-0007", "io:summary:s-0002")

    Scenario() \
        .given(
            payload := a_grafana_payload(stale_entry_keys=the_keys)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_read_the_stale_keys(the_keys)
        )


@pytest.mark.unit
def test_parse_grafana_alert_leaves_the_stale_keys_unset_when_none_are_named() -> None:
    # Every alert that is not this one mode's. Unset rather than empty, as the
    # onset is: an empty tuple would say a check compared a cache against its
    # records and found everything in order, which no ordinary alert claims.
    Scenario() \
        .given(
            payload := a_grafana_payload()
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_read_the_stale_keys(None)
        )


@pytest.mark.unit
def test_parse_grafana_alert_reads_the_kind_of_claim_a_rule_makes() -> None:
    # What a rule looked at is the one thing about an alert that decides whether
    # a window holding no departure contradicts it. A check comparing stored
    # totals against the records behind them is not contradicted by any series,
    # because no series was ever its subject - and only the rule knows that, so
    # only the rule can say it.
    Scenario() \
        .given(
            payload := a_grafana_payload(claim=AlarmClaim.ITS_OWN_FINDING)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_read_a_claim_of(AlarmClaim.ITS_OWN_FINDING)
        )


@pytest.mark.unit
def test_parse_grafana_alert_takes_an_unspoken_claim_for_a_series_condition() -> None:
    # Every alert that exists today, and the reason the default is this way
    # round. Read as a finding instead, a well service would be unfalsifiable:
    # nothing Argus retrieves could ever contradict an alarm about something no
    # series carries, so every spurious page would survive its own refutation.
    Scenario() \
        .given(
            payload := a_grafana_payload()
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_read_a_claim_of(AlarmClaim.A_SERIES_CONDITION)
        )


@pytest.mark.unit
def test_parse_grafana_alert_takes_a_claim_it_does_not_recognise_the_same_way() -> None:
    # A rule from a stack nobody here configured, which is the case the default
    # exists for rather than an error to refuse. Argus is not the only thing
    # writing rules against this estate, and an alert rejected at the boundary is
    # an incident nobody is told about.
    Scenario() \
        .given(
            payload := a_grafana_payload(claim="whatever-some-other-tool-writes")
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_read_a_claim_of(AlarmClaim.A_SERIES_CONDITION)
        )


@pytest.mark.unit
def test_parse_grafana_alert_reads_the_rule_the_alert_names() -> None:
    # Which rule fired, so that whether it has stopped firing can be asked of it.
    # Carried as a reference that names no vendor: a mitigation judged by the
    # rule reaches it through a port, and Grafana is one adapter behind it.
    Scenario() \
        .given(
            payload := a_grafana_payload(rule_uid=SOME_RULE)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_the_rule(SOME_RULE)
        )


@pytest.mark.unit
def test_parse_grafana_alert_finds_the_rule_in_the_link_the_documentation_shows() -> None:
    # Grafana's webhook has no field naming the rule; the link to it does. The
    # documentation shows that link as `/alerting/<uid>/edit` where the releases
    # build `/alerting/grafana/<uid>/view`, so what follows the uid is not read.
    some_rule = "1afz29v7z"

    Scenario() \
        .given(
            payload := a_grafana_payload(
                generator_url=f"https://play.grafana.org/alerting/{some_rule}/edit"
            )
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_the_rule(some_rule)
        )


@pytest.mark.unit
@pytest.mark.parametrize("generator_url", [
    # Served under a path of its own, behind a proxy that hosts other things.
    f"https://ops.example/grafana/alerting/grafana/{SOME_RULE}/view",
    f"https://grafana.example/alerting/grafana/{SOME_RULE}/",
    f"https://grafana.example/alerting/grafana/{SOME_RULE}"
])
def test_parse_grafana_alert_finds_the_rule_wherever_grafana_is_served_and_however_the_link_ends(
    generator_url: str
) -> None:
    Scenario() \
        .given(
            payload := a_grafana_payload(generator_url=generator_url)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_the_rule(SOME_RULE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("generator_url", [
    "https://grafana.example/d/some-dashboard",
    "https://grafana.example/alerting/",
    "https://grafana.example/alerting/grafana/"
])
def test_parse_grafana_alert_names_no_rule_from_a_link_that_names_none(
    generator_url: str
) -> None:
    # A link elsewhere, or to the alerting pages with no rule in it. Read as a
    # rule regardless, whatever segment was found would be asked after as one.
    Scenario() \
        .given(
            payload := a_grafana_payload(generator_url=generator_url)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_the_rule(None)
        )


@pytest.mark.unit
def test_parse_grafana_alert_reads_the_alert_that_is_firing() -> None:
    # A notification carries every alert of its group, and one that resolved can
    # come first. It never starts an incident, so the one read is the one firing.
    the_rule = "some-rule-still-firing"
    some_resolved = a_grafana_payload(rule_uid="some-rule-that-resolved", status=RESOLVED)
    some_firing = a_grafana_payload(rule_uid=the_rule)

    Scenario() \
        .given(
            payload := {**some_firing, ALERTS: [*some_resolved[ALERTS], *some_firing[ALERTS]]}
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_the_rule(the_rule)
        )


@pytest.mark.unit
def test_parse_grafana_alert_names_no_rule_when_the_alert_names_none() -> None:
    # Unset rather than guessed from the alert's name, which is a title several
    # rules can share.
    Scenario() \
        .given(
            payload := a_grafana_payload()
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_the_rule(None)
        )


@pytest.mark.unit
def test_parse_grafana_alert_names_the_incident_by_the_key_grafana_pages_with() -> None:
    # Grafana stamps everything it sends a paging tool with a key of its own
    # making, and that key is what the paging tool hands back when a person
    # resolves the incident there. Both values were read off a real Grafana
    # (13.2.3): the group key from its webhook, and the key PagerDuty recorded
    # for the incident Grafana opened from the same notification.
    grafanas_group_key = '{}:{alertname="SpikeAlwaysFiring"}'
    the_key_pagerduty_recorded = (
        "61118811129051d2ae8f1e4a0e1ba2b37f38f44a73bf44cb0b29ce81df1f57d3"
    )

    Scenario() \
        .given(
            payload := a_grafana_payload(group_key=grafanas_group_key)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_the_incident_by(Reference(
                source=GRAFANA_SOURCE, kind=NOTIFICATION_KEY, value=the_key_pagerduty_recorded
            ))
        )


@pytest.mark.unit
def test_parse_grafana_alert_names_the_incident_no_other_way_without_a_group_key() -> None:
    # A sender that is Grafana-shaped without being Grafana - a test, a script -
    # sends no group key, and pages no tool with one either.
    Scenario() \
        .given(
            payload := a_grafana_payload()
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_the_incident_by()
        )


@pytest.mark.unit
def test_parse_grafana_alert_names_the_incident_by_every_firing_the_notification_carries() -> None:
    # A reminder lists the group's alerts in whatever order Grafana keeps
    # them, and one that resolved is still a firing the incident knew. Each is
    # a name the next notification can be matched by, whichever comes first.
    some_firing = a_grafana_payload(fingerprint="a1b2c3d4e5f60718")
    some_resolved = a_grafana_payload(fingerprint="0f1e2d3c4b5a6978", status=RESOLVED)

    Scenario() \
        .given(
            payload := {**some_firing, ALERTS: [*some_resolved[ALERTS], *some_firing[ALERTS]]}
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_this_many_firings(2)
        )


@pytest.mark.unit
def test_a_reminder_of_a_firing_names_it_as_the_first_notification_did() -> None:
    # What a reminder is matched to its incident by. Another alert ahead of it
    # in the list changes nothing about this one.
    some_fingerprint = "a1b2c3d4e5f60718"
    the_first = a_grafana_payload(fingerprint=some_fingerprint)
    another = a_grafana_payload(fingerprint="0f1e2d3c4b5a6978",
                                starts_at="2026-08-14T11:40:00Z")
    a_reminder = {**the_first, ALERTS: [*another[ALERTS], *the_first[ALERTS]]}

    Scenario() \
        .when(
            lambda: (parse_grafana_alert(the_first), parse_grafana_alert(a_reminder))
        ) \
        .then(
            _the_second_names_every_firing_the_first_did()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("fingerprint", "starts_at"), [
    ("a1b2c3d4e5f60718", "2026-08-14T12:05:00Z"),
    ("0f1e2d3c4b5a6978", "2026-08-14T10:15:00Z")
], ids=["the-same-alert-firing-again", "another-alert-starting-together"])
def test_a_firing_is_named_apart_from_any_other(fingerprint: str, starts_at: str) -> None:
    # The same alert stopping and starting again is a new firing, and a new
    # incident; another alert of the group is another firing, whenever it
    # began.
    the_first = a_grafana_payload(fingerprint="a1b2c3d4e5f60718",
                                  starts_at="2026-08-14T10:15:00Z")
    the_other = a_grafana_payload(fingerprint=fingerprint, starts_at=starts_at)

    Scenario() \
        .when(
            lambda: (parse_grafana_alert(the_first), parse_grafana_alert(the_other))
        ) \
        .then(
            _the_two_name_no_firing_alike()
        )


@pytest.mark.unit
def test_an_alert_with_no_fingerprint_names_no_firing() -> None:
    # A sender shaped like Grafana without being it: nothing in the alert says
    # which alert it is, and a start alone is shared by every alert that began
    # in that second.
    Scenario() \
        .given(
            payload := a_grafana_payload()
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            _it_names_this_many_firings(0)
        )


@pytest.mark.unit
def test_a_notification_of_resolved_alerts_alone_reports_only_resolutions() -> None:
    some_resolved = a_grafana_payload(rule_uid="some-rule-that-resolved", status=RESOLVED)
    some_other_resolved = a_grafana_payload(rule_uid="some-other-rule", status=RESOLVED)

    Scenario() \
        .given(
            payload := {
                **some_resolved,
                ALERTS: [*some_resolved[ALERTS], *some_other_resolved[ALERTS]]
            }
        ) \
        .when(
            lambda: reports_only_resolutions(payload)
        ) \
        .then(
            _it_reports_only_resolutions(expected=True)
        )


@pytest.mark.unit
def test_a_notification_with_one_alert_still_firing_reports_more_than_resolutions() -> None:
    # The envelope here reads `resolved`, and is not what decides: the one
    # alert still firing is what opens an incident.
    some_resolved = a_grafana_payload(rule_uid="some-rule-that-resolved", status=RESOLVED)
    some_firing = a_grafana_payload(rule_uid="some-rule-still-firing")

    Scenario() \
        .given(
            payload := {
                **some_resolved,
                ALERTS: [*some_resolved[ALERTS], *some_firing[ALERTS]]
            }
        ) \
        .when(
            lambda: reports_only_resolutions(payload)
        ) \
        .then(
            _it_reports_only_resolutions(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize("payload", [
    {**a_grafana_payload(), ALERTS: []},
    {key: value for key, value in a_grafana_payload().items() if key != ALERTS}
], ids=["empty", "absent"])
def test_a_notification_of_no_alerts_reports_only_resolutions(payload: dict[str, object]) -> None:
    # Nothing in it is firing, so it opens nothing: answered as a notification
    # of resolutions is, rather than refused.
    Scenario() \
        .when(
            lambda: reports_only_resolutions(payload)
        ) \
        .then(
            _it_reports_only_resolutions(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize("payload", [
    {**a_grafana_payload(), ALERTS: []},
    {key: value for key, value in a_grafana_payload().items() if key != ALERTS}
], ids=["empty", "absent"])
def test_a_notification_of_no_alerts_is_logged_as_a_warning(
    payload: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    # Answered as resolutions are, so it opens nothing - but Grafana never
    # sends one, and whatever did is worth a look.
    Scenario() \
        .when(
            lambda: reports_only_resolutions(payload)
        ) \
        .then(
            one_record_was_logged(caplog, "alert_source.grafana", logging.WARNING,
                                  "notification carried no alerts")
        )


@pytest.mark.unit
def test_a_signature_grafana_s_own_code_makes_is_verified() -> None:
    # Spelled out rather than computed, so that it is Grafana's construction
    # held to and not this suite's copy of it: the HMAC-SHA256 of the body
    # under the secret, in lower-case hex with nothing before it.
    #   printf '{"alerts": []}' | openssl dgst -sha256 -hmac some-webhook-secret
    a_body = b'{"alerts": []}'
    its_signature = "d9d298397dbf17b9b28a428010df3cf401e675c63b42eb6d5cc4a28bb96a275f"

    Scenario() \
        .when(lambda: SignedGrafanaAlerts(SOME_SECRET).parse_delivery(
            a_body, {"X-Grafana-Alerting-Signature": its_signature}
        )) \
        .then(the_answer_was(OnlyResolved()))


@pytest.mark.unit
def test_a_signature_under_a_header_name_cased_otherwise_is_read() -> None:
    # Header names are case-insensitive, and a web framework may hand them on
    # lower-cased.
    a_delivery = as_grafana_sends(SOME_ALERT)
    lower_cased = {name.lower(): value
                   for name, value in as_grafana_signs(a_delivery, SOME_SECRET).items()}

    Scenario() \
        .when(lambda: SignedGrafanaAlerts(SOME_SECRET).parse_delivery(a_delivery, lower_cased)) \
        .then(the_answer_was((SOME_ALERT,)))


@pytest.mark.unit
@pytest.mark.parametrize("malformed", [
    pytest.param("", id="empty"),
    pytest.param("not a digest", id="no-hex"),
    pytest.param("d\xe9j\xe0-vu", id="not-ascii")
])
def test_a_signature_that_is_no_digest_is_unverified(malformed: str) -> None:
    # Whoever found the address chooses what is in this header, so whatever it
    # holds is a refusal and never an error of Argus's.
    a_delivery = as_grafana_sends(SOME_ALERT)

    Scenario() \
        .when(attempting(lambda: SignedGrafanaAlerts(SOME_SECRET).parse_delivery(
            a_delivery, {SIGNATURE_HEADER: malformed}
        ))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
def test_an_alert_signed_with_its_timestamp_is_read() -> None:
    a_delivery = as_grafana_sends(SOME_ALERT)

    Scenario() \
        .given(headers := as_grafana_signs_at(NOW, a_delivery, SOME_SECRET,
                                              timestamp_header=SOME_TIMESTAMP_HEADER)) \
        .when(lambda: SignedGrafanaAlerts(SOME_SECRET, timestamp_header=SOME_TIMESTAMP_HEADER,
                                          now=lambda: NOW).parse_delivery(a_delivery, headers)) \
        .then(the_answer_was((SOME_ALERT,)))


@pytest.mark.unit
@pytest.mark.parametrize("away_from_now", [
    pytest.param(-THE_LONGEST_BELIEVED - timedelta(seconds=1), id="too-long-ago"),
    pytest.param(THE_LONGEST_BELIEVED + timedelta(seconds=1), id="too-far-ahead")
])
def test_an_alert_signed_too_far_from_now_is_unverified(away_from_now: timedelta) -> None:
    # The signature covers the timestamp, so a recorded delivery stays correctly
    # signed for ever and only its age gives a replay away.
    a_delivery = as_grafana_sends(SOME_ALERT)

    Scenario() \
        .given(headers := as_grafana_signs_at(NOW + away_from_now, a_delivery, SOME_SECRET,
                                              timestamp_header=SOME_TIMESTAMP_HEADER)) \
        .when(attempting(lambda: SignedGrafanaAlerts(
            SOME_SECRET, timestamp_header=SOME_TIMESTAMP_HEADER, now=lambda: NOW
        ).parse_delivery(a_delivery, headers))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
@pytest.mark.parametrize("away_from_now", [
    pytest.param(-THE_LONGEST_BELIEVED, id="ago"),
    pytest.param(THE_LONGEST_BELIEVED, id="ahead")
])
def test_an_alert_signed_as_far_from_now_as_is_believed_is_read(away_from_now: timedelta) -> None:
    a_delivery = as_grafana_sends(SOME_ALERT)

    Scenario() \
        .given(headers := as_grafana_signs_at(NOW + away_from_now, a_delivery, SOME_SECRET,
                                              timestamp_header=SOME_TIMESTAMP_HEADER)) \
        .when(lambda: SignedGrafanaAlerts(SOME_SECRET, timestamp_header=SOME_TIMESTAMP_HEADER,
                                          now=lambda: NOW).parse_delivery(a_delivery, headers)) \
        .then(the_answer_was((SOME_ALERT,)))


@pytest.mark.unit
def test_an_alert_whose_timestamp_was_changed_after_it_was_signed_is_unverified() -> None:
    # A replay made young again.
    a_delivery = as_grafana_sends(SOME_ALERT)
    signed_long_ago = as_grafana_signs_at(NOW - timedelta(days=1), a_delivery, SOME_SECRET,
                                          timestamp_header=SOME_TIMESTAMP_HEADER)

    Scenario() \
        .given(headers := {**signed_long_ago, SOME_TIMESTAMP_HEADER: str(int(NOW.timestamp()))}) \
        .when(attempting(lambda: SignedGrafanaAlerts(
            SOME_SECRET, timestamp_header=SOME_TIMESTAMP_HEADER, now=lambda: NOW
        ).parse_delivery(a_delivery, headers))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
@pytest.mark.parametrize("sent", [
    pytest.param({}, id="absent"),
    pytest.param({SOME_TIMESTAMP_HEADER: ""}, id="empty"),
    pytest.param({SOME_TIMESTAMP_HEADER: "some-moment"}, id="not-a-number"),
    pytest.param({SOME_TIMESTAMP_HEADER: "\xb2"}, id="a-digit-that-is-no-number")
])
def test_an_alert_whose_timestamp_cannot_be_read_is_unverified(sent: dict[str, str]) -> None:
    # Signed over the very text it was sent with, so the timestamp is all that
    # is wrong with it.
    a_delivery = as_grafana_sends(SOME_ALERT)
    signed = sent.get(SOME_TIMESTAMP_HEADER, "").encode() + b":" + a_delivery

    Scenario() \
        .given(headers := {**as_grafana_signs(signed, SOME_SECRET), **sent}) \
        .when(attempting(lambda: SignedGrafanaAlerts(
            SOME_SECRET, timestamp_header=SOME_TIMESTAMP_HEADER, now=lambda: NOW
        ).parse_delivery(a_delivery, headers))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
def test_an_alert_signed_over_its_body_alone_is_unverified_where_a_timestamp_is_expected() -> None:
    # Believed, it would be one a replay could be made of by leaving the
    # timestamp out.
    a_delivery = as_grafana_sends(SOME_ALERT)

    Scenario() \
        .given(headers := {**as_grafana_signs(a_delivery, SOME_SECRET),
                           SOME_TIMESTAMP_HEADER: str(int(NOW.timestamp()))}) \
        .when(attempting(lambda: SignedGrafanaAlerts(
            SOME_SECRET, timestamp_header=SOME_TIMESTAMP_HEADER, now=lambda: NOW
        ).parse_delivery(a_delivery, headers))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
def test_an_alert_signed_with_the_wrong_secret_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A secret rotated on one side only, or somebody who is not Grafana - and
    # whether it was signed at all is the first thing that tells them apart.
    a_delivery = as_grafana_sends(SOME_ALERT)

    Scenario() \
        .given(headers := as_grafana_signs(a_delivery, "not-the-secret")) \
        .when(attempting(lambda: SignedGrafanaAlerts(SOME_SECRET).parse_delivery(
            a_delivery, headers
        ))) \
        .then(
            one_record_was_logged(caplog, "alert_source.grafana", logging.WARNING,
                                  "alert signature rejected",
                                  values={"signed": True})
        )


def _a_notification_carrying(first: dict[str, Any], *others: dict[str, Any]) -> dict[str, Any]:
    """One notification with the alerts of all of them, in the envelope of the first."""
    return {**first, ALERTS: [alert for each in (first, *others) for alert in each[ALERTS]]}


def _it_is_read_as(
    *expected: tuple[str, str]
) -> Assertion[tuple[Alert, ...] | OnlyResolved]:
    """The service and the name of each alert, in order."""
    def assertion(read: tuple[Alert, ...] | OnlyResolved) -> bool:
        alerts = () if isinstance(read, OnlyResolved) else read
        named = tuple((alert.service, alert.alert_name) for alert in alerts)

        if named != expected:
            raise AssertionError(f"Expected the alerts {expected}, got {read}")

        return True

    return assertion


def _nothing_was_logged(caplog: pytest.LogCaptureFixture) -> Assertion[object]:
    def assertion(_: object) -> bool:
        said = [record.getMessage() for record in caplog.records]

        if said:
            raise AssertionError(f"Expected nothing logged, got {said}")

        return True

    return assertion


def _the_log_says_and_leaves_out(caplog: pytest.LogCaptureFixture,
                                 *,
                                 says: str,
                                 leaves_out: str) -> Assertion[object]:
    """What the one record logged gives as its reason - and that nothing the
    notification held is in the record, whichever field would carry it."""
    def assertion(_: object) -> bool:
        why = [str(getattr(record, "why", "")) for record in caplog.records]
        whole = [str(vars(record)) for record in caplog.records]

        if not any(says in each for each in why):
            raise AssertionError(f"Expected a reason saying [{says}], got {why}")

        if any(leaves_out in each for each in whole):
            raise AssertionError(f"Expected [{leaves_out}] in no record, got {whole}")

        return True

    return assertion


def _it_says(expected: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if str(error) != expected:
            raise AssertionError(f"Expected the refusal to say [{expected}], got [{error}].")

        return True

    return assertion


def _it_mentions(expected: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if expected not in str(error):
            raise AssertionError(f"Expected the refusal to mention [{expected}], got [{error}].")

        return True

    return assertion


def _it_read(service: str, alert_name: str, severity: str) -> Assertion[Alert]:
    """The three fields lifted out of Grafana's labels, checked together.

    Together because they are read out of one nested mapping by three separate
    lookups: a parser that reached into the wrong alert of the list, or the
    wrong key, gets more than one of them wrong at once, and a run of
    assertions stopping at the first would describe a narrower fault than the
    one that happened.
    """
    def assertion(alert: Alert) -> bool:
        wanted = {"service": service, "alert_name": alert_name, "severity": severity}
        wrong = {
            field: (expected, getattr(alert, field))
            for field, expected in wanted.items()
            if getattr(alert, field) != expected
        }
        if wrong:
            raise AssertionError(
                f"Expected the alert to read {wanted}, and {wrong} differed "
                f"(expected, got)."
            )

        return True

    return assertion


def _nothing_of_grafanas_came_through(*fields: str) -> Assertion[Alert]:
    """That the vendor's own field names are absent from what Argus carries.

    Asserted by name rather than by comparing whole shapes, because what is
    being prevented is specific: a later reader finding `alert.labels` and
    using it. An `Alert` that grew other fields is not this failure.
    """
    def assertion(alert: Alert) -> bool:
        leaked = [field for field in fields if hasattr(alert, field)]

        if leaked:
            raise AssertionError(f"Expected Grafana's {leaked} not to survive parsing.")

        return True

    return assertion


def _it_read_a_claim_of(expected: AlarmClaim) -> Assertion[Alert]:
    """What the alert says its rule looked at.

    One assertion for every direction rather than a present/absent pair, for the
    reason the onset has one: the failure worth catching is a parser that answers
    the same way whatever it was handed, and a check that only asked "is it the
    default?" would pass against one that ignored the annotation entirely.
    """
    def assertion(alert: Alert) -> bool:
        if alert.claim is not expected:
            raise AssertionError(
                f"Expected the alert to claim [{expected}], got [{alert.claim}]."
            )

        return True

    return assertion


def _it_read_an_onset_of(expected: str | None) -> Assertion[Alert]:
    """What the alert says about when the incident began, or nothing.

    One assertion for both directions rather than a present/absent pair,
    because the failure worth catching is a parser that answers the same way
    whatever it was handed - and a check that only ever asked "is it set?"
    would pass against one that always set it to the time the alert fired.
    """
    def assertion(alert: Alert) -> bool:
        stated = to_iso(alert.stated_onset) if alert.stated_onset else None

        if stated != expected:
            raise AssertionError(
                f"Expected the alert to state an onset of [{expected}], got "
                f"[{stated}]."
            )

        return True

    return assertion


def _it_read_the_stale_keys(expected: tuple[str, ...] | None) -> Assertion[Alert]:
    """The keys lifted out of one annotation, exactly and in order.

    Identity rather than membership, for the reason the alert's own test gives:
    these are addresses, nothing downstream can check one, and a list that
    arrived short or reordered is still a list of plausible keys.

    `None` is asserted the same way, because the ordinary alert states none and
    an empty tuple would be the parser claiming a check ran and found nothing.
    """
    def assertion(alert: Alert) -> bool:
        if alert.stale_entry_keys != expected:
            raise AssertionError(
                f"Expected the alert to carry the stale keys [{expected}], got "
                f"[{alert.stale_entry_keys}]."
            )

        return True

    return assertion


def _it_names_the_rule(expected: str | None) -> Assertion[Alert]:
    """Which rule the alert says fired, or that it named none."""
    def assertion(alert: Alert) -> bool:
        if alert.rule != expected:
            raise AssertionError(
                f"Expected the alert to name the rule [{expected}], got [{alert.rule}]."
            )

        return True

    return assertion


def _it_names_the_incident_by(*expected: Reference) -> Assertion[Alert]:
    def assertion(alert: Alert) -> bool:
        if alert.references != expected:
            raise AssertionError(
                f"Expected the alert to name its incident by {expected}, got "
                f"{alert.references}."
            )

        return True

    return assertion


def _the_firings_named_by(alert: Alert) -> list[Reference]:
    return [reference for reference in alert.references if reference.kind == ALERT_FIRING]


def _it_names_this_many_firings(expected: int) -> Assertion[Alert]:
    """How many firings the alert names, each Grafana's and distinct."""
    def assertion(alert: Alert) -> bool:
        firings = _the_firings_named_by(alert)
        not_grafanas = [firing for firing in firings if firing.source != GRAFANA_SOURCE]

        distinct = {firing.value for firing in firings}

        if len(distinct) != expected or len(firings) != expected or not_grafanas:
            raise AssertionError(
                f"Expected the alert to name [{expected}] distinct firings, all "
                f"[{GRAFANA_SOURCE}]'s, got {firings}."
            )

        return True

    return assertion


def _the_second_names_every_firing_the_first_did() -> Assertion[tuple[Alert, Alert]]:
    def assertion(alerts: tuple[Alert, Alert]) -> bool:
        first, second = (_the_firings_named_by(alert) for alert in alerts)
        missing = [firing for firing in first if firing not in second]

        if not first:
            raise AssertionError(
                "Expected the first notification to name a firing, and it named none."
            )

        if missing:
            raise AssertionError(
                f"Expected the reminder to name every firing the first notification "
                f"named, {first}, and it did not name {missing}."
            )

        return True

    return assertion


def _the_two_name_no_firing_alike() -> Assertion[tuple[Alert, Alert]]:
    def assertion(alerts: tuple[Alert, Alert]) -> bool:
        first, second = (_the_firings_named_by(alert) for alert in alerts)
        alike = [firing for firing in first if firing in second]

        if not first or not second or alike:
            raise AssertionError(
                f"Expected two firings named apart, got {first} and {second}."
            )

        return True

    return assertion


def _it_reports_only_resolutions(*, expected: bool) -> Assertion[bool]:
    def assertion(only_resolutions: object) -> bool:
        if only_resolutions is not expected:
            raise AssertionError(
                f"Expected the notification to report only resolutions [{expected}], "
                f"got [{only_resolutions}]."
            )

        return True

    return assertion
