"""The on-call platform's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the PagerDuty
adapter against `pagerduty_double`, served on loopback over TLS for this suite
by the conftest and emptied after each case, and the in-memory double
(`oncall_source_double`). A promise one keeps and the other does not fails here,
so the double cannot drift from the port, and the port names nothing only
PagerDuty's wire could answer.

The promises and nothing beyond them. PagerDuty's envelopes and paging, the
SDK's authentication, how far back the incident list reaches, the prefix a
resolution note is filed under, `last_status_change_at`, a secret rotation's
several signatures, the order a merge and a person are told apart in, header
casing, the deployment holding no credential, and what is logged are the wire
suites' (`test_pagerduty_webhooks.py`, `test_pagerduty_adapter.py`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
)
from core.models import Lifespan
from oncall_source import Acknowledgement, OnCallPlatformUnavailable, ReportedIncident
from oncall_source.pagerduty_adapter import PagerDuty, PagerDutyDeliveries
from oncall_source.pagerduty_settings import PagerDutySettings
from oncall_source.port import (
    Delivery,
    Irrelevant,
    Merged,
    OnCallDeliveryUnreadable,
    OnCallDeliveryUnverified,
    OnCallPlatformDeliveries,
    OnCallPlatformReads,
    PagedIncident,
    Reopened,
    ResolvedByAPerson,
    ResolvedWithoutAPerson,
)
from oncall_source_double import (
    HeldAcknowledgement,
    HeldIncident,
    InMemoryOnCall,
    OnCallState,
    Responder,
    a_delivery_of,
    headers_signing,
)
from pagerduty import RestApiV2Client
from pagerduty_double import Acknowledged, Staged

from oncall_source_test.framework.pagerduty_deliveries import (
    as_pagerduty_sends,
    pagerduty_signed,
)

THE_SECRET = "the-webhook-secret"
SOME_OTHER_SECRET = "some-other-secret"
NO_SECRET = ""

# The seed's name, as each row's platform gives it: the double is told it, and
# PagerDuty is PagerDuty.
THE_NAME = "PagerDuty"

# Moments as PagerDuty writes them - UTC, to the second - so what one row
# answers is what the other does.
SOME_MOMENT = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)
A_MINUTE = timedelta(minutes=1)
# When an incident resolved, where a case resolves one: an hour on.
SOME_RESOLUTION = SOME_MOMENT + 60 * A_MINUTE

SOME_INCIDENT = "Q0SOMEINCIDENT"
SOME_OTHER_INCIDENT = "Q0SOMEOTHER"
AN_INCIDENT_NOT_HELD = "Q0NOTHELD"
SOME_KEY = "some-key"
SOME_OTHER_KEY = "some-other-key"
A_KEY_NONE_CARRIES = "a-key-none-carries"
SOME_RESPONDER = "P0SOMERESPONDER"
SOME_OTHER_RESPONDER = "P0SOMEOTHER"
SOME_TITLE = "Some Title"
SOME_NOTE = "some note"
# One more than the 25 a page of an incident's alerts holds when no size is
# asked for: PagerDuty's default `limit`, mirrored from its API reference, which
# the stand-in pages by.
MORE_THAN_A_PAGE_OF_ALERTS = 26

# Where nothing listens, by address rather than by name, for the platform
# nothing reaches - HTTPS, since the SDK will address nothing else.
A_PORT_NOTHING_LISTENS_ON = "https://127.0.0.1:9"


@dataclass(frozen=True)
class _Platform:
    """One row: what answers each of the two ports, how a delivery is written and
    signed as its platform sends it, and how any bytes are signed as it signs
    them."""

    hears: OnCallPlatformDeliveries
    answers: OnCallPlatformReads
    sends: Callable[..., tuple[bytes, dict[str, str]]]
    signs: Callable[[bytes, str], dict[str, str]]


class _StandsUp(Protocol):
    def __call__(self,
                 state: OnCallState,
                 pagerduty: str,
                 *,
                 secret: str = ...,
                 unreachable: bool = ...) -> _Platform:
        ...


def _in_memory(state: OnCallState,
               pagerduty: str,
               *,
               secret: str = THE_SECRET,
               unreachable: bool = False) -> _Platform:
    both = InMemoryOnCall(state, secret=secret, unreachable=unreachable)

    return _Platform(both,
                     both,
                     a_delivery_of,
                     headers_signing)


def _pagerduty(state: OnCallState,
               pagerduty: str,
               *,
               secret: str = THE_SECRET,
               unreachable: bool = False) -> _Platform:
    """PagerDuty over the double, with the seed's incidents staged on it
    through its control seam - and the seed's name being PagerDuty's own, which
    the adapter gives and nobody stages."""
    titles = {responder.id: responder.job_title for responder in state.responders}

    for incident in state.incidents:
        httpx2.post(f"{pagerduty}/double-control/incident", verify=False,
                    json=_staged(incident, titles).model_dump(mode="json")).raise_for_status()

    def a_client_that_gives_up_at_once(*given: Any, **named: Any) -> RestApiV2Client:
        # The SDK retries a network failure, sleeping between tries, and a
        # refused connect to loopback takes Windows two seconds to report; a
        # platform nothing reaches is said at once, so no case waits on it. The
        # refusal is the transport's, beneath the SDK, since the SDK sets every
        # request's timeout from a whole number of seconds. Only that
        # platform's: a client that reaches the stand-in keeps the SDK's own
        # patience, so a loaded machine is not a refusal.
        client = RestApiV2Client(*given, transport=httpx2.MockTransport(_refused), **named)
        client.max_network_attempts = 0
        client.sleep_timer = 0

        return client

    return _Platform(
        PagerDutyDeliveries(secret),
        PagerDuty(as_handed(PagerDutySettings)(
                      pagerduty_api_key="dont-care",
                      pagerduty_base_url=(A_PORT_NOTHING_LISTENS_ON if unreachable
                                          else pagerduty),
                      pagerduty_verify_tls=False
                  ),
                  client_of=a_client_that_gives_up_at_once if unreachable else RestApiV2Client),
        as_pagerduty_sends,
        lambda body, signed_with: pagerduty_signed(body, secret=signed_with)
    )


def _refused(request: httpx2.Request) -> httpx2.Response:
    """What a connect to a port nothing listens on comes to."""
    raise httpx2.ConnectError("connection refused", request=request)


def _staged(incident: HeldIncident, titles: Mapping[str, str | None]) -> Staged:
    """One incident as the stand-in stages it, each acknowledgement carrying
    its person's title - which is how the stand-in learns who holds what."""
    return Staged(id=incident.id,
                  created_at=incident.began_at,
                  resolved_at=incident.ended_at,
                  alert_keys=list(incident.keys),
                  acknowledgements=[Acknowledged(at=taken.at,
                                                 user_id=taken.responder_id,
                                                 job_title=titles.get(taken.responder_id))
                                    for taken in incident.acknowledgements],
                  resolution_note=incident.resolution_note)


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_pagerduty, id="pagerduty")
])


