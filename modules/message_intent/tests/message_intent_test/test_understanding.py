"""What the intent reader does with one thing a person wrote.

It keeps what the message was classified as, whatever that was, on the
incident's record, which tells the timeline so - including that Argus found
nothing to act on. And where the person asked for an
ending - the incident is over, or Argus is to stand down - and the incident can
still end that way, it offers that person the chance to confirm: named, so the
offer says who it is to, and carrying their own words, which become the
ending's note. A lead's writer is named too, because the postmortem owes them
the line it reports their lead in. A question is answered, from the incident's
record, whatever the incident's status.

What the message meant, its writer's name and the offer are handed to the
record together, once all of it is known, and the record keeps all of it or
none. A message kept as understood is never looked at again, so where anything
fails on the way nothing is kept, and the message is tried again. A question is kept as
understood without its answer - the walk waits on a message until it is
understood, and an answer is a whole model call - and answered apart, the
answer handed to the record to publish in the write that says it was given,
so a process that dies mid-answer leaves the question owed rather than lost.
It is answered from the account as it stood when it was understood.

A message nobody could classify - the model gave no usable answer, or the
reader gave up on it - is kept as asking for nothing, so it holds nothing up,
and told as unclassified rather than as read as nothing to act on. A question
given up on is answered as one Argus could not work out an answer to, so the
person learns it was read.

It never ends anything. The offer is the whole of what a classification can
do, because a model's classification of a sentence is not a person's decision -
the press that answers the offer is.

The model, the incident's status, the chat platform and the record are each
stood in for: the model's classification and answer are `classifying`'s and
`answering`'s suites, and the rest are somebody else's.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NoReturn

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    a_factory_that_must_not_be_called,
    all_of,
    attempting,
    calling,
    nothing_was_collected,
    one_record_was_logged,
    the_same_error_reached_the_caller,
)
from conversation_contract import Meaning, ThreadMessage
from core import new_id
from core.models import IncidentStatus, Reference, a_chat_message
from core.stored import NewerShape, RowUnreadable
from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import (
    IncidentEvent,
    MessageUnderstood,
    Offered,
    QuestionAnswered,
    ResolutionOffered,
    WithdrawalOffered,
)
from message_intent.understanding import (
    COULD_NOT_ANSWER,
    answer_awaiting,
    give_up_answering,
    give_up_understanding,
    understand,
)

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

SOME_INCIDENT = new_id()
SOME_MESSAGE = a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", "1760000100.000200")
SOME_OTHER_MESSAGE = a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", "1760000200.000300")
SOME_PERSON = "U-some-person"
SOME_WORDS = "rolled the flag back by hand, we're fine"
SOME_NAME = "Some Person"
SOME_TIME = datetime(2026, 10, 11, 1, 0, tzinfo=UTC)
SOME_ANSWER = "The checkout flag was reverted at 12:05, and errors fell after it."
SOME_OTHER_ANSWER = "Nobody had touched the flag before 12:00."

# A status from which the incident can still end either way a person asks.
STILL_WORKED_ON = IncidentStatus.INVESTIGATING

# An account holding nothing, where a case is not about what it holds.
DONT_CARE_ACCOUNT: list[IncidentEvent] = []


@pytest.mark.unit
@pytest.mark.parametrize("meaning", list(Meaning))
def test_every_message_is_kept_with_what_it_was_classified_as(
        meaning: Meaning) -> None:
    happened: list[object] = []

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: meaning,
                                 status_of=lambda _: STILL_WORKED_ON,
                                 person_named=lambda _: SOME_NAME,
                                 record=_TheRecord(happened))) \
        .then(_it_was_classified_as(happened, meaning))


@pytest.mark.unit
@pytest.mark.parametrize("meaning", list(Meaning))
def test_a_message_understood_is_said_with_its_meaning(
        meaning: Meaning, caplog: pytest.LogCaptureFixture) -> None:
    some_message = _a_person_writing()

    Scenario() \
        .given(calling(lambda: caplog.set_level(logging.INFO))) \
        .when(lambda: understand(some_message, meaning_of=lambda _: meaning,
                                 status_of=lambda _: STILL_WORKED_ON,
                                 person_named=lambda _: SOME_NAME,
                                 record=_TheRecord([]))) \
        .then(one_record_was_logged(caplog, "message_intent.understanding", logging.INFO,
                                    "message understood",
                                    values={ARGUS_INCIDENT_ID: some_message.incident_id,
                                            "chat_message": some_message.message.value,
                                            "meaning": meaning.value}))


@pytest.mark.unit
@pytest.mark.parametrize("meaning", [Meaning.RESOLVE, Meaning.WITHDRAW])
def test_nothing_is_kept_where_the_incident_s_status_could_not_be_read(meaning: Meaning) -> None:
    # Kept as understood, the message would never be looked at again, and a
    # person who said it was over would never be offered the chance to confirm
    # it. Raised instead, it is tried again.
    happened: list[object] = []
    some_failure = ConnectionError("the database did not answer")

    Scenario() \
        .when(attempting(lambda: understand(_a_person_writing(), meaning_of=lambda _: meaning,
                                            status_of=_failing_with(some_failure),
                                            person_named=lambda _: SOME_NAME,
                                            record=_TheRecord(happened)))) \
        .then(all_of(the_same_error_reached_the_caller(some_failure),
                     _nothing_was_kept(happened)))


@pytest.mark.unit
@pytest.mark.parametrize("meaning", [Meaning.QUESTION, Meaning.INFORMATION, Meaning.OTHER])
def test_a_message_asking_for_no_ending_is_kept_whatever_stops_the_status_being_read(
        meaning: Meaning) -> None:
    # The status decides only whether an ending can still be offered. Held to it,
    # a "thanks" would be put to the model again and again, and hold up every
    # message after it in its incident.
    happened: list[object] = []
    some_failure = ConnectionError("the database did not answer")

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: meaning,
                                 status_of=_failing_with(some_failure),
                                 person_named=lambda _: SOME_NAME,
                                 record=_TheRecord(happened))) \
        .then(_it_was_classified_as(happened, meaning))


@pytest.mark.unit
@pytest.mark.parametrize("meaning", [Meaning.RESOLVE, Meaning.WITHDRAW, Meaning.INFORMATION])
def test_nothing_is_kept_where_looking_the_writer_up_failed(meaning: Meaning) -> None:
    # A platform that cannot say who somebody is answers with nobody; one that
    # raised said nothing, and the message is tried again.
    happened: list[object] = []
    some_failure = ConnectionError("the chat platform did not answer")

    Scenario() \
        .when(attempting(lambda: understand(_a_person_writing(), meaning_of=lambda _: meaning,
                                            status_of=lambda _: STILL_WORKED_ON,
                                            person_named=_failing_with(some_failure),
                                            record=_TheRecord(happened)))) \
        .then(all_of(the_same_error_reached_the_caller(some_failure),
                     _nothing_was_kept(happened)))


@pytest.mark.unit
def test_a_message_the_model_could_not_classify_is_kept_unclassified_and_is_said(
        caplog: pytest.LogCaptureFixture) -> None:
    # Nothing to act on is the one meaning that does nothing, so the message
    # costs the person an offer and nothing else - which they can still make
    # for themselves, from the page. Told as unclassified, since nobody read it
    # as nothing; the warning is how anybody learns which message on which
    # incident it cost them.
    happened: list[object] = []

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: None,
                                 status_of=lambda _: STILL_WORKED_ON,
                                 person_named=lambda _: SOME_NAME,
                                 record=_TheRecord(happened))) \
        .then(all_of(
            _it_was_kept_unclassified(happened),
            _no_offer_was_made(happened),
            one_record_was_logged(caplog, "message_intent.understanding", logging.WARNING,
                                  "message not classified",
                                  values={ARGUS_INCIDENT_ID: SOME_INCIDENT,
                                          "chat_message": SOME_MESSAGE.value})
        ))


@pytest.mark.unit
def test_a_message_given_up_on_is_kept_unclassified_and_nobody_is_looked_up() -> None:
    # It stops holding up its incident's later messages, and the timeline says
    # nobody could classify it rather than leaving it unsaid.
    happened: list[object] = []

    Scenario() \
        .when(lambda: give_up_understanding(_a_person_writing(),
                                            record=_TheRecord(happened))) \
        .then(all_of(
            _it_was_kept_unclassified(happened),
            _no_offer_was_made(happened),
            _nobody_was_named(happened)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("named", [SOME_NAME, None], ids=["named", "unnamed"])
def test_a_person_saying_it_is_over_is_offered_the_chance_to_confirm(named: str | None) -> None:
    # They said it; the offer is theirs whatever the platform calls them.
    happened: list[object] = []

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: Meaning.RESOLVE,
                                 status_of=lambda _: STILL_WORKED_ON,
                                 person_named=lambda _: named,
                                 record=_TheRecord(happened))) \
        .then(_the_offer_made_was(happened, ResolutionOffered(
            incident_id=SOME_INCIDENT, message=SOME_MESSAGE, person_id=SOME_PERSON,
            person_name=named, said=SOME_WORDS
        )))


@pytest.mark.unit
@pytest.mark.parametrize("named", [SOME_NAME, None], ids=["named", "unnamed"])
def test_a_person_telling_argus_to_stand_down_is_offered_the_chance_to_confirm(
        named: str | None) -> None:
    # The same offer, ending the other way: a withdrawal puts back what Argus
    # changed, which is as much a person's decision as saying it is over.
    happened: list[object] = []

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: Meaning.WITHDRAW,
                                 status_of=lambda _: STILL_WORKED_ON,
                                 person_named=lambda _: named,
                                 record=_TheRecord(happened))) \
        .then(_the_offer_made_was(happened, WithdrawalOffered(
            incident_id=SOME_INCIDENT, message=SOME_MESSAGE, person_id=SOME_PERSON,
            person_name=named, said=SOME_WORDS
        )))


@pytest.mark.unit
@pytest.mark.parametrize(("meaning", "status"), [
    (Meaning.RESOLVE, IncidentStatus.RESOLVED),
    (Meaning.RESOLVE, IncidentStatus.WITHDRAWN),
    (Meaning.RESOLVE, IncidentStatus.DISPROVEN),
    (Meaning.WITHDRAW, IncidentStatus.MITIGATED),
    (Meaning.WITHDRAW, IncidentStatus.ESCALATED),
    (Meaning.WITHDRAW, IncidentStatus.WITHDRAWN),
    (Meaning.RESOLVE, None),
    (Meaning.WITHDRAW, None)
])
def test_no_offer_is_made_for_an_ending_the_incident_no_longer_accepts(
        meaning: Meaning, status: IncidentStatus | None) -> None:
    # A button that could only ever do nothing would be Argus asking a question
    # it had already answered - and nobody is looked up for one. An incident
    # Argus cannot find accepts nothing.
    happened: list[object] = []
    a_name_was_asked_for: Kept[bool] = Kept()

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: meaning,
                                 status_of=lambda _: status,
                                 person_named=a_factory_that_must_not_be_called(
                                     a_name_was_asked_for),
                                 record=_TheRecord(happened))) \
        .then(all_of(_it_was_classified_as(happened, meaning),
                     _no_offer_was_made(happened),
                     nothing_was_collected(a_name_was_asked_for)))


@pytest.mark.unit
def test_a_mitigated_incident_is_still_offered_a_resolution() -> None:
    # Mitigated still owes something, and a person who finished the job is
    # reporting exactly that - where a withdrawal from it is refused.
    happened: list[object] = []

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: Meaning.RESOLVE,
                                 status_of=lambda _: IncidentStatus.MITIGATED,
                                 person_named=lambda _: SOME_NAME,
                                 record=_TheRecord(happened))) \
        .then(_the_offer_made_was(happened, ResolutionOffered(
            incident_id=SOME_INCIDENT, message=SOME_MESSAGE, person_id=SOME_PERSON,
            person_name=SOME_NAME, said=SOME_WORDS
        )))


@pytest.mark.unit
@pytest.mark.parametrize("named", [SOME_NAME, None], ids=["named", "unnamed"])
def test_a_lead_is_kept_with_the_name_of_whoever_wrote_it(named: str | None) -> None:
    # The postmortem reports each lead and owes its writer the line, and a
    # platform id is not a name a reader of the document knows. Kept as the
    # platform gave it, or as nothing where it could not say.
    happened: list[object] = []

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: Meaning.INFORMATION,
                                 status_of=lambda _: STILL_WORKED_ON,
                                 person_named=lambda _: named,
                                 record=_TheRecord(happened))) \
        .then(all_of(_the_writer_was_named(happened, named),
                     _no_offer_was_made(happened)))


@pytest.mark.unit
@pytest.mark.parametrize("meaning", list(Meaning))
def test_understanding_a_message_answers_nothing_a_question_included(meaning: Meaning) -> None:
    # The walk waits on a message until it is understood, and an answer is a
    # whole model call - so a question is kept as understood, awaiting its
    # answer on the record, and answered apart (`answer_awaiting`).
    happened: list[object] = []

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: meaning,
                                 status_of=lambda _: STILL_WORKED_ON,
                                 person_named=lambda _: SOME_NAME,
                                 record=_TheRecord(happened))) \
        .then(_no_answer_was_given(happened))


@pytest.mark.unit
@pytest.mark.parametrize("meaning", [Meaning.QUESTION, Meaning.OTHER])
def test_anything_else_is_offered_nothing_and_nobody_is_looked_up(meaning: Meaning) -> None:
    # The name is looked up only for an offer or a lead, so a thread full of
    # chatter costs the chat platform nothing.
    happened: list[object] = []
    a_name_was_asked_for: Kept[bool] = Kept()

    Scenario() \
        .when(lambda: understand(_a_person_writing(), meaning_of=lambda _: meaning,
                                 status_of=lambda _: STILL_WORKED_ON,
                                 person_named=a_factory_that_must_not_be_called(
                                     a_name_was_asked_for),
                                 record=_TheRecord(happened))) \
        .then(all_of(_no_offer_was_made(happened),
                     nothing_was_collected(a_name_was_asked_for)))


@pytest.mark.unit
@pytest.mark.parametrize("status", [STILL_WORKED_ON, IncidentStatus.MITIGATED,
                                    IncidentStatus.RESOLVED, IncidentStatus.WITHDRAWN],
                         ids=["worked-on", "mitigated", "resolved", "withdrawn"])
def test_a_question_is_answered_whatever_the_incident_s_status(
        status: IncidentStatus) -> None:
    # A question about an incident that has ended is still about something
    # Argus recorded. The answer is handed to the record, which publishes it in
    # the write that says the question was answered.
    happened: list[object] = []

    Scenario() \
        .when(lambda: answer_awaiting(_a_person_writing(),
                                      account_of=lambda _: DONT_CARE_ACCOUNT,
                                      answer_of=lambda _question, _account: SOME_ANSWER,
                                      status_of=lambda _: status,
                                      record=_TheRecord(happened))) \
        .then(_it_was_answered(happened, SOME_ANSWER))


@pytest.mark.unit
def test_a_question_replied_to_is_said(caplog: pytest.LogCaptureFixture) -> None:
    some_question = _a_person_writing()

    Scenario() \
        .given(calling(lambda: caplog.set_level(logging.INFO))) \
        .when(lambda: answer_awaiting(some_question,
                                      account_of=lambda _: DONT_CARE_ACCOUNT,
                                      answer_of=lambda _question, _account: SOME_ANSWER,
                                      status_of=lambda _: STILL_WORKED_ON,
                                      record=_TheRecord([]))) \
        .then(one_record_was_logged(caplog, "message_intent.understanding", logging.INFO,
                                    "question replied to",
                                    values={ARGUS_INCIDENT_ID: some_question.incident_id,
                                            "chat_message": some_question.message.value}))


@pytest.mark.unit
def test_the_model_is_asked_the_question_the_person_wrote() -> None:
    asked: list[ThreadMessage] = []
    some_question = _a_person_writing()

    def answering(question: ThreadMessage, _account: Sequence[IncidentEvent]) -> str:
        asked.append(question)

        return SOME_ANSWER

    Scenario() \
        .when(lambda: answer_awaiting(some_question, account_of=lambda _: DONT_CARE_ACCOUNT,
                                      answer_of=answering,
                                      status_of=lambda _: STILL_WORKED_ON,
                                      record=_TheRecord([]))) \
        .then(_the_model_was_asked(asked, [some_question]))


@pytest.mark.unit
def test_a_question_the_model_could_not_answer_is_told_so_and_said(
        caplog: pytest.LogCaptureFixture) -> None:
    # The person learns their question was read, as a message nobody could
    # classify is still recorded; the warning is how anybody learns which.
    happened: list[object] = []

    Scenario() \
        .when(lambda: answer_awaiting(_a_person_writing(),
                                      account_of=lambda _: DONT_CARE_ACCOUNT,
                                      answer_of=lambda _question, _account: None,
                                      status_of=lambda _: STILL_WORKED_ON,
                                      record=_TheRecord(happened))) \
        .then(all_of(
            _it_was_answered(happened, COULD_NOT_ANSWER),
            one_record_was_logged(caplog, "message_intent.understanding", logging.WARNING,
                                  "question not answered",
                                  values={ARGUS_INCIDENT_ID: SOME_INCIDENT,
                                          "chat_message": SOME_MESSAGE.value})
        ))


@pytest.mark.unit
def test_a_question_about_an_incident_argus_cannot_find_is_answered_with_nothing() -> None:
    # There is no record to answer from, and no thread of Argus's to answer in
    # - but the question is kept as answered all the same, or it would be asked
    # again on every look for ever.
    happened: list[object] = []
    an_answer_was_asked_for: Kept[bool] = Kept()

    Scenario() \
        .when(lambda: answer_awaiting(_a_person_writing(),
                                      account_of=lambda _: DONT_CARE_ACCOUNT,
                                      answer_of=a_factory_that_must_not_be_called(
                                          an_answer_was_asked_for),
                                      status_of=lambda _: None,
                                      record=_TheRecord(happened))) \
        .then(all_of(_it_was_answered_with_nothing(happened),
                     nothing_was_collected(an_answer_was_asked_for)))


@pytest.mark.unit
def test_a_question_given_up_on_is_told_it_could_not_be_answered() -> None:
    # So the person learns it was read, and it is not asked again.
    happened: list[object] = []

    Scenario() \
        .when(lambda: give_up_answering(_a_person_writing(),
                                        status_of=lambda _: STILL_WORKED_ON,
                                        record=_TheRecord(happened))) \
        .then(_it_was_answered(happened, COULD_NOT_ANSWER))


@pytest.mark.unit
def test_a_question_given_up_on_about_an_incident_argus_cannot_find_is_answered_with_nothing(
) -> None:
    # As a question answered: no record to answer from, and no thread of
    # Argus's to answer in, but kept as answered all the same.
    happened: list[object] = []

    Scenario() \
        .when(lambda: give_up_answering(_a_person_writing(),
                                        status_of=lambda _: None,
                                        record=_TheRecord(happened))) \
        .then(_it_was_answered_with_nothing(happened))


@pytest.mark.unit
@pytest.mark.parametrize("unreadable", [
    NewerShape("[handed-over] as an incident's [status]"),
    RowUnreadable("the field [created_at] is missing")
], ids=["a-newer-argus-wrote-it", "nobody-can-read-it"])
def test_a_question_given_up_on_is_said_to_be_where_the_incidents_status_cannot_be_read(
        unreadable: RowUnreadable) -> None:
    # The incident is there, so there is a person to tell. Raised from here, the
    # question would be given up on again every time it fell due, for good.
    happened: list[object] = []

    def status_of(_incident_id: str) -> IncidentStatus | None:
        raise unreadable

    Scenario() \
        .when(lambda: give_up_answering(_a_person_writing(),
                                        status_of=status_of,
                                        record=_TheRecord(happened))) \
        .then(_it_was_answered(happened, COULD_NOT_ANSWER))


@pytest.mark.unit
def test_a_question_is_answered_from_the_account_up_to_its_own_understanding() -> None:
    # The walk waits on a message until it is understood, and goes on while the
    # answer is worked out. Up to that line the account holds nothing the
    # person could not have seen when they asked; after it, what it holds
    # depends on how far the walk had got by the time the answer was asked.
    before = MessageUnderstood(incident_id=SOME_INCIDENT, message=SOME_OTHER_MESSAGE,
                               meaning=Meaning.INFORMATION)
    its_own = MessageUnderstood(incident_id=SOME_INCIDENT, message=SOME_MESSAGE,
                                meaning=Meaning.QUESTION)
    after = QuestionAnswered(incident_id=SOME_INCIDENT, message=SOME_OTHER_MESSAGE,
                             answer=SOME_OTHER_ANSWER)
    handed: list[Sequence[IncidentEvent]] = []

    Scenario() \
        .when(lambda: answer_awaiting(_a_person_writing(),
                                      account_of=lambda _: [before, its_own, after],
                                      answer_of=_answering_and_keeping_the_account(handed),
                                      status_of=lambda _: STILL_WORKED_ON,
                                      record=_TheRecord([]))) \
        .then(_the_model_was_handed(handed, [before]))


@pytest.mark.unit
def test_another_message_understood_does_not_end_the_account_a_question_is_answered_from(
) -> None:
    # Only the question's own line marks when it was understood.
    another = MessageUnderstood(incident_id=SOME_INCIDENT, message=SOME_OTHER_MESSAGE,
                                meaning=Meaning.QUESTION)
    its_own = MessageUnderstood(incident_id=SOME_INCIDENT, message=SOME_MESSAGE,
                                meaning=Meaning.QUESTION)
    handed: list[Sequence[IncidentEvent]] = []

    Scenario() \
        .when(lambda: answer_awaiting(_a_person_writing(),
                                      account_of=lambda _: [another, its_own],
                                      answer_of=_answering_and_keeping_the_account(handed),
                                      status_of=lambda _: STILL_WORKED_ON,
                                      record=_TheRecord([]))) \
        .then(_the_model_was_handed(handed, [another]))


@pytest.mark.unit
def test_a_question_whose_understanding_is_not_in_the_account_is_answered_from_all_of_it(
) -> None:
    # The line is missing where it could not be published, which costs the
    # timeline that line alone. The account as it stands is all there is.
    some_account: list[IncidentEvent] = [
        MessageUnderstood(incident_id=SOME_INCIDENT, message=SOME_OTHER_MESSAGE,
                          meaning=Meaning.INFORMATION),
        QuestionAnswered(incident_id=SOME_INCIDENT, message=SOME_OTHER_MESSAGE,
                         answer=SOME_OTHER_ANSWER)
    ]
    handed: list[Sequence[IncidentEvent]] = []

    Scenario() \
        .when(lambda: answer_awaiting(_a_person_writing(),
                                      account_of=lambda _: some_account,
                                      answer_of=_answering_and_keeping_the_account(handed),
                                      status_of=lambda _: STILL_WORKED_ON,
                                      record=_TheRecord([]))) \
        .then(_the_model_was_handed(handed, some_account))


class _TheRecord:
    """Stands in for the incident's record of its conversation, keeping each
    write it was asked for."""

    def __init__(self, happened: list[object]) -> None:
        self._happened = happened

    def understood(self,
                   understood: MessageUnderstood,
                   /,
                   *,
                   person_name: str | None,
                   offer: Offered | None) -> None:
        self._happened.append(_Understood(understood, person_name, offer))

    def answered(self, question: Reference, answer: QuestionAnswered | None) -> None:
        self._happened.append(_AnswerKept(question, answer))


@dataclass(frozen=True)
class _Understood:
    """The record told, in one write, what a message meant, what its writer is
    called and what they were offered."""

    understood: MessageUnderstood
    person_name: str | None
    offer: Offered | None


@dataclass(frozen=True)
class _AnswerKept:
    """The record told a question was answered, and with what."""

    question: Reference
    answer: QuestionAnswered | None


def _a_person_writing() -> ThreadMessage:
    return ThreadMessage(incident_id=SOME_INCIDENT, message=SOME_MESSAGE,
                         person_id=SOME_PERSON, text=SOME_WORDS, written_at=SOME_TIME)


def _failing_with(failure: Exception) -> Callable[[str], NoReturn]:
    """A collaborator asked by name that raises `failure` instead of answering."""
    def asked(_: str) -> NoReturn:
        raise failure

    return asked


def _answering_and_keeping_the_account(
    handed: list[Sequence[IncidentEvent]]
) -> Callable[[ThreadMessage, Sequence[IncidentEvent]], str]:
    """A model answering any question, keeping the account it was handed."""
    def answering(_question: ThreadMessage, account: Sequence[IncidentEvent]) -> str:
        handed.append(list(account))

        return SOME_ANSWER

    return answering


def _the_model_was_handed(handed: list[Sequence[IncidentEvent]],
                          expected: list[IncidentEvent]) -> Assertion[object]:
    """The model asked once, handed exactly this account."""
    def assertion(_: object) -> bool:
        if handed != [expected]:
            raise AssertionError(
                f"Expected the model handed the account {expected} once, and it was "
                f"handed {handed}."
            )

        return True

    return assertion


def _it_was_classified_as(happened: list[object],
                          meaning: Meaning,
                          *,
                          unclassified: bool = False) -> Assertion[object]:
    def assertion(_: object) -> bool:
        kept = [(entry.understood.incident_id, entry.understood.message,
                 entry.understood.meaning, entry.understood.unclassified)
                for entry in happened if isinstance(entry, _Understood)]

        if kept != [(SOME_INCIDENT, SOME_MESSAGE, meaning, unclassified)]:
            raise AssertionError(
                f"Expected the message kept once as [{meaning}]"
                f"{', unclassified' if unclassified else ''}, got {kept}."
            )

        return True

    return assertion


def _it_was_kept_unclassified(happened: list[object]) -> Assertion[object]:
    """Kept as asking for nothing, and told as nobody's classification."""
    return _it_was_classified_as(happened, Meaning.OTHER, unclassified=True)


