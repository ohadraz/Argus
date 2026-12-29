"""Reading what PagerDuty tells Argus about an incident, and refusing what it
did not sign.

Two jobs, both of them the adapter's alone. The first is trust: a delivery is
read only once its signature says PagerDuty sent it, because what it can say -
"a person resolved this" - ends an incident. The second is translation into
Argus's words, and the rule this suite exists for: only a person's resolution
counts, and a merge is not one, though PagerDuty credits it to whoever merged.
And what PagerDuty signed in none of its shapes is unreadable: the sender's
input, said as such, rather than a fault in whoever read it.

The payloads are PagerDuty's V3 shape as a real account sent them (the spike of
2026-10-09), trimmed to the fields read.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    on_a_small_stack,
    the_error_left_out,
    the_error_mentioned,
)
from oncall_source.pagerduty_webhooks import (
    AGENT,
    DATA,
    EVENT,
    EVENT_TYPE,
    ID,
    INCIDENT,
    MERGE_RESOLVE_REASON,
    REOPENED_EVENT,
    RESOLVE_REASON,
    RESOLVED_EVENT,
    SIGNATURE_HEADER,
    SUMMARY,
    TYPE,
    USER_AGENT,
    parse_delivery,
)
from oncall_source.port import (
    Delivery,
    Irrelevant,
    Merged,
    OnCallDeliveryUnreadable,
    OnCallDeliveryUnverified,
    Reopened,
    ResolvedByAPerson,
    ResolvedWithoutAPerson,
)

from oncall_source_test.framework.pagerduty_deliveries import (
    AN_INTEGRATION_AGENT,
    ANNOTATED_EVENT,
    PING,
    PING_EVENT,
    a_delivery,
    a_person,
    a_signature,
    pagerduty_signed,
)

SOME_SECRET = "some-signing-secret"
SOME_INCIDENT = "Q2FJZEW25HFSAW"


@pytest.mark.unit
def test_a_delivery_signed_with_the_secret_is_read() -> None:
    some_delivery = _a_resolution(agent=a_person("some person"))

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)) \
        .then(_it_reads_as(ResolvedByAPerson(platform_incident=SOME_INCIDENT,
                                             by="some person")))


@pytest.mark.unit
def test_a_delivery_signed_with_another_secret_is_refused() -> None:
    # What a forged "a person resolved this" looks like. Read, it would end an
    # incident nobody ended.
    some_delivery = _a_resolution(agent=a_person("some person"))

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(
            some_delivery, _signed(some_delivery, secret="some-other-secret"), SOME_SECRET
        ))) \
        .then(an_error_was_raised(OnCallDeliveryUnverified))


@pytest.mark.unit
def test_a_signature_that_is_not_ascii_is_refused() -> None:
    # Whoever found the address chooses what is in this header, so whatever it
    # holds is a refusal and never an error of Argus's.
    some_delivery = _a_resolution(agent=a_person("some person"))

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(
            some_delivery, {SIGNATURE_HEADER: "v1=d\xe9j\xe0-vu"}, SOME_SECRET
        ))) \
        .then(an_error_was_raised(OnCallDeliveryUnverified))


@pytest.mark.unit
def test_a_delivery_with_no_signature_is_refused() -> None:
    some_delivery = _a_resolution(agent=a_person("some person"))

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(some_delivery, {}, SOME_SECRET))) \
        .then(an_error_was_raised(OnCallDeliveryUnverified))


@pytest.mark.unit
def test_with_no_secret_configured_every_delivery_is_refused() -> None:
    # An empty secret is a deployment that never set one, not a key anybody
    # holds - and anybody can compute a signature under it.
    no_secret = ""
    some_delivery = _a_resolution(agent=a_person("some person"))

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(
            some_delivery, _signed(some_delivery, secret=no_secret), no_secret
        ))) \
        .then(an_error_was_raised(OnCallDeliveryUnverified))


@pytest.mark.unit
def test_a_delivery_signed_during_a_secret_rotation_is_read() -> None:
    # While a secret is being rotated PagerDuty signs with both, comma-separated,
    # and either one being Argus's is enough.
    some_delivery = _a_resolution(agent=a_person("some person"))
    signed_with_both = {SIGNATURE_HEADER: ",".join([
        a_signature(some_delivery, "the-retiring-secret"),
        a_signature(some_delivery, SOME_SECRET)
    ])}

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, signed_with_both, SOME_SECRET)) \
        .then(_it_reads_as(ResolvedByAPerson(platform_incident=SOME_INCIDENT,
                                             by="some person")))


@pytest.mark.unit
def test_a_resolution_by_the_monitors_integration_is_not_a_persons() -> None:
    # The monitor cleared its alert, which is a metrics signal - and Argus reads
    # recovery from the metrics itself. Nobody decided the incident was over.
    some_integration = "Events API V2"
    some_delivery = _a_resolution(agent={TYPE: AN_INTEGRATION_AGENT,
                                         SUMMARY: some_integration})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)) \
        .then(_it_reads_as(ResolvedWithoutAPerson(platform_incident=SOME_INCIDENT,
                                                  resolved_by=some_integration)))


@pytest.mark.unit
def test_a_resolution_naming_nobody_is_not_a_persons() -> None:
    # PagerDuty's own reading of a missing agent: automation, or a timeout.
    # Either way, nobody decided anything.
    some_delivery = _a_resolution(agent=None)

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)) \
        .then(_it_reads_as(ResolvedWithoutAPerson(platform_incident=SOME_INCIDENT,
                                                  resolved_by=None)))


@pytest.mark.unit
def test_a_merge_is_not_a_resolution_though_a_person_made_it() -> None:
    # The trap the merge spike found. PagerDuty resolves the merged incident and
    # credits the person who merged it - so read as a resolution, a merge would
    # end an incident that only moved. Its alerts went with it to the target.
    some_target = "Q0N5RRK7RT1Q46"
    some_delivery = _a_resolution(
        agent=a_person("some person"),
        resolve_reason={TYPE: MERGE_RESOLVE_REASON, INCIDENT: {ID: some_target}}
    )

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)) \
        .then(_it_reads_as(Merged(platform_incident=SOME_INCIDENT, into=some_target)))


@pytest.mark.unit
def test_a_reopened_incident_is_read_as_reopened() -> None:
    some_delivery = a_delivery(REOPENED_EVENT, incident=SOME_INCIDENT,
                               agent=a_person("some person"))

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)) \
        .then(_it_reads_as(Reopened(platform_incident=SOME_INCIDENT)))


@pytest.mark.unit
def test_any_other_event_is_irrelevant() -> None:
    # A note added mid-incident among them: answering those would be the
    # two-way conversation Argus does not hold.
    some_delivery = a_delivery(ANNOTATED_EVENT, incident=SOME_INCIDENT,
                               agent=a_person("some person"))

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)) \
        .then(_it_reads_as(Irrelevant(event=ANNOTATED_EVENT)))


@pytest.mark.unit
def test_the_subscriptions_test_ping_is_irrelevant() -> None:
    # About no incident, so its data names none - and still sent intact, so
    # answered as received rather than refused. Every event not read is read
    # no further than its type.
    some_delivery = json.dumps(PING).encode()

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)) \
        .then(_it_reads_as(Irrelevant(event=PING_EVENT)))


@pytest.mark.unit
def test_a_signature_under_a_header_cased_otherwise_is_read() -> None:
    # Header names are case-insensitive, and a web framework may hand them
    # over lower-cased.
    some_delivery = _a_resolution(agent=a_person("some person"))
    lower_cased = {SIGNATURE_HEADER.lower(): signature
                   for signature in _signed(some_delivery).values()}

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, lower_cased, SOME_SECRET)) \
        .then(_it_reads_as(ResolvedByAPerson(platform_incident=SOME_INCIDENT,
                                             by="some person")))


def _an_envelope_of(event: Any) -> bytes:
    """An envelope holding `event` as it is, whatever it is. Above the case it
    builds rows for, because that case's rows are written as the module loads."""
    return json.dumps({EVENT: event}).encode()