def _a_platform(*incidents: HeldIncident, responders: tuple[Responder, ...] = ()) -> OnCallState:
    return OnCallState(name=THE_NAME, incidents=incidents, responders=responders)


def _a_resolved_incident(incident_id: str = SOME_INCIDENT, **held: Any) -> HeldIncident:
    """An incident open from `SOME_MOMENT` and resolved at `SOME_RESOLUTION`."""
    return HeldIncident(**{"id": incident_id, "began_at": SOME_MOMENT,
                           "ended_at": SOME_RESOLUTION, **held})


def _what_each_delivery_says() -> list[Any]:
    """Every kind of delivery a platform reads, in Argus's own terms."""
    return [
        pytest.param(ResolvedByAPerson(platform_incident=SOME_INCIDENT, by="Some Person"),
                     id="a-person-resolving"),
        pytest.param(ResolvedWithoutAPerson(platform_incident=SOME_INCIDENT,
                                            resolved_by="Some Integration"),
                     id="something-named-resolving"),
        pytest.param(ResolvedWithoutAPerson(platform_incident=SOME_INCIDENT, resolved_by=None),
                     id="nothing-named-resolving"),
        pytest.param(Merged(platform_incident=SOME_INCIDENT, into=SOME_OTHER_INCIDENT),
                     id="a-merge"),
        pytest.param(Reopened(platform_incident=SOME_INCIDENT), id="a-reopening")
    ]


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_platform_is_named_as_its_incidents_are_filed(stand_up: _StandsUp,
                                                          pagerduty: str) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform(), pagerduty)) \
        .when(lambda: platform.answers.name) \
        .then(the_answer_was(THE_NAME))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("said", _what_each_delivery_says())
