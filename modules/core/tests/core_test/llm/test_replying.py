"""What a model driving a loop is told before its next turn.

The results of what it asked for, with news from the thread riding on the last
of them - people's words, which arrive between two turns and are read as what
came back. Argus's own notice to it - that this is its last turn - is not: it
follows the results as an entry of its own (`Notice`), so the transcript holds
it as Argus speaking rather than as words in a tool result, where text from
outside Argus arrives; where it reaches the model is the adapter's to say. A
turn that asked for nothing still has to be answered, or the conversation holds
two turns from the model in a row; the agent says in words of its own what such
a turn is told, and the news rides on that instead.

Both agents said this in their own copy. The words are theirs; the shape is
said once here. What it is handed is what `within_room` sent, news and notice
and all, so a reply built here has been weighed against the run's token bound
whichever agent builds it.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from core.llm import TOO_LARGE_TO_SEND, Sent, told_next
from core.models import Ask, Notice, ToolResult, ToolResults

SOME_NEWS = "\n\nSomeone in the thread wrote: the deploy at 11:04 touched checkout."
SOME_NOTICE = "This is your last turn: call final_answer now."
SOME_REMARK = "That turn asked for nothing."
SOME_CALL_ID = "call-1"
SOME_OTHER_CALL_ID = "call-2"
SOME_CONTENT = "3 log lines"
SOME_OTHER_CONTENT = "no deploys"
NO_NEWS = ""
NO_NOTICE = ""
NOTHING_WITHHELD: list[str] = []


@pytest.mark.unit
def test_the_news_rides_on_the_last_result_and_the_others_are_as_they_came() -> None:
    Scenario() \
        .given(sent := Sent(results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT),
                                     ToolResult(call_id=SOME_OTHER_CALL_ID,
                                                content=SOME_OTHER_CONTENT)],
                            withheld=NOTHING_WITHHELD,
                            postscript=SOME_NEWS,
                            notice=NO_NOTICE)) \
        .when(lambda: told_next(sent, nothing_asked=SOME_REMARK)) \
        .then(the_answer_was([ToolResults(results=[
            ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT),
            ToolResult(call_id=SOME_OTHER_CALL_ID,
                       content=SOME_OTHER_CONTENT + SOME_NEWS)
        ])]))


@pytest.mark.unit
def test_the_notice_follows_the_results_as_an_entry_of_its_own() -> None:
    # Argus's own words to the model, not something a tool read: inside a
    # result, an instruction arrives where a model trained against injected
    # text weighs instructions least.
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT)]

    Scenario() \
        .given(sent := Sent(results=some_results, withheld=NOTHING_WITHHELD, postscript=NO_NEWS,
                            notice=SOME_NOTICE)) \
        .when(lambda: told_next(sent, nothing_asked=SOME_REMARK)) \
        .then(the_answer_was([ToolResults(results=some_results), Notice(text=SOME_NOTICE)]))


@pytest.mark.unit
def test_news_and_a_notice_together_are_kept_apart() -> None:
    # People's words stay with the results, as data; Argus's notice goes on
    # its own channel after them.
    Scenario() \
        .given(sent := Sent(results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT)],
                            withheld=NOTHING_WITHHELD, postscript=SOME_NEWS, notice=SOME_NOTICE)) \
        .when(lambda: told_next(sent, nothing_asked=SOME_REMARK)) \
        .then(the_answer_was([
            ToolResults(results=[ToolResult(call_id=SOME_CALL_ID,
                                            content=SOME_CONTENT + SOME_NEWS)]),
            Notice(text=SOME_NOTICE)
        ]))


@pytest.mark.unit
@pytest.mark.parametrize("failed", [True, False], ids=["failed", "answered"])
def test_the_last_result_keeps_whether_it_failed(*, failed: bool) -> None:
    # A failed result says "fix this" and an answered one "this is what came
    # back"; news riding on it says neither.
    Scenario() \
        .given(sent := Sent(results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT,
                                                failed=failed)],
                            withheld=NOTHING_WITHHELD,
                            postscript=SOME_NEWS,
                            notice=NO_NOTICE)) \
        .when(lambda: told_next(sent, nothing_asked=SOME_REMARK)) \
        .then(the_answer_was([ToolResults(results=[
            ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT + SOME_NEWS,
                       failed=failed)
        ])]))


@pytest.mark.unit
def test_news_rides_on_a_result_withheld_as_too_large() -> None:
    # Weighed before the news rides on, so the news is never withheld with the
    # answer it rides on - it rides on what is said in its place.
    Scenario() \
        .given(sent := Sent(results=[ToolResult(call_id=SOME_CALL_ID,
                                                content=TOO_LARGE_TO_SEND, failed=True)],
                            withheld=[SOME_CALL_ID],
                            postscript=SOME_NEWS,
                            notice=NO_NOTICE)) \
        .when(lambda: told_next(sent, nothing_asked=SOME_REMARK)) \
        .then(the_answer_was([ToolResults(results=[
            ToolResult(call_id=SOME_CALL_ID, content=TOO_LARGE_TO_SEND + SOME_NEWS,
                       failed=True)
        ])]))


@pytest.mark.unit
def test_with_nothing_due_the_results_are_told_as_they_came() -> None:
    some_results = [ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT)]

    Scenario() \
        .given(sent := Sent(results=some_results, withheld=NOTHING_WITHHELD, postscript=NO_NEWS,
                            notice=NO_NOTICE)) \
        .when(lambda: told_next(sent, nothing_asked=SOME_REMARK)) \
        .then(the_answer_was([ToolResults(results=some_results)]))


@pytest.mark.unit
def test_a_turn_that_asked_for_nothing_is_told_the_remark_with_the_news_on_it() -> None:
    # Dropped there, news would be counted as shown and never sent.
    Scenario() \
        .given(sent := Sent(results=[], withheld=NOTHING_WITHHELD, postscript=SOME_NEWS,
                            notice=NO_NOTICE)) \
        .when(lambda: told_next(sent, nothing_asked=SOME_REMARK)) \
        .then(the_answer_was([Ask(text=SOME_REMARK + SOME_NEWS)]))


@pytest.mark.unit
def test_a_turn_that_asked_for_nothing_is_told_the_remark_then_the_notice() -> None:
    # The notice no more rides on the remark than on a result: Argus's words
    # about the turn, after what the turn is told.
    Scenario() \
        .given(sent := Sent(results=[], withheld=NOTHING_WITHHELD, postscript=SOME_NEWS,
                            notice=SOME_NOTICE)) \
        .when(lambda: told_next(sent, nothing_asked=SOME_REMARK)) \
        .then(the_answer_was([Ask(text=SOME_REMARK + SOME_NEWS), Notice(text=SOME_NOTICE)]))