@pytest.mark.unit
@pytest.mark.parametrize("some_delivery", [
    pytest.param(b"\xc3\x28", id="not-text"),
    pytest.param(b"not json", id="not-json"),
    pytest.param(b'["some", "list"]', id="a-list"),
    pytest.param(json.dumps({"some-field": "some value"}).encode(), id="an-envelope-with-no-event"),
    pytest.param(_an_envelope_of("some event"), id="an-event-that-is-no-object"),
    pytest.param(_an_envelope_of({DATA: {ID: SOME_INCIDENT}}), id="an-event-of-no-type"),
    # The rest are events the adapter reads, so their data is read too.
    pytest.param(_an_envelope_of({EVENT_TYPE: RESOLVED_EVENT}), id="an-event-with-no-data"),
    pytest.param(_an_envelope_of({EVENT_TYPE: RESOLVED_EVENT, DATA: "some data"}),
                 id="data-that-is-no-object"),
    pytest.param(_an_envelope_of({EVENT_TYPE: RESOLVED_EVENT, DATA: {}}),
                 id="data-naming-no-incident"),
    pytest.param(_an_envelope_of({EVENT_TYPE: RESOLVED_EVENT, AGENT: a_person("some person"),
                                  DATA: {ID: SOME_INCIDENT,
                                         RESOLVE_REASON: {TYPE: MERGE_RESOLVE_REASON,
                                                          INCIDENT: {}}}}),
                 id="a-merge-naming-no-target"),
    pytest.param(b"[" * 100_000, id="nested-deeper-than-python-reads")
])
def test_a_delivery_pagerduty_signed_in_none_of_its_shapes_is_unreadable(
    some_delivery: bytes
) -> None:
    # Signed, so PagerDuty's own input and not a forgery; answered as
    # unreadable rather than failing whoever read it.
    Scenario() \
        .when(attempting(on_a_small_stack(
            lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)
        ))) \
        .then(an_error_was_raised(OnCallDeliveryUnreadable))


