"""What is said of what passed with people, as its lines read.

Asked through `build_narration`: what a context answers is not yet a line. The
minute, the address, the aside and what a read rules out are laid beside it
elsewhere, and are the subjects of `test_laying_out` and `test_ruling_out`.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, all_of, the_answer_was
from conversation_contract import Meaning
from core import new_id
from incident_events import MessageUnderstood, ResolutionOffered, WithdrawalOffered
from narration.conversation import said_as_meant
from narration.narrating import build_narration

from narration_test.framework.assertions import (
    the_lines_are_credited_to,
    the_only_line_does_not_say,
    the_only_line_marks,
    the_only_line_mentions,
    the_only_line_says,
)
from narration_test.framework.builders import (
    a_person_writing,
    a_post_slack_refused,
    a_reading,
    an_answer,
    an_offer,
    an_offer_expired,
)
from narration_test.framework.values import (
    ARGUS,
    COMMUNICATOR,
    INTENT_READER,
    SOME_MESSAGE,
    SOME_PERSON,
    UNNAMED_PERSON,
)

# What the line for a message nobody could classify says, and no other does -
# and what the line for one the model classified says, and that one does not.
COULD_NOT_CLASSIFY = "Could not classify"
CLASSIFIED = "Classified"


@pytest.mark.unit
def test_a_line_that_never_reached_a_channel_says_which_one_and_why() -> None:
    # The page's line about the page's own rival. Every other sentence here was
    # read in Slack too; this is the one saying which sentence was not - and
    # the refusal is set apart because it is the actionable half, a renamed
    # channel and a revoked token being fixed by different people.
    some_refusal = "channel_not_found"
    a_channel_that_is_not_there = "#war-room"

    a_post_slack_would_not_take = a_post_slack_refused(
        channel=a_channel_that_is_not_there,
        refusal=some_refusal
    )

    Scenario() \
        .given(a_post_slack_would_not_take) \
        .when(lambda: build_narration([a_post_slack_would_not_take])) \
        .then(all_of(the_only_line_mentions(a_channel_that_is_not_there),
                     the_only_line_marks(some_refusal),
                     the_lines_are_credited_to([COMMUNICATOR])))


@pytest.mark.unit
def test_what_a_person_wrote_is_said_in_their_own_words() -> None:
    # The one line on the page Argus did not write. Their words are the marked
    # part, untouched: a paraphrase would be Argus putting its reading of them
    # where the reader expects the person - and the reading has a line of its
    # own.
    the_words = "rolled the flag back by hand, we're fine"
    some_message = a_person_writing(the_words)

    Scenario() \
        .given(some_message) \
        .when(lambda: build_narration([some_message])) \
        .then(all_of(the_only_line_marks(the_words),
                     the_lines_are_credited_to([UNNAMED_PERSON])))


@pytest.mark.unit
@pytest.mark.parametrize(("meaning", "said"), [
    (Meaning.RESOLVE, "Reported the incident resolved"),
    (Meaning.WITHDRAW, "Asked Argus to stand down")
], ids=["resolve", "withdraw"])
def test_a_message_that_ended_the_incident_is_said_as_the_report_it_was(meaning: Meaning,
                                                                        said: str) -> None:
    # Said as no more than something written, a report reads as one Argus was
    # free to pass over. Their words stay the marked part, untouched, and the
    # line is theirs by name.
    the_words = "rolled it back, all fine"
    some_line = build_narration([a_person_writing(the_words)])[0]

    Scenario() \
        .given(some_line) \
        .when(lambda: [said_as_meant(some_line, meaning, SOME_PERSON)]) \
        .then(all_of(the_only_line_marks(the_words),
                     the_lines_are_credited_to([SOME_PERSON]),
                     the_only_line_says(said)))


@pytest.mark.unit
@pytest.mark.parametrize("meaning", [Meaning.QUESTION, Meaning.INFORMATION, Meaning.OTHER])
def test_a_message_that_ended_nothing_is_said_as_written(meaning: Meaning) -> None:
    # What came of it is its own line, in the intent reader's voice.
    dont_care_who_wrote_it = "dont care"
    some_line = build_narration([a_person_writing()])[0]

    Scenario() \
        .given(some_line) \
        .when(lambda: said_as_meant(some_line, meaning, dont_care_who_wrote_it)) \
        .then(the_answer_was(some_line))


@pytest.mark.unit
def test_a_report_from_somebody_the_platform_could_not_name_is_said_by_a_person() -> None:
    some_line = build_narration([a_person_writing()])[0]

    Scenario() \
        .given(some_line) \
        .when(lambda: [said_as_meant(some_line, Meaning.RESOLVE, None)]) \
        .then(the_lines_are_credited_to([UNNAMED_PERSON]))


@pytest.mark.unit
@pytest.mark.parametrize(("meaning", "said_as"), [
    (Meaning.RESOLVE, "a resolution"),
    (Meaning.QUESTION, "a question"),
    (Meaning.INFORMATION, "new information"),
    (Meaning.WITHDRAW, "a request to stand down"),
    (Meaning.OTHER, "nothing to act on")
])
def test_what_a_message_was_classified_as_is_said_by_the_intent_reader(meaning: Meaning,
                                                                       said_as: str) -> None:
    # Every message gets a line saying what Argus made of it, including that it
    # made nothing of it - the person who wrote "thanks" can see it was understood.
    some_reading = a_reading(meaning)

    Scenario() \
        .given(some_reading) \
        .when(lambda: build_narration([some_reading])) \
        .then(all_of(the_only_line_marks(said_as),
                     the_only_line_does_not_say(COULD_NOT_CLASSIFY),
                     the_lines_are_credited_to([INTENT_READER])))


@pytest.mark.unit
def test_a_message_nobody_could_classify_is_said_so_and_not_as_classified() -> None:
    # Taken as nothing to act on so it holds nothing up - which is not the
    # model reading it as nothing, and the timeline does not say it was.
    some_reading = MessageUnderstood(incident_id=new_id(), message=SOME_MESSAGE,
                                     meaning=Meaning.OTHER, unclassified=True)

    Scenario() \
        .given(some_reading) \
        .when(lambda: build_narration([some_reading])) \
        .then(all_of(the_only_line_says(COULD_NOT_CLASSIFY),
                     the_only_line_does_not_say(CLASSIFIED),
                     the_only_line_marks("nothing to act on"),
                     the_lines_are_credited_to([INTENT_READER])))


@pytest.mark.unit
@pytest.mark.parametrize(("person_name", "asked"), [
    (SOME_PERSON, SOME_PERSON),
    (None, "whoever wrote it")
])
def test_an_offer_to_resolve_names_who_was_asked(person_name: str | None,
                                                 asked: str) -> None:
    # The offer is addressed to one person and only their press counts, so the
    # line says who - and a person the chat platform could not name is still
    # somebody who was asked, not nobody.
    some_offer = an_offer(ResolutionOffered, person_name)

    Scenario() \
        .given(some_offer) \
        .when(lambda: build_narration([some_offer])) \
        .then(all_of(the_only_line_marks(asked),
                     the_lines_are_credited_to([INTENT_READER])))


@pytest.mark.unit
@pytest.mark.parametrize(("person_name", "asked"), [
    (SOME_PERSON, SOME_PERSON),
    (None, "whoever wrote it")
])
def test_an_offer_to_withdraw_names_who_was_asked_and_what_confirming_does(
        person_name: str | None, asked: str) -> None:
    # Said, because it is the one thing a press does that a person might not
    # expect: Argus stops, and puts back what it changed.
    some_offer = an_offer(WithdrawalOffered, person_name)

    Scenario() \
        .given(some_offer) \
        .when(lambda: build_narration([some_offer])) \
        .then(all_of(the_only_line_marks(asked),
                     the_only_line_says("stand down", "put back"),
                     the_lines_are_credited_to([INTENT_READER])))


@pytest.mark.unit
def test_an_answer_to_a_question_is_said_whole_by_the_intent_reader() -> None:
    # The reply the person who asked is owed, in the thread they asked it in:
    # the answer itself, set apart and never shortened - a line that sends a
    # reader elsewhere for the rest is no answer.
    some_answer = ("Argus reverted the checkout flag at 10:16 and is waiting "
                   "for the error rate to recover")
    some_answering = an_answer(some_answer)

    Scenario() \
        .given(some_answering) \
        .when(lambda: build_narration([some_answering])) \
        .then(all_of(the_only_line_marks(some_answer),
                     the_lines_are_credited_to([INTENT_READER])))


@pytest.mark.unit
def test_an_offer_not_confirmed_in_time_is_said_by_argus() -> None:
    # The walk waited on a person and went on without them. Argus's own line,
    # because it was Argus that decided to carry on - and it says why, so a
    # reader does not take the next step for one taken over a person's head.
    some_expiry = an_offer_expired()

    # Not "the offer to resolve": an expiry carries only the message, and the
    # offer it ends may have been to withdraw.
    Scenario() \
        .given(some_expiry) \
        .when(lambda: build_narration([some_expiry])) \
        .then(all_of(the_only_line_marks("not confirmed in time"),
                     the_only_line_does_not_say("resolve"),
                     the_lines_are_credited_to([ARGUS])))
