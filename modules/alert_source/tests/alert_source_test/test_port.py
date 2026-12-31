"""The alert source's port, as every sender of alerts answers it.

What the port promises, asked of each adapter over one thing sent, which each
is delivered written and signed as its own sender does it: the Grafana adapter over
Grafana's webhook (`framework.grafana_world`), and the double over Argus's own
alert (`alert_source_double`). A promise one keeps and the other does not fails
here, so the double cannot drift from the port, and the port names nothing only
Grafana's wire could answer.

The promises and nothing beyond them. Which alert of a group is read, a
resolved one beside a firing, a claim spelled as no member is, keys split on a
comma, a count that disagrees with its keys, the names Grafana pages with, a
rule's link in either release's shape, a header name cased otherwise, and the
timestamp Grafana can sign beside the body are the wire suite's
(`test_grafana.py`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from alert_source import AlertSource, AlertUnreadable, AlertUnverified, OnlyResolved
from alert_source.grafana import GrafanaAlerts, SignedGrafanaAlerts
from alert_source_double import (
    AlertsAsArgusWrites,
    AlertsSignedAsArgusWrites,
    As,
    Sent,
    a_delivery_of,
    headers_signing,
)
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from core.models import ALERT_FIRING, NOTIFICATION_KEY, AlarmClaim, Alert, Reference

from alert_source_test.framework.grafana_world import as_grafana_sends, as_grafana_signs

THE_SECRET = "the-secret"
SOME_OTHER_SECRET = "some-other-secret"
NO_SECRET = ""

DONT_CARE_HEADERS: dict[str, str] = {}

AN_ALERT_SAYING_EVERYTHING = Alert(
    service="some-service",
    alert_name="SomeTotalsDisagree",
    severity="some-severity",
    summary="Some summary of what was found",
    started_at=datetime(2026, 11, 28, 9, 45, tzinfo=UTC),
    stated_onset=datetime(2026, 11, 21, 14, 10, tzinfo=UTC),
    claim=AlarmClaim.ITS_OWN_FINDING,
    stale_entry_keys=("some:key:1", "some:key:2"),
    stale_entries_found=2,
    rule="some-rule"
)

AN_ALERT_SAYING_LITTLE = Alert(service="some-service", alert_name="SomeAlert")

# For the service of the one saying everything, by a rule that is not its own.
AN_ALERT_OF_ANOTHER_RULE = AN_ALERT_SAYING_LITTLE.model_copy(update={"rule": "another-rule"})

AN_ALERT_OF_ANOTHER_SERVICE = Alert(service="another-service", alert_name="SomeAlert")

AN_ALERT_NAMING_A_REFERENCE = AN_ALERT_SAYING_LITTLE.model_copy(update={"references": (
    Reference(source="some-sender", kind=NOTIFICATION_KEY, value="some-key"),
)})


# A firing of its rule, as whoever sent it names it, and the key its page carries.
SOME_FIRING = "some-firing"
SOME_LATER_FIRING = "some-later-firing"
SOME_PAGE = "some-page"

AN_ALERT_OF_ONE_FIRING = As(AN_ALERT_SAYING_LITTLE, firing=SOME_FIRING, paged_as=SOME_PAGE)
# The same firing an hour on: still that one, whatever the alert says of it by now.
ITS_REMINDER = As(AN_ALERT_SAYING_LITTLE.model_copy(update={"summary": "Still going on"}),
                  firing=SOME_FIRING, paged_as=SOME_PAGE)
A_LATER_FIRING_OF_ITS_RULE = As(AN_ALERT_SAYING_LITTLE, firing=SOME_LATER_FIRING,
                                paged_as=SOME_PAGE)


@dataclass(frozen=True)
class _Sender:
    """One row: a sender, and how what it is sent is written as it sends it."""

    source: AlertSource
    writes: Callable[[Sent], bytes]


@dataclass(frozen=True)
class _SigningSender:
    """One row: a sender verifying under the secret it is built with, how what
    it is sent is written as it sends it, and how it signs any bytes at all."""

    built: Callable[[str], AlertSource]
    writes: Callable[[Sent], bytes]
    signs: Callable[[bytes, str], dict[str, str]]


EVERY_SENDER = pytest.mark.parametrize("sender", [
    pytest.param(_Sender(AlertsAsArgusWrites(), a_delivery_of), id="in-memory"),
    pytest.param(_Sender(GrafanaAlerts(), as_grafana_sends), id="grafana")
])

EVERY_SIGNING_SENDER = pytest.mark.parametrize("sender", [
    pytest.param(_SigningSender(AlertsSignedAsArgusWrites, a_delivery_of, headers_signing),
                 id="in-memory"),
    pytest.param(_SigningSender(SignedGrafanaAlerts, as_grafana_sends, as_grafana_signs),
                 id="grafana")
])

# Every sender there is, believing and signing alike.
EVERY_ONE_OF_THEM = pytest.mark.parametrize("sender", [
    pytest.param(_Sender(AlertsAsArgusWrites(), a_delivery_of), id="in-memory-believing"),
    pytest.param(_Sender(GrafanaAlerts(), as_grafana_sends), id="grafana-believing"),
    pytest.param(_Sender(AlertsSignedAsArgusWrites(THE_SECRET), a_delivery_of),
                 id="in-memory-signed"),
    pytest.param(_Sender(SignedGrafanaAlerts(THE_SECRET), as_grafana_sends), id="grafana-signed")
])

NO_ALERT_AT_ALL = pytest.mark.parametrize("delivery", [
    pytest.param(b"\xff", id="not-text"),
    pytest.param(b"not json at all", id="not-json"),
    pytest.param(b"[]", id="a-list"),
    pytest.param(b'"some string"', id="a-string")
])


@pytest.mark.unit
@EVERY_SENDER
@pytest.mark.parametrize("sent", [
    pytest.param(AN_ALERT_SAYING_EVERYTHING, id="saying-everything"),
    pytest.param(AN_ALERT_SAYING_LITTLE, id="saying-little")
])
def test_an_alert_sent_is_the_alert_read(sender: _Sender, sent: Alert) -> None:
    # Saying little, what it leaves unsaid is read unsaid: absent where absent
    # means nothing, and the claim a silence means.
    Scenario() \
        .given(delivery := sender.writes(sent)) \
        .when(lambda: sender.source.parse_delivery(delivery, DONT_CARE_HEADERS)) \
        .then(the_answer_was((sent,)))


@pytest.mark.unit
@EVERY_SENDER
def test_a_delivery_about_several_services_is_an_alert_for_each_in_the_order_sent(
    sender: _Sender
) -> None:
    several = (AN_ALERT_OF_ANOTHER_SERVICE, AN_ALERT_SAYING_EVERYTHING)

    Scenario() \
        .given(delivery := sender.writes(several)) \
        .when(lambda: sender.source.parse_delivery(delivery, DONT_CARE_HEADERS)) \
        .then(the_answer_was(several))


@pytest.mark.unit
@EVERY_SENDER
def test_a_delivery_about_several_rules_of_one_service_is_an_alert_for_each(
    sender: _Sender
) -> None:
    several = (AN_ALERT_SAYING_EVERYTHING, AN_ALERT_OF_ANOTHER_RULE)

    Scenario() \
        .given(delivery := sender.writes(several)) \
        .when(lambda: sender.source.parse_delivery(delivery, DONT_CARE_HEADERS)) \
        .then(the_answer_was(several))


@pytest.mark.unit
@EVERY_SENDER
@pytest.mark.parametrize("kind", [
    pytest.param(ALERT_FIRING, id="the-firing"),
    pytest.param(NOTIFICATION_KEY, id="the-page-s-key")
])
def test_an_alert_is_named_and_its_reminder_named_the_same(sender: _Sender, kind: str) -> None:
    # Without the firing, a reminder of an incident Argus has ended opens another, to
    # be investigated and acted on again. Without the page's key, a person who resolves
    # the page ends no incident here.
    Scenario() \
        .given(
            told := sender.source.parse_delivery(sender.writes(AN_ALERT_OF_ONE_FIRING),
                                                 DONT_CARE_HEADERS),
            a_reminder := sender.writes(ITS_REMINDER)
        ) \
        .when(lambda: sender.source.parse_delivery(a_reminder, DONT_CARE_HEADERS)) \
        .then(_it_is_named_as_it_was_in(told, kind=kind))


@pytest.mark.unit
@EVERY_SENDER
def test_a_later_firing_is_named_as_no_earlier_one_was(sender: _Sender) -> None:
    # Named alike, a rule that fired again a week on would be taken for a reminder of
    # the incident that ended, and nobody would look.
    Scenario() \
        .given(
            told := sender.source.parse_delivery(sender.writes(AN_ALERT_OF_ONE_FIRING),
                                                 DONT_CARE_HEADERS),
            a_later_firing := sender.writes(A_LATER_FIRING_OF_ITS_RULE)
        ) \
        .when(lambda: sender.source.parse_delivery(a_later_firing, DONT_CARE_HEADERS)) \
        .then(_it_names_a_firing_that_is_none_of(told))


@pytest.mark.unit
@EVERY_SENDER
def test_a_delivery_of_resolutions_alone_is_only_resolved(sender: _Sender) -> None:
    Scenario() \
        .given(delivery := sender.writes(OnlyResolved())) \
        .when(lambda: sender.source.parse_delivery(delivery, DONT_CARE_HEADERS)) \
        .then(the_answer_was(OnlyResolved()))


@pytest.mark.unit
@EVERY_SENDER
@NO_ALERT_AT_ALL
def test_a_delivery_not_in_the_sender_s_shape_is_unreadable(sender: _Sender,
                                                            delivery: bytes) -> None:
    # Unreadable, and never another error: the route that receives it refuses
    # the sender's input on this one failure alone.
    Scenario() \
        .when(attempting(lambda: sender.source.parse_delivery(delivery, DONT_CARE_HEADERS))) \
        .then(an_error_was_raised(AlertUnreadable))


@pytest.mark.unit
@EVERY_SIGNING_SENDER
def test_an_alert_sent_and_signed_is_the_alert_read(sender: _SigningSender) -> None:
    Scenario() \
        .given(
            delivery := sender.writes(AN_ALERT_SAYING_EVERYTHING),
            headers := sender.signs(delivery, THE_SECRET)
        ) \
        .when(lambda: sender.built(THE_SECRET).parse_delivery(delivery, headers)) \
        .then(the_answer_was((AN_ALERT_SAYING_EVERYTHING,)))


@pytest.mark.unit
@EVERY_SIGNING_SENDER
def test_a_delivery_carrying_no_signature_is_unverified(sender: _SigningSender) -> None:
    Scenario() \
        .given(delivery := sender.writes(AN_ALERT_SAYING_LITTLE)) \
        .when(attempting(lambda: sender.built(THE_SECRET).parse_delivery(delivery, {}))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
@EVERY_SIGNING_SENDER
def test_a_delivery_signed_with_another_secret_is_unverified(sender: _SigningSender) -> None:
    Scenario() \
        .given(
            delivery := sender.writes(AN_ALERT_SAYING_LITTLE),
            headers := sender.signs(delivery, SOME_OTHER_SECRET)
        ) \
        .when(attempting(lambda: sender.built(THE_SECRET).parse_delivery(delivery, headers))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
@EVERY_SIGNING_SENDER
def test_a_delivery_altered_after_it_was_signed_is_unverified(sender: _SigningSender) -> None:
    # The signature is over the bytes that were sent, and a space is a
    # different document.
    Scenario() \
        .given(
            delivery := sender.writes(AN_ALERT_SAYING_LITTLE),
            headers := sender.signs(delivery, THE_SECRET)
        ) \
        .when(attempting(lambda: sender.built(THE_SECRET).parse_delivery(
            delivery + b" ", headers
        ))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
@EVERY_SIGNING_SENDER
def test_a_sender_told_to_verify_under_no_secret_is_not_built(sender: _SigningSender) -> None:
    # A signature under an empty key is one anybody can make, so a sender
    # verifying under one would believe everybody while looking as if it did not.
    Scenario() \
        .when(attempting(lambda: sender.built(NO_SECRET))) \
        .then(an_error_was_raised(ValueError))


@pytest.mark.unit
@EVERY_SIGNING_SENDER
@NO_ALERT_AT_ALL
def test_a_signed_delivery_that_is_no_alert_is_unreadable(sender: _SigningSender,
                                                          delivery: bytes) -> None:
    Scenario() \
        .given(headers := sender.signs(delivery, THE_SECRET)) \
        .when(attempting(lambda: sender.built(THE_SECRET).parse_delivery(delivery, headers))) \
        .then(an_error_was_raised(AlertUnreadable))


@pytest.mark.unit
@EVERY_SIGNING_SENDER
@NO_ALERT_AT_ALL
def test_an_unsigned_delivery_is_unverified_before_it_is_read(sender: _SigningSender,
                                                              delivery: bytes) -> None:
    # A body nobody signed is refused for that, whatever it holds.
    Scenario() \
        .when(attempting(lambda: sender.built(THE_SECRET).parse_delivery(delivery, {}))) \
        .then(an_error_was_raised(AlertUnverified))


@pytest.mark.unit
@EVERY_ONE_OF_THEM
def test_a_sender_says_it_verifies_exactly_where_it_refuses_an_unsigned_delivery(
    sender: _Sender
) -> None:
    # The webhook application takes a sender's word for this as it starts,
    # and hears none that answers no. A sender that said yes and believed everybody
    # would have it open an incident for whoever found the address.
    Scenario() \
        .given(an_unsigned_delivery := sender.writes(AN_ALERT_SAYING_LITTLE)) \
        .when(attempting(lambda: sender.source.parse_delivery(an_unsigned_delivery, {}))) \
        .then(_it_was_refused_exactly_where(verified=sender.source.verifies))


@pytest.mark.unit
@pytest.mark.parametrize("asked", [
    pytest.param(lambda: a_delivery_of(AN_ALERT_NAMING_A_REFERENCE),
                 id="the-double-writing-references"),
    pytest.param(lambda: AlertsAsArgusWrites().parse_delivery(
                     AN_ALERT_NAMING_A_REFERENCE.model_dump_json().encode(), DONT_CARE_HEADERS
                 ),
                 id="the-double-reading-references"),
    pytest.param(lambda: as_grafana_sends(AN_ALERT_NAMING_A_REFERENCE),
                 id="grafana-writing-references"),
    pytest.param(lambda: as_grafana_sends(AN_ALERT_SAYING_LITTLE.model_copy(
                     update={"stale_entry_keys": ("some:key",)}
                 )),
                 id="grafana-writing-keys-without-their-count"),
    pytest.param(lambda: as_grafana_sends(AN_ALERT_SAYING_LITTLE.model_copy(
                     update={"stale_entries_found": 1}
                 )),
                 id="grafana-writing-a-count-without-its-keys")
])
def test_what_a_row_cannot_say_is_refused_as_the_suite_s_mistake(
    asked: Callable[[], object]
) -> None:
    # A `ValueError`, never an answer and never `AlertUnreadable`: a row that
    # wrote or read it would hold the port to something one sender cannot say.
    Scenario() \
        .when(attempting(asked)) \
        .then(an_error_was_raised(ValueError))


def _the_names_in(delivery: tuple[Alert, ...] | OnlyResolved, kind: str) -> set[str]:
    """What the alerts of one delivery are named, by one kind of name."""
    if isinstance(delivery, OnlyResolved):
        return set()

    return {reference.value for alert in delivery for reference in alert.references
            if reference.kind == kind}


def _it_is_named_as_it_was_in(
    told: tuple[Alert, ...] | OnlyResolved, *, kind: str
) -> Assertion[tuple[Alert, ...] | OnlyResolved]:
    def assertion(reminder: tuple[Alert, ...] | OnlyResolved) -> bool:
        first, again = _the_names_in(told, kind), _the_names_in(reminder, kind)

        if not first or again != first:
            raise AssertionError(
                f"Expected an alert to carry a [{kind}] and its reminder the same, got "
                f"{sorted(first)} and then {sorted(again)}."
            )

        return True

    return assertion


def _it_names_a_firing_that_is_none_of(
    told: tuple[Alert, ...] | OnlyResolved
) -> Assertion[tuple[Alert, ...] | OnlyResolved]:
    def assertion(later: tuple[Alert, ...] | OnlyResolved) -> bool:
        first, second = _the_names_in(told, ALERT_FIRING), _the_names_in(later, ALERT_FIRING)

        if not second or second & first:
            raise AssertionError(
                f"Expected a later firing to be named, and as no earlier one was, got "
                f"{sorted(first)} and then {sorted(second)}."
            )

        return True

    return assertion


def _it_was_refused_exactly_where(*, verified: bool) -> Assertion[Exception | None]:
    def assertion(refusal: Exception | None) -> bool:
        refused = isinstance(refusal, AlertUnverified)

        if refused != verified:
            raise AssertionError(
                f"Expected a sender that says [{verified}] of verifying to refuse an "
                f"unsigned delivery exactly then, got [{refusal!r}]."
            )

        return True

    return assertion