def test_a_delivery_signed_with_the_secret_is_what_it_says(stand_up: _StandsUp,
                                                           pagerduty: str,
                                                           said: Delivery) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform(), pagerduty),
               delivery := platform.sends(said, signed_with=THE_SECRET)) \
        .when(lambda: platform.hears.parse_delivery(*delivery)) \
        .then(the_answer_was(said))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_delivery_of_something_argus_does_not_act_on_is_irrelevant(stand_up: _StandsUp,
                                                                     pagerduty: str) -> None:
    # Which things those are, and what the platform calls them, is each
    # platform's own; that they are read as nothing to act on is the port's.
    Scenario() \
        .given(platform := stand_up(_a_platform(), pagerduty),
               delivery := platform.sends(Irrelevant(event="dont-care"),
                                          signed_with=THE_SECRET)) \
        .when(lambda: platform.hears.parse_delivery(*delivery)) \
        .then(_it_is_irrelevant())


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("signed_with", "altered"), [
    pytest.param(SOME_OTHER_SECRET, False, id="signed-with-another-secret"),
    pytest.param(THE_SECRET, True, id="altered-after-it-was-signed")
])
def test_a_delivery_the_platform_did_not_sign_as_it_arrived_is_unverified(
    stand_up: _StandsUp, pagerduty: str, signed_with: str, *, altered: bool
) -> None:
    # What a forged "a person resolved this" looks like. Believed, it would end
    # an incident nobody ended.
    Scenario() \
        .given(platform := stand_up(_a_platform(), pagerduty),
               delivery := platform.sends(Reopened(platform_incident=SOME_INCIDENT),
                                          signed_with=signed_with)) \
        .when(attempting(lambda: platform.hears.parse_delivery(
            delivery[0] + b" " if altered else delivery[0], delivery[1]
        ))) \
        .then(an_error_was_raised(OnCallDeliveryUnverified))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_delivery_carrying_no_signature_is_unverified(stand_up: _StandsUp,
                                                        pagerduty: str) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform(), pagerduty),
               delivery := platform.sends(Reopened(platform_incident=SOME_INCIDENT),
                                          signed_with=THE_SECRET)) \
        .when(attempting(lambda: platform.hears.parse_delivery(delivery[0], {}))) \
        .then(an_error_was_raised(OnCallDeliveryUnverified))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_platform_holding_no_secret_refuses_even_a_delivery_signed_with_none(
    stand_up: _StandsUp, pagerduty: str
) -> None:
    # A signature under an empty key is one anybody can make, so a deployment
    # that set no secret trusts nothing rather than everything.
    Scenario() \
        .given(platform := stand_up(_a_platform(), pagerduty, secret=NO_SECRET),
               delivery := platform.sends(Reopened(platform_incident=SOME_INCIDENT),
                                          signed_with=NO_SECRET)) \
        .when(attempting(lambda: platform.hears.parse_delivery(*delivery))) \
        .then(an_error_was_raised(OnCallDeliveryUnverified))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("body", [
    # A lead byte with no continuation: no UTF-8, and no byte-order mark that
    # would have it read as another encoding.
    pytest.param(b"\xc3\x28", id="not-text"),
    pytest.param(b"not json", id="not-json"),
    pytest.param(b'["some", "list"]', id="a-list"),
    pytest.param(b'"some string"', id="a-string")
])
def test_a_delivery_signed_in_none_of_the_platforms_shapes_is_unreadable(
    stand_up: _StandsUp, pagerduty: str, body: bytes
) -> None:
    # Apart from unverified: that one is about who sent it, this one about what
    # they sent - and a reader of it is told which, rather than failing.
    Scenario() \
        .given(platform := stand_up(_a_platform(), pagerduty),
               headers := platform.signs(body, THE_SECRET)) \
        .when(attempting(lambda: platform.hears.parse_delivery(body, headers))) \
        .then(an_error_was_raised(OnCallDeliveryUnreadable))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("keys", [
    pytest.param((SOME_KEY, SOME_OTHER_KEY), id="carrying-two"),
    pytest.param((), id="carrying-none")
])
def test_an_incidents_keys_are_the_ones_its_senders_stamped(stand_up: _StandsUp,
                                                            pagerduty: str,
                                                            keys: tuple[str, ...]) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform(_a_resolved_incident(keys=keys)), pagerduty)) \
        .when(lambda: platform.answers.keys_of(SOME_INCIDENT)) \
        .then(_the_keys_were(keys))