@pytest.mark.unit
def test_a_delivery_pagerduty_signed_that_is_not_utf_8_is_unreadable_without_what_it_held() -> None:
    # The refusal is logged and answered with. By its `repr`, a failed decoding
    # holds every byte it was given.
    some_held_words = "kuki-secret"
    some_delivery = f'{{"title": "{some_held_words}'.encode() + b'\xff"}'

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(some_delivery, _signed(some_delivery),
                                                SOME_SECRET))) \
        .then(all_of(
            an_error_was_raised(OnCallDeliveryUnreadable),
            the_error_mentioned("UnicodeDecodeError:"),
            the_error_left_out(some_held_words)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("held", [None, ["some-held-value"]], ids=["null", "a-list"])
@pytest.mark.parametrize(("field", "an_event_of"), [
    pytest.param(EVENT_TYPE, lambda held: {EVENT_TYPE: held, DATA: {ID: SOME_INCIDENT}},
                 id="the-event-type"),
    pytest.param(ID, lambda held: {EVENT_TYPE: RESOLVED_EVENT, DATA: {ID: held}},
                 id="the-incident"),
    pytest.param(ID, lambda held: {EVENT_TYPE: RESOLVED_EVENT, DATA: {
        ID: SOME_INCIDENT, RESOLVE_REASON: {TYPE: MERGE_RESOLVE_REASON, INCIDENT: {ID: held}}}},
                 id="the-merge-target")
])
def test_a_field_pagerduty_always_fills_and_did_not_is_unreadable_by_its_name_alone(
        field: str, an_event_of: Callable[[object], dict[str, Any]], held: object) -> None:
    # Each says which incident, or what became of it. Turned into text, a null is
    # an incident called `None`, or an event that is nothing to act on - a
    # person's resolution lost in silence.
    some_delivery = _an_envelope_of(an_event_of(held))

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(some_delivery, _signed(some_delivery),
                                                SOME_SECRET))) \
        .then(all_of(
            an_error_was_raised(OnCallDeliveryUnreadable),
            the_error_mentioned(f"[{field}] is {type(held).__name__}, not text"),
            the_error_left_out("some-held-value")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("called", [{SUMMARY: None}, {}, {SUMMARY: ""}],
                         ids=["null", "missing", "empty"])
def test_a_person_pagerduty_gives_no_name_is_credited_by_their_id(called: dict[str, Any]) -> None:
    # PagerDuty documents a summary as one that may be null. The resolution is
    # still a person's, and refusing it would leave the incident open over what
    # they are called.
    some_persons_id = "PXPGF42"
    some_delivery = _a_resolution(agent={TYPE: USER_AGENT, ID: some_persons_id, **called})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET)) \
        .then(_it_reads_as(ResolvedByAPerson(platform_incident=SOME_INCIDENT,
                                             by=some_persons_id)))


def _a_resolution(agent: dict[str, Any] | None,
                  resolve_reason: dict[str, Any] | None = None) -> bytes:
    return a_delivery(RESOLVED_EVENT, incident=SOME_INCIDENT, agent=agent,
                      resolve_reason=resolve_reason)


def _signed(body: bytes, secret: str = SOME_SECRET) -> dict[str, str]:
    return pagerduty_signed(body, secret=secret)


def _it_reads_as(expected: Delivery) -> Assertion[Delivery]:
    def assertion(read: Delivery) -> bool:
        if read != expected:
            raise AssertionError(f"Expected the delivery to read as {expected!r}, got {read!r}.")

        return True

    return assertion
