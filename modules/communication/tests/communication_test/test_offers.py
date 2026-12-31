"""What an event does to the offers a chat thread holds: which one it posts,
and which buttons it takes away.

A fact about the thread rather than about the account. The dashboard, the
write-up and a model reading the story say a line the same way whether a chat
holds a button for it or not, so the narration says none of this - the relay
works it out from the event and hands it to the destination with the line.

Two kinds of offer, retired differently. An offer to resolve stands until the
incident can no longer be resolved, which `mitigated` does not decide: a person
who finishes the job resolves it from there. An offer to withdraw goes at every
ending, since there is nothing left to take over once Argus has stopped. And an
expiry takes both, because the walk carried on without an answer to either.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of
from communication.offers import OfferFacts, nothing_offered, the_offers_in
from conversation_contract import Meaning
from core import new_id
from core.models import CHAT_RESOLUTION_OFFER, CHAT_WITHDRAWAL_OFFER, IncidentStatus, Reference
from incident_events import (
    IncidentEvent,
    MessageUnderstood,
    OfferExpired,
    PersonWrote,
    ResolutionOffered,
    StatusChanged,
    WithdrawalOffered,
)

from communication_test.framework.builders import three_steps_of

# The message a person wrote that an offer asks them to confirm, as the chat
# platform named it.
SOME_MESSAGE = Reference(source="some-chat", kind="some-kind", value="some-message")

# Nothing these tests assert reads any of these.
DONT_CARE_PERSON_ID = "some-person-id"
DONT_CARE_PERSON_NAME = "some person"
DONT_CARE_SAID = "rolled the flag back by hand, we're fine"


@pytest.mark.unit
@pytest.mark.parametrize(("offered", "ending"), [
    (ResolutionOffered, IncidentStatus.RESOLVED),
    (WithdrawalOffered, IncidentStatus.WITHDRAWN)
], ids=["resolution", "withdrawal"])
def test_an_offer_asks_its_writer_to_confirm_the_ending_its_press_brings_about(
        offered: type[ResolutionOffered] | type[WithdrawalOffered],
        ending: IncidentStatus) -> None:
    # The button names the message it answers, because only the person who
    # wrote that message may press it and a press is matched to its offer by
    # it. And it says which ending, because the one button looks the same
    # whatever it confirms.
    some_offer = _an_offer(offered)

    Scenario() \
        .given(some_offer) \
        .when(lambda: the_offers_in(some_offer)) \
        .then(all_of(_it_asks_to_confirm(SOME_MESSAGE),
                     _it_offers_to_end_as(ending)))


@pytest.mark.unit
@pytest.mark.parametrize("offered", [ResolutionOffered, WithdrawalOffered],
                         ids=["resolution", "withdrawal"])
def test_an_offer_takes_no_button_away(
        offered: type[ResolutionOffered] | type[WithdrawalOffered]) -> None:
    # A second offer stands beside the first. Retiring buttons is what the
    # incident's endings and an expiry do, never another question.
    some_offer = _an_offer(offered)

    Scenario() \
        .given(some_offer) \
        .when(lambda: the_offers_in(some_offer)) \
        .then(_it_retires(frozenset()))


@pytest.mark.unit
@pytest.mark.parametrize("ending", [IncidentStatus.RESOLVED,
                                    IncidentStatus.WITHDRAWN,
                                    IncidentStatus.DISPROVEN])
def test_a_move_past_any_resolution_takes_the_offer_to_resolve_away(
        ending: IncidentStatus) -> None:
    # Resolved, withdrawn, or found to be no incident: whatever was still
    # asking whether it is resolved has its answer.
    an_incident_ending = StatusChanged(incident_id=new_id(), to_status=ending, reported=None)

    Scenario() \
        .given(an_incident_ending) \
        .when(lambda: the_offers_in(an_incident_ending)) \
        .then(_it_retires_the_offer(CHAT_RESOLUTION_OFFER, expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("move", [IncidentStatus.MITIGATED,
                                  IncidentStatus.ESCALATED,
                                  IncidentStatus.RECOMMENDED,
                                  IncidentStatus.FIXING,
                                  IncidentStatus.INVESTIGATING])
def test_a_move_that_still_takes_a_resolution_leaves_the_offer_to_resolve(
        move: IncidentStatus) -> None:
    # Three of these end Argus's part and none ends the incident: something is
    # still owed, and a person who goes on to finish the job resolves it from
    # here. An offer taken away by one of them is a button taken from the
    # person it was for while it could still do what it says.
    an_incident_moving = StatusChanged(incident_id=new_id(), to_status=move, reported=None)

    Scenario() \
        .given(an_incident_moving) \
        .when(lambda: the_offers_in(an_incident_moving)) \
        .then(_it_retires_the_offer(CHAT_RESOLUTION_OFFER, expected=False))


@pytest.mark.unit
@pytest.mark.parametrize("ending", [IncidentStatus.MITIGATED,
                                    IncidentStatus.RESOLVED,
                                    IncidentStatus.ESCALATED,
                                    IncidentStatus.RECOMMENDED,
                                    IncidentStatus.DISPROVEN,
                                    IncidentStatus.WITHDRAWN])
def test_a_move_to_any_ending_takes_the_offer_to_withdraw_away(
        ending: IncidentStatus) -> None:
    # Mitigated among them, where a resolution is still taken: there is no work
    # left to take over once Argus has stopped, and a withdrawal's unwind would
    # put back the change holding the service up.
    an_incident_ending = StatusChanged(incident_id=new_id(), to_status=ending, reported=None)

    Scenario() \
        .given(an_incident_ending) \
        .when(lambda: the_offers_in(an_incident_ending)) \
        .then(_it_retires_the_offer(CHAT_WITHDRAWAL_OFFER, expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("move", [IncidentStatus.ACKNOWLEDGED,
                                  IncidentStatus.INVESTIGATING,
                                  IncidentStatus.MITIGATING,
                                  IncidentStatus.FIXING])
def test_a_move_argus_is_still_working_through_leaves_the_offer_to_withdraw(
        move: IncidentStatus) -> None:
    an_incident_moving = StatusChanged(incident_id=new_id(), to_status=move, reported=None)

    Scenario() \
        .given(an_incident_moving) \
        .when(lambda: the_offers_in(an_incident_moving)) \
        .then(_it_retires_the_offer(CHAT_WITHDRAWAL_OFFER, expected=False))


@pytest.mark.unit
def test_an_expiry_takes_every_offer_away_and_asks_nothing() -> None:
    # The walk carried on without an answer to any of them. The incident can
    # still end either way afterwards, but the buttons already posted are done
    # with.
    some_expiry = OfferExpired(incident_id=new_id(), message=SOME_MESSAGE)

    Scenario() \
        .given(some_expiry) \
        .when(lambda: the_offers_in(some_expiry)) \
        .then(all_of(_it_retires(frozenset({CHAT_RESOLUTION_OFFER, CHAT_WITHDRAWAL_OFFER})),
                     _it_asks_to_confirm(None),
                     _it_offers_to_end_as(None)))


@pytest.mark.unit
@pytest.mark.parametrize("event", [
    *three_steps_of(new_id())[:2],
    PersonWrote(incident_id=new_id(), message=SOME_MESSAGE, person_id=DONT_CARE_PERSON_ID,
                text=DONT_CARE_SAID),
    MessageUnderstood(incident_id=new_id(), message=SOME_MESSAGE, meaning=Meaning.RESOLVE)
], ids=["onset", "action", "person-wrote", "message-understood"])
def test_an_event_about_anything_else_offers_nothing(event: IncidentEvent) -> None:
    # Every other line of the account - the last two about the very message an
    # offer would be about. A destination that put a button on one would ask a
    # person to confirm before Argus had decided there was anything to offer.
    Scenario() \
        .given(event) \
        .when(lambda: the_offers_in(event)) \
        .then(_it_is(nothing_offered()))


def _an_offer(offered: type[ResolutionOffered] | type[WithdrawalOffered]
              ) -> ResolutionOffered | WithdrawalOffered:
    """An offer to end the incident, about `SOME_MESSAGE`."""
    return offered(incident_id=new_id(), message=SOME_MESSAGE, person_id=DONT_CARE_PERSON_ID,
                   person_name=DONT_CARE_PERSON_NAME, said=DONT_CARE_SAID)


def _it_asks_to_confirm(expected: Reference | None) -> Assertion[OfferFacts]:
    def assertion(offers: OfferFacts) -> bool:
        if offers.asks_to_confirm != expected:
            raise AssertionError(
                f"Expected the event to ask its writer to confirm [{expected}], "
                f"it asks about [{offers.asks_to_confirm}]."
            )

        return True

    return assertion


def _it_offers_to_end_as(expected: IncidentStatus | None) -> Assertion[OfferFacts]:
    def assertion(offers: OfferFacts) -> bool:
        if offers.offers_to_end_as != expected:
            raise AssertionError(
                f"Expected the event to offer the ending [{expected}], "
                f"it offers [{offers.offers_to_end_as}]."
            )

        return True

    return assertion


def _it_retires(expected: frozenset[str]) -> Assertion[OfferFacts]:
    def assertion(offers: OfferFacts) -> bool:
        if offers.retires != expected:
            raise AssertionError(
                f"Expected the event to take away the offers {sorted(expected)}, "
                f"it takes away {sorted(offers.retires)}."
            )

        return True

    return assertion


def _it_retires_the_offer(kind: str, *, expected: bool) -> Assertion[OfferFacts]:
    def assertion(offers: OfferFacts) -> bool:
        if (kind in offers.retires) != expected:
            said = "take away" if expected else "leave"
            raise AssertionError(
                f"Expected the event to {said} the offer [{kind}], "
                f"it takes away {sorted(offers.retires)}."
            )

        return True

    return assertion


def _it_is(expected: OfferFacts) -> Assertion[OfferFacts]:
    def assertion(offers: OfferFacts) -> bool:
        if offers != expected:
            raise AssertionError(f"Expected {expected}, got {offers}.")

        return True

    return assertion