@pytest.mark.integration
@EVERY_ADAPTER
def test_every_incident_carrying_any_key_is_found_once_with_when_it_was_open(
    stand_up: _StandsUp, pagerduty: str
) -> None:
    # One resolved and carrying both keys, so found once though asked for
    # twice; one still open; and one carrying neither, which is not found.
    resolved = _a_resolved_incident(keys=(SOME_KEY, SOME_OTHER_KEY))
    still_open = HeldIncident(id=SOME_OTHER_INCIDENT, began_at=SOME_MOMENT + A_MINUTE,
                              keys=(SOME_OTHER_KEY,))
    unasked = HeldIncident(id=AN_INCIDENT_NOT_HELD, began_at=SOME_MOMENT,
                           keys=(A_KEY_NONE_CARRIES,))

    Scenario() \
        .given(platform := stand_up(_a_platform(resolved, still_open, unasked), pagerduty)) \
        .when(lambda: platform.answers.incidents_for([SOME_KEY, SOME_OTHER_KEY])) \
        .then(_they_were_found(
            PagedIncident(id=SOME_INCIDENT,
                          lifespan=Lifespan(began_at=resolved.began_at,
                                            ended_at=resolved.ended_at)),
            PagedIncident(id=SOME_OTHER_INCIDENT,
                          lifespan=Lifespan(began_at=still_open.began_at, ended_at=None))
        ))