def _nobody_was_named(happened: list[object]) -> Assertion[object]:
    return _the_writer_was_named(happened, None)


def _nothing_was_kept(happened: list[object]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if happened:
            raise AssertionError(f"Expected nothing kept, got {happened}.")

        return True

    return assertion


def _it_was_answered(happened: list[object], expected: str) -> Assertion[object]:
    """The question kept as answered once, with an answer to this message on
    this incident, and it is this one."""
    def assertion(_: object) -> bool:
        kept = [(entry.question, entry.answer.incident_id, entry.answer.message,
                 entry.answer.answer)
                for entry in happened
                if isinstance(entry, _AnswerKept) and entry.answer is not None]
        answered_with_nothing = [entry for entry in happened
                                 if isinstance(entry, _AnswerKept) and entry.answer is None]

        if kept != [(SOME_MESSAGE, SOME_INCIDENT, SOME_MESSAGE, expected)] \
                or answered_with_nothing:
            raise AssertionError(
                f"Expected the question answered once with [{expected}], got {kept}"
                f"{' and answered with nothing' if answered_with_nothing else ''}."
            )

        return True

    return assertion


def _it_was_answered_with_nothing(happened: list[object]) -> Assertion[object]:
    """The question kept as answered, once, with nothing said."""
    def assertion(_: object) -> bool:
        kept = [entry for entry in happened if isinstance(entry, _AnswerKept)]

        if kept != [_AnswerKept(SOME_MESSAGE, None)]:
            raise AssertionError(
                f"Expected the question kept as answered with nothing said, got {kept}."
            )

        return True

    return assertion


def _no_answer_was_given(happened: list[object]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        answers = [entry for entry in happened
                   if isinstance(entry, _AnswerKept)]

        if answers:
            raise AssertionError(f"Expected no answer, got {answers}.")

        return True

    return assertion


def _the_model_was_asked(asked: list[ThreadMessage],
                         expected: list[ThreadMessage]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if asked != expected:
            raise AssertionError(
                f"Expected the model asked {[q.text for q in expected]}, and it was asked "
                f"{[q.text for q in asked]}."
            )

        return True

    return assertion


def _the_writer_was_named(happened: list[object], named: str | None) -> Assertion[object]:
    """The message kept once, with its writer called this - or nothing, where
    nobody could say or nobody was asked."""
    def assertion(_: object) -> bool:
        names = [entry.person_name for entry in happened if isinstance(entry, _Understood)]

        if names != [named]:
            raise AssertionError(
                f"Expected the message kept once, its writer named [{named}], got {names}."
            )

        return True

    return assertion


def _the_offer_made_was(happened: list[object], expected: Offered) -> Assertion[object]:
    """Exactly one offer, and it is this one - its kind included, which is what
    says which ending the press will confirm - kept in the one write with what
    the message meant and its writer's name."""
    def assertion(_: object) -> bool:
        offers = [entry.offer.model_dump(exclude={"id", "at"})
                  if entry.offer is not None else None
                  for entry in happened if isinstance(entry, _Understood)]
        wanted = expected.model_dump(exclude={"id", "at"})

        if offers != [wanted]:
            raise AssertionError(f"Expected one offer, {wanted}, got {offers}.")

        return _the_writer_was_named(happened, expected.person_name)(_)

    return assertion


def _no_offer_was_made(happened: list[object]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        offers = [entry.offer for entry in happened
                  if isinstance(entry, _Understood) and entry.offer is not None]

        if offers:
            raise AssertionError(f"Expected no offer, got {offers}.")

        return True

    return assertion
