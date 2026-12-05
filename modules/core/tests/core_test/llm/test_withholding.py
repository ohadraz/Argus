"""What of a turn's results the model is sent, so the next request stays inside
the run's token bound.

The bound is charged after a turn is paid for, so an answer sent unweighed is
billed in full however far past the bound it takes the run. What is asserted
here is the weighing: what fits goes as it came, what does not is withheld
largest first and said to be too large, a withheld answer never makes the reply
larger than it was, and only what was read is ever withheld - the loop's own
words, the news and the notice go whatever their size, and take their room
first.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from core.llm import TOO_LARGE_TO_SEND, Sent, tokens_at_most, within_room
from core.models import ToolResult

SOME_CALL_ID = "toolu_first"
SOME_OTHER_CALL_ID = "toolu_second"
SOME_THIRD_CALL_ID = "toolu_third"
EVERY_CALL = {SOME_CALL_ID, SOME_OTHER_CALL_ID, SOME_THIRD_CALL_ID}

# Three answers of three sizes, each well past what is said in a withheld
# answer's place, so withholding any of them shrinks the reply.
SOME_SMALL_ANSWER = "a" * (2 * tokens_at_most(TOO_LARGE_TO_SEND))
SOME_MIDDLING_ANSWER = "b" * (4 * tokens_at_most(TOO_LARGE_TO_SEND))
SOME_LARGE_ANSWER = "c" * (8 * tokens_at_most(TOO_LARGE_TO_SEND))

# Shorter than what would be said in its place, so withholding it saves nothing.
SOME_ANSWER_SHORTER_THAN_ITS_REFUSAL = "no deploys"

# What is sent beside the results, where a test is about the results rather
# than it.
NO_NEWS = ""
NO_NOTICE = ""
SOME_NEWS = "\n\nSomeone in the thread wrote: the deploy at 11:04 touched checkout."
SOME_NOTICE = "This is your last turn: call final_answer now."

A_ROOM_HOLDING_NOTHING = 0


@pytest.mark.unit
def test_results_that_fit_are_sent_as_they_came() -> None:
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_SMALL_ANSWER),
                    ToolResult(call_id=SOME_OTHER_CALL_ID, content=SOME_LARGE_ANSWER)]
    a_room_holding_them_exactly = (tokens_at_most(SOME_SMALL_ANSWER)
                                   + tokens_at_most(SOME_LARGE_ANSWER))

    Scenario() \
        .given(some_results) \
        .when(lambda: within_room(some_results, a_room_holding_them_exactly,
                                  weighed=EVERY_CALL, postscript=NO_NEWS, notice=NO_NOTICE)) \
        .then(the_answer_was(Sent(results=some_results, withheld=[],
                                  postscript=NO_NEWS, notice=NO_NOTICE)))


@pytest.mark.unit
def test_the_largest_result_is_withheld_first_and_said_to_be_too_large() -> None:
    # Largest first, because one oversized answer is what this exists for, and
    # withholding it alone keeps every other answer the turn asked for. Said
    # to be too large, and failed, so the model asks for less rather than
    # reading the refusal as evidence.
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_SMALL_ANSWER),
                    ToolResult(call_id=SOME_OTHER_CALL_ID, content=SOME_LARGE_ANSWER),
                    ToolResult(call_id=SOME_THIRD_CALL_ID, content=SOME_MIDDLING_ANSWER)]
    a_room_holding_all_but_the_largest = (tokens_at_most(SOME_SMALL_ANSWER)
                                          + tokens_at_most(SOME_MIDDLING_ANSWER)
                                          + tokens_at_most(TOO_LARGE_TO_SEND))

    Scenario() \
        .given(some_results) \
        .when(lambda: within_room(some_results, a_room_holding_all_but_the_largest,
                                  weighed=EVERY_CALL, postscript=NO_NEWS, notice=NO_NOTICE)) \
        .then(the_answer_was(Sent(
            results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_SMALL_ANSWER),
                     ToolResult(call_id=SOME_OTHER_CALL_ID, content=TOO_LARGE_TO_SEND,
                                failed=True),
                     ToolResult(call_id=SOME_THIRD_CALL_ID, content=SOME_MIDDLING_ANSWER)],
            withheld=[SOME_OTHER_CALL_ID],
            postscript=NO_NEWS,
            notice=NO_NOTICE
        )))


@pytest.mark.unit
def test_results_are_withheld_until_the_rest_fit_and_named_in_the_order_they_came() -> None:
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_SMALL_ANSWER),
                    ToolResult(call_id=SOME_OTHER_CALL_ID, content=SOME_LARGE_ANSWER),
                    ToolResult(call_id=SOME_THIRD_CALL_ID, content=SOME_MIDDLING_ANSWER)]
    a_room_holding_only_the_smallest = (tokens_at_most(SOME_SMALL_ANSWER)
                                        + 2 * tokens_at_most(TOO_LARGE_TO_SEND))

    Scenario() \
        .given(some_results) \
        .when(lambda: within_room(some_results, a_room_holding_only_the_smallest,
                                  weighed=EVERY_CALL, postscript=NO_NEWS, notice=NO_NOTICE)) \
        .then(the_answer_was(Sent(
            results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_SMALL_ANSWER),
                     ToolResult(call_id=SOME_OTHER_CALL_ID, content=TOO_LARGE_TO_SEND,
                                failed=True),
                     ToolResult(call_id=SOME_THIRD_CALL_ID, content=TOO_LARGE_TO_SEND,
                                failed=True)],
            withheld=[SOME_OTHER_CALL_ID, SOME_THIRD_CALL_ID],
            postscript=NO_NEWS,
            notice=NO_NOTICE
        )))


@pytest.mark.unit
def test_a_result_no_larger_than_what_would_be_said_in_its_place_is_never_withheld() -> None:
    # Withholding it would make the reply larger. A call needs a result
    # whatever the room, so where even the small ones do not fit, every large
    # one goes and the small ones are sent - and the bound ends the run on the
    # turn after.
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_ANSWER_SHORTER_THAN_ITS_REFUSAL),
                    ToolResult(call_id=SOME_OTHER_CALL_ID, content=SOME_LARGE_ANSWER)]

    Scenario() \
        .given(some_results) \
        .when(lambda: within_room(some_results, A_ROOM_HOLDING_NOTHING,
                                  weighed=EVERY_CALL, postscript=NO_NEWS, notice=NO_NOTICE)) \
        .then(the_answer_was(Sent(
            results=[ToolResult(call_id=SOME_CALL_ID,
                                content=SOME_ANSWER_SHORTER_THAN_ITS_REFUSAL),
                     ToolResult(call_id=SOME_OTHER_CALL_ID, content=TOO_LARGE_TO_SEND,
                                failed=True)],
            withheld=[SOME_OTHER_CALL_ID],
            postscript=NO_NEWS,
            notice=NO_NOTICE
        )))


@pytest.mark.unit
def test_a_result_that_read_nothing_is_sent_whatever_its_size() -> None:
    # An answer sent back, a weighing, a correction: the loop's own words, lost
    # if withheld, and "ask for less of it" is the wrong thing to say in their
    # place. Sent whatever the room - and the bound ends the run on the turn
    # after.
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_LARGE_ANSWER, failed=True),
                    ToolResult(call_id=SOME_OTHER_CALL_ID, content=SOME_MIDDLING_ANSWER)]
    only_the_second_read = {SOME_OTHER_CALL_ID}

    Scenario() \
        .given(some_results) \
        .when(lambda: within_room(some_results, A_ROOM_HOLDING_NOTHING,
                                  weighed=only_the_second_read, postscript=NO_NEWS,
                                  notice=NO_NOTICE)) \
        .then(the_answer_was(Sent(
            results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_LARGE_ANSWER, failed=True),
                     ToolResult(call_id=SOME_OTHER_CALL_ID, content=TOO_LARGE_TO_SEND,
                                failed=True)],
            withheld=[SOME_OTHER_CALL_ID],
            postscript=NO_NEWS,
            notice=NO_NOTICE
        )))


@pytest.mark.unit
def test_what_read_nothing_takes_its_room_before_the_reads_are_weighed() -> None:
    # Sent whatever its size, so a room that holds the read alone does not hold
    # the read beside it - counted, the read is withheld.
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_MIDDLING_ANSWER, failed=True),
                    ToolResult(call_id=SOME_OTHER_CALL_ID, content=SOME_LARGE_ANSWER)]
    a_room_holding_the_read_alone = tokens_at_most(SOME_LARGE_ANSWER)

    Scenario() \
        .given(some_results) \
        .when(lambda: within_room(some_results, a_room_holding_the_read_alone,
                                  weighed={SOME_OTHER_CALL_ID}, postscript=NO_NEWS,
                                  notice=NO_NOTICE)) \
        .then(the_answer_was(Sent(
            results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_MIDDLING_ANSWER,
                                failed=True),
                     ToolResult(call_id=SOME_OTHER_CALL_ID, content=TOO_LARGE_TO_SEND,
                                failed=True)],
            withheld=[SOME_OTHER_CALL_ID],
            postscript=NO_NEWS,
            notice=NO_NOTICE
        )))


@pytest.mark.unit
def test_the_news_takes_its_room_before_the_reads_are_weighed() -> None:
    # It rides on the reply whatever its size - people's words from the thread
    # can be long - so a room that holds the read alone does not hold the read
    # with the news beside it. Carried on what is sent, so the reply goes with
    # the news that was weighed.
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_LARGE_ANSWER)]
    a_room_holding_the_read_alone = tokens_at_most(SOME_LARGE_ANSWER)

    Scenario() \
        .given(some_results) \
        .when(lambda: within_room(some_results, a_room_holding_the_read_alone,
                                  weighed={SOME_CALL_ID}, postscript=SOME_NEWS, notice=NO_NOTICE)) \
        .then(the_answer_was(Sent(
            results=[ToolResult(call_id=SOME_CALL_ID, content=TOO_LARGE_TO_SEND, failed=True)],
            withheld=[SOME_CALL_ID],
            postscript=SOME_NEWS,
            notice=NO_NOTICE
        )))


@pytest.mark.unit
def test_the_notice_takes_its_room_before_the_reads_are_weighed() -> None:
    # Sent apart from the results now, and no less sent whatever the room: a
    # last turn told nothing of being the last does not answer. So where the
    # results and the notice together pass the bound, a result is withheld -
    # never the notice.
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_LARGE_ANSWER)]
    a_room_holding_the_read_alone = tokens_at_most(SOME_LARGE_ANSWER)

    Scenario() \
        .given(some_results) \
        .when(lambda: within_room(some_results, a_room_holding_the_read_alone,
                                  weighed={SOME_CALL_ID}, postscript=NO_NEWS, notice=SOME_NOTICE)) \
        .then(the_answer_was(Sent(
            results=[ToolResult(call_id=SOME_CALL_ID, content=TOO_LARGE_TO_SEND, failed=True)],
            withheld=[SOME_CALL_ID],
            postscript=NO_NEWS,
            notice=SOME_NOTICE
        )))


@pytest.mark.unit
def test_a_result_is_weighed_by_its_bytes_so_never_as_smaller_than_it_is() -> None:
    # On the assumption that a token covers at least one byte of UTF-8, a
    # result's bytes are at least its tokens' worth - where its characters can
    # be fewer, by a factor of four for text far from ASCII.
    some_character_of_two_bytes = "é"
    some_characters = 10
    the_bytes_they_take = some_characters * len(some_character_of_two_bytes.encode("utf-8"))

    Scenario() \
        .given(some_text := some_character_of_two_bytes * some_characters) \
        .when(lambda: tokens_at_most(some_text)) \
        .then(the_answer_was(the_bytes_they_take))