@pytest.mark.integration
@EVERY_ADAPTER
def test_keys_no_incident_carries_find_none(stand_up: _StandsUp, pagerduty: str) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform(_a_resolved_incident(keys=(SOME_KEY,))),
                                    pagerduty)) \
        .when(lambda: platform.answers.incidents_for([A_KEY_NONE_CARRIES])) \
        .then(the_answer_was([]))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("note", [
    pytest.param(SOME_NOTE, id="written"),
    pytest.param(None, id="none-written")
])
def test_the_resolution_note_is_what_the_person_wrote_on_resolving(stand_up: _StandsUp,
                                                                   pagerduty: str,
                                                                   note: str | None) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform(_a_resolved_incident(resolution_note=note)),
                                    pagerduty)) \
        .when(lambda: platform.answers.resolution_note(SOME_INCIDENT)) \
        .then(the_answer_was(note))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_resolved_incident_is_reported_with_who_took_it_and_what_they_are_called(
    stand_up: _StandsUp, pagerduty: str
) -> None:
    taken = (HeldAcknowledgement(at=SOME_MOMENT + A_MINUTE, responder_id=SOME_RESPONDER),
             HeldAcknowledgement(at=SOME_MOMENT + 2 * A_MINUTE,
                                 responder_id=SOME_OTHER_RESPONDER))

    Scenario() \
        .given(platform := stand_up(
            _a_platform(_a_resolved_incident(acknowledgements=taken),
                        responders=(Responder(id=SOME_RESPONDER, job_title=SOME_TITLE),
                                    Responder(id=SOME_OTHER_RESPONDER, job_title=None))),
            pagerduty
        )) \
        .when(lambda: platform.answers.reported_incident(SOME_INCIDENT)) \
        .then(the_answer_was(ReportedIncident(
            began_at=SOME_MOMENT,
            ended_at=SOME_RESOLUTION,
            acknowledgements=[
                Acknowledgement(at=taken[0].at, responder_id=SOME_RESPONDER,
                                job_title=SOME_TITLE),
                Acknowledgement(at=taken[1].at, responder_id=SOME_OTHER_RESPONDER,
                                job_title=None)
            ]
        )))


@pytest.mark.integration
@EVERY_ADAPTER
def test_an_incident_not_yet_resolved_is_not_reported(stand_up: _StandsUp,
                                                      pagerduty: str) -> None:
    # A response is measured to the incident's end, and one still open has
    # none: "nobody could say" rather than an end that is only its last move.
    Scenario() \
        .given(platform := stand_up(_a_platform(HeldIncident(
            id=SOME_INCIDENT, began_at=SOME_MOMENT,
            acknowledgements=(HeldAcknowledgement(at=SOME_MOMENT + A_MINUTE,
                                                  responder_id=SOME_RESPONDER),)
        )), pagerduty)) \
        .when(attempting(lambda: platform.answers.reported_incident(SOME_INCIDENT))) \
        .then(an_error_was_raised(OnCallPlatformUnavailable))


@pytest.mark.integration
@EVERY_ADAPTER
def test_every_key_is_answered_however_many_alerts_carry_them(stand_up: _StandsUp,
                                                              pagerduty: str) -> None:
    # More than a page's worth: an incident others were merged into carries
    # every alert they did, and a key left off is an Argus incident a person's
    # resolution never reaches.
    keys = tuple(f"some-key-{number}" for number in range(MORE_THAN_A_PAGE_OF_ALERTS))

    Scenario() \
        .given(platform := stand_up(_a_platform(_a_resolved_incident(keys=keys)), pagerduty)) \
        .when(lambda: platform.answers.keys_of(SOME_INCIDENT)) \
        .then(_the_keys_were(keys))


# Each question of one incident, asked of a platform.
EVERY_QUESTION_OF_AN_INCIDENT = pytest.mark.parametrize("asked", [
    pytest.param(lambda answers: answers.keys_of(SOME_INCIDENT), id="its-keys"),
    pytest.param(lambda answers: answers.resolution_note(SOME_INCIDENT), id="its-note"),
    pytest.param(lambda answers: answers.reported_incident(SOME_INCIDENT), id="itself")
])


