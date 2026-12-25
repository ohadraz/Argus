"""Grafana's webhook payload, read as the one alert Argus works from.

The outermost edge of the system: a vendor's shape arrives here and nothing
downstream is allowed to know it. So both questions are about the boundary
rather than about the parsing - that the fields Argus needs were found where
Grafana puts them, and that Grafana's own nesting stopped here.

The second is the one with teeth. An `Alert` that carried `labels` through
would let every later reader reach for `alert.labels["service"]` instead of
`alert.service`, and the vendor's shape would be load-bearing everywhere by
the time anybody noticed.
"""

from __future__ import annotations

import json
import logging
import traceback

import pytest
from alert_source import AlertUnreadable, OnlyResolved
from alert_source.grafana import (
    ALERTS,
    ANNOTATIONS,
    GENERATOR_URL,
    GRAFANA_SOURCE,
    LABELS,
    RESOLVED,
    STALE_ENTRIES_FOUND_ANNOTATION,
    STATUS,
    GrafanaAlerts,
    parse_grafana_alert,
    reports_only_resolutions,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    one_record_was_logged,
    the_answer_was,
)
from core import to_iso
from core.models import ALERT_FIRING, NOTIFICATION_KEY, AlarmClaim, Alert, Reference

from alert_source_test.framework.builders import FIRING, a_grafana_payload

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
        .then(the_answer_was(parse_grafana_alert(some_payload)))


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
    json.dumps({ALERTS: [FIRING]}).encode()
], ids=["not-json", "not-an-object", "an-alert-naming-no-service", "alerts-that-are-a-string",
        "alerts-that-are-not-objects"])
def test_a_delivery_not_in_grafana_s_shape_is_unreadable(body: bytes) -> None:
    # The sender's input rather than a fault here: refused, and said why.
    Scenario() \
        .when(attempting(lambda: GrafanaAlerts().parse_delivery(body, DONT_CARE_HEADERS))) \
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
            _the_logged_chain_left_out(held)
        ))


@pytest.mark.unit
def test_an_alert_refused_as_a_whole_says_the_rule_it_broke_and_nothing_it_held() -> None:
    held = "kuki-secret"
    a_payload = a_grafana_payload(service=held, stale_entry_keys=("some:key",))
    a_payload[ALERTS][0][ANNOTATIONS][STALE_ENTRIES_FOUND_ANNOTATION] = "2"

    Scenario() \
        .when(attempting(lambda: GrafanaAlerts().parse_delivery(json.dumps(a_payload).encode(),
                                                                DONT_CARE_HEADERS))) \
        .then(all_of(
            an_error_was_raised(AlertUnreadable),
            _it_mentions("carries 1 stale entry keys and reports 2"),
            _the_logged_chain_left_out(held)
        ))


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
            _the_logged_chain_left_out("kuki-secret")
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
    # comes out shorter. Either way the alert refuses itself, which is the only
    # place either mistake is visible.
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
def test_a_claim_it_does_not_recognise_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Read conservatively rather than refused - and said, because a rule that
    # meant something by it is being read as meaning something else, and only
    # whoever wrote the rule can say which.
    some_unrecognised_claim = "whatever-some-other-tool-writes"

    Scenario() \
        .given(
            payload := a_grafana_payload(claim=some_unrecognised_claim)
        ) \
        .when(
            lambda: parse_grafana_alert(payload)
        ) \
        .then(
            one_record_was_logged(caplog, "alert_source.grafana", logging.WARNING,
                                  "unknown claim annotation",
                                  values={"claim": some_unrecognised_claim})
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


def _the_logged_chain_left_out(held: str) -> Assertion[Exception | None]:
    """Asserts that the refusal, logged with everything that caused it, says
    nothing of `held`."""
    def assertion(error: Exception | None) -> bool:
        logged = "".join(traceback.format_exception(error)) if error is not None else ""

        if held in logged:
            raise AssertionError(f"Expected the logged refusal to leave out [{held}], got {logged}")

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