@pytest.mark.integration
@EVERY_ADAPTER
@EVERY_QUESTION_OF_AN_INCIDENT
def test_a_question_of_an_incident_the_platform_does_not_hold_is_unavailable(
    stand_up: _StandsUp, pagerduty: str, asked: Callable[[OnCallPlatformReads], object]
) -> None:
    # Not an empty answer: "it has no keys" and "nobody could say" are different
    # answers, and an incident the platform never held can say nothing.
    Scenario() \
        .given(platform := stand_up(
            _a_platform(_a_resolved_incident(incident_id=SOME_OTHER_INCIDENT)), pagerduty
        )) \
        .when(attempting(lambda: asked(platform.answers))) \
        .then(an_error_was_raised(OnCallPlatformUnavailable))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("asked", [
    pytest.param(lambda answers: answers.keys_of(SOME_INCIDENT), id="its-keys"),
    pytest.param(lambda answers: answers.incidents_for([SOME_KEY]), id="incidents-by-key"),
    pytest.param(lambda answers: answers.resolution_note(SOME_INCIDENT), id="its-note"),
    pytest.param(lambda answers: answers.reported_incident(SOME_INCIDENT), id="itself")
])
def test_every_question_of_a_platform_nothing_reaches_is_unavailable(
    stand_up: _StandsUp, pagerduty: str, asked: Callable[[OnCallPlatformReads], object]
) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform(_a_resolved_incident(keys=(SOME_KEY,))),
                                    pagerduty, unreachable=True)) \
        .when(attempting(lambda: asked(platform.answers))) \
        .then(an_error_was_raised(OnCallPlatformUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("seed", [
    pytest.param(_a_platform(_a_resolved_incident(), _a_resolved_incident()),
                 id="two-incidents-under-one-id"),
    pytest.param(_a_platform(responders=(Responder(id=SOME_RESPONDER, job_title=SOME_TITLE),
                                         Responder(id=SOME_RESPONDER, job_title=None))),
                 id="two-people-under-one-id"),
    pytest.param(_a_platform(HeldIncident(id=SOME_INCIDENT, began_at=SOME_MOMENT,
                                          ended_at=SOME_MOMENT - A_MINUTE)),
                 id="an-incident-ending-before-it-began"),
    pytest.param(_a_platform(_a_resolved_incident(acknowledgements=(
        HeldAcknowledgement(at=SOME_MOMENT - A_MINUTE, responder_id=SOME_RESPONDER),
    ))), id="an-acknowledgement-before-it-began"),
    pytest.param(_a_platform(_a_resolved_incident(acknowledgements=(
        HeldAcknowledgement(at=SOME_RESOLUTION + A_MINUTE, responder_id=SOME_RESPONDER),
    ))), id="an-acknowledgement-after-it-ended")
])
def test_the_double_refuses_a_seed_no_platform_could_hold(seed: OnCallState) -> None:
    # A platform holds one incident and one person under an id, and which of
    # two it held would be a guess; and no incident ends, or is taken, outside
    # the time it was open. The double's alone: PagerDuty's stand-in is staged
    # one incident at a time, as PagerDuty is told of them.
    Scenario() \
        .when(attempting(lambda: InMemoryOnCall(seed, secret=THE_SECRET))) \
        .then(an_error_was_raised(ValueError))


def _the_keys_were(expected: tuple[str, ...]) -> Assertion[list[str]]:
    """Exactly `expected`, each once, in whatever order the platform lists them:
    the port promises every key, and no order."""
    def assertion(keys: list[str]) -> bool:
        if sorted(keys) != sorted(expected):
            raise AssertionError(f"Expected exactly the keys {list(expected)}, got {keys}.")

        return True

    return assertion


def _they_were_found(*expected: PagedIncident) -> Assertion[list[PagedIncident]]:
    """Exactly `expected`, each once, in whatever order the platform lists them."""
    def assertion(found: list[PagedIncident]) -> bool:
        if sorted(found, key=lambda one: one.id) != sorted(expected, key=lambda one: one.id):
            raise AssertionError(
                f"Expected exactly {list(expected)} found, each once; got {found}."
            )

        return True

    return assertion


def _it_is_irrelevant() -> Assertion[Delivery]:
    def assertion(parsed: Delivery) -> bool:
        if not isinstance(parsed, Irrelevant):
            raise AssertionError(f"Expected the delivery to be irrelevant, got {parsed!r}.")

        return True

    return assertion
