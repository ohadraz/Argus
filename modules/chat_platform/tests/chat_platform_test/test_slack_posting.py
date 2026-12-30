"""What Argus says in Slack, in Slack's own markup, and the one request whose
arguments matter more than its outcome.

Most of posting is asserted through the real SDK against the double, in
`test_port.py`, `test_posting.py` and `test_when_slack_says_no.py`. Two
things cannot be. A line's markup is a pure function of
the line, and needs no workspace to say what it comes out as. And a rewrite
takes a message's blocks away by naming an empty list, where leaving them out
would have the same outcome only because the text is given too - Slack's rule,
which the double keeps, so nothing the double holds afterwards tells the two
apart. Only the arguments do, which is why the client is stood in for here.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from http.client import IncompleteRead
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from chat_platform import Line, Link, Posted
from chat_platform.slack_posting import as_slack_says_it, post_message, update_message
from slack_sdk import WebClient

SOME_AGENT = "Mitigator"
SOME_CHANNEL = "C-war-room"
SOME_MESSAGE = "1760000300.000400"

DONT_CARE_TEXT = "dont care"
SOME_COMMIT = ("https://github.invalid/acme/shop/commit/"
               "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2")


@pytest.mark.unit
def test_a_line_is_said_by_the_agent_saying_it() -> None:
    some_line = Line(who=SOME_AGENT, text="Rolled io-shop back to the previous release")

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: Rolled io-shop back to the previous release"))


@pytest.mark.unit
def test_the_emphasised_word_is_marked_where_the_line_splits_it() -> None:
    # The word is in the sentence twice. Marked by searching for it, the first
    # would be - and that is not the one the line set apart.
    some_line = Line(who=SOME_AGENT,
                     text="The flag that turned checkout off is now off",
                     before_emphasis="The flag that turned checkout off is now ",
                     emphasis="off")

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: The flag that turned checkout off is now *off*"))


@pytest.mark.unit
def test_a_link_goes_on_a_line_of_its_own_under_the_sentence() -> None:
    some_url = "http://argus.example/incidents/some-incident"
    some_label = "The incident in Argus"
    some_line = Line(who=SOME_AGENT, text="Escalated to a person",
                     link=Link(url=some_url, label=some_label))

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: Escalated to a person\n<{some_url}|{some_label}>"))


@pytest.mark.unit
def test_an_aside_is_a_paragraph_of_its_own_between_the_sentence_and_its_link() -> None:
    # In the text rather than in a block of its own: a section block holds
    # 3,000 characters, and what Code-Fix says of the code runs longer
    # (docs.slack.dev, "Section block"). Above the link, which reads as where
    # to go once the line is done with.
    some_url = "http://argus.example/incidents/some-incident"
    some_label = "The incident in Argus"
    some_line = Line(who=SOME_AGENT, text="Read the code and found no code-level fix to make",
                     aside="scrape.yaml would have to name http-metrics",
                     link=Link(url=some_url, label=some_label))

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: Read the code and found no code-level fix to make"
                       f"\n\nscrape.yaml would have to name http-metrics"
                       f"\n<{some_url}|{some_label}>"))


@pytest.mark.unit
def test_an_aside_is_said_as_text() -> None:
    # A model's words, like the line's own: & < > are Slack's markup.
    some_line = Line(who=SOME_AGENT, text="Read the code and found no code-level fix to make",
                     aside="error rate > 5% & <rising>")

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: Read the code and found no code-level fix to make"
                       f"\n\nerror rate &gt; 5% &amp; &lt;rising&gt;"))


@pytest.mark.unit
def test_an_aside_written_in_markdown_is_said_in_slack_s_own_markup() -> None:
    # What Code-Fix says of the code is Markdown, being a pull request's body,
    # and Slack's bold is one star and its italic an underscore (docs.slack.dev,
    # "Formatting text for app surfaces").
    some_line = Line(who=SOME_AGENT, text="Read the code and found no code-level fix to make",
                     aside="**Not caused here.**\n- Reverted *the* flag & <waited>")

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: Read the code and found no code-level fix to make"
                       f"\n\n*Not caused here.*\n- Reverted _the_ flag &amp; &lt;waited&gt;"))


@pytest.mark.unit
def test_a_word_the_line_leads_somewhere_is_linked_where_it_is_said() -> None:
    # A revision's link belongs to the word naming it, not to the line.
    some_line = Line(who=SOME_AGENT, text="Rolled io-shop back off revision 26f1d7e",
                     links={"26f1d7e": SOME_COMMIT})

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: Rolled io-shop back off revision <{SOME_COMMIT}|26f1d7e>"))


@pytest.mark.unit
def test_a_word_the_line_leads_somewhere_is_linked_in_whichever_part_says_it() -> None:
    some_line = Line(who=SOME_AGENT,
                     text="Moving on to 26f1d7e made every page slow",
                     before_emphasis="Moving on to ",
                     emphasis="26f1d7e made every page slow",
                     links={"26f1d7e": SOME_COMMIT})

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: Moving on to "
                       f"*<{SOME_COMMIT}|26f1d7e> made every page slow*"))


@pytest.mark.unit
def test_a_linked_word_inside_another_is_not_linked() -> None:
    # Matched whole, as a name is.
    some_line = Line(who=SOME_AGENT, text="26f1d7e9 is not 26f1d7e",
                     links={"26f1d7e": SOME_COMMIT})

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: 26f1d7e9 is not <{SOME_COMMIT}|26f1d7e>"))


@pytest.mark.unit
def test_a_linked_word_inside_code_is_not_linked() -> None:
    # Slack draws nothing inside code but the code (docs.slack.dev, "Formatting
    # text for app surfaces"), so a link written there is printed as its
    # markup. The same word outside the code still opens.
    some_line = Line(who=SOME_AGENT, text="`git revert 26f1d7e` undoes 26f1d7e",
                     links={"26f1d7e": SOME_COMMIT})

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: `git revert 26f1d7e` undoes <{SOME_COMMIT}|26f1d7e>"))


@pytest.mark.unit
def test_what_slack_reads_as_markup_is_said_as_text() -> None:
    # Slack reads &, < and > as its own markup; a model's "error rate > 5%" is
    # neither a tag nor the start of a link (docs.slack.dev, "Formatting text
    # for app surfaces"). Escaped before any link is written in, or the link
    # would be escaped too.
    some_line = Line(who=SOME_AGENT, text="26f1d7e: error rate > 5% & <rising>",
                     links={"26f1d7e": SOME_COMMIT})

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: <{SOME_COMMIT}|26f1d7e>: "
                       f"error rate &gt; 5% &amp; &lt;rising&gt;"))


@pytest.mark.unit
def test_an_emphasis_written_in_markdown_is_said_in_slack_s_own_markup() -> None:
    # Slack's bold is one star and its italic an underscore (docs.slack.dev,
    # "Formatting text for app surfaces"), so Markdown's two and one are
    # rewritten - and the whole is not set apart, being a whole answer rather
    # than a word.
    some_answer = "**Investigation (14:15)**\n- Reverted *the* flag & <waited>"
    some_line = Line(who=SOME_AGENT, text=some_answer, emphasis=some_answer,
                     emphasis_is_markdown=True)

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: *Investigation (14:15)*\n"
                       f"- Reverted _the_ flag &amp; &lt;waited&gt;"))


@pytest.mark.unit
def test_an_item_of_a_list_that_opens_on_a_star_is_said_with_a_dash() -> None:
    # Slack draws no list, and its star is bold's: left there, each item would open on
    # a mark that means something else.
    some_answer = "The steps:\n* Read *the* metrics.\n- Reverted the flag."
    some_line = Line(who=SOME_AGENT, text=some_answer, emphasis=some_answer,
                     emphasis_is_markdown=True)

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: The steps:\n- Read _the_ metrics.\n"
                       f"- Reverted the flag."))


@pytest.mark.unit
@pytest.mark.parametrize(("markdown", "said"), [
    ("Ran `SELECT count(*), sum(*)` twice", "Ran `SELECT count(*), sum(*)` twice"),
    ("Its list:\n```\n* kuki `*buki*`\n```\n* done",
     "Its list:\n```\n* kuki `*buki*`\n```\n- done"),
    ("**The script: `kuki(*)`.** Not *run*.", "*The script: `kuki(*)`.* Not _run_."),
    ("`kuki`* see the note", "`kuki`* see the note"),
    ("One stray ` here:\n* and *there*", "One stray ` here:\n- and _there_")
], ids=["between-backticks", "a-fenced-block", "inside-bold", "a-star-right-after-code",
        "a-backtick-nothing-closes"])
def test_code_a_model_quotes_is_said_as_it_was_written(markdown: str, said: str) -> None:
    # A person reads it in the thread as the code there is.
    some_line = Line(who=SOME_AGENT, text=markdown, emphasis=markdown, emphasis_is_markdown=True)

    Scenario() \
        .when(lambda: as_slack_says_it(some_line)) \
        .then(_it_says(f"{SOME_AGENT}: {said}"))


@pytest.mark.unit
def test_a_message_is_posted_without_previews_of_what_it_links() -> None:
    # Slack previews every link it is posted by default. A commit named
    # mid-sentence would bring a card into the war room on every line, and
    # previewing the postmortem's link has Slack fetch an internal page.
    slack = _a_client()

    Scenario() \
        .when(lambda: post_message(SOME_CHANNEL, DONT_CARE_TEXT,
                                   thread_ts=None, blocks=None, slack=slack)) \
        .then(_it_was_posted_without_previews(slack))


@pytest.mark.unit
def test_a_rewrite_takes_every_block_away_by_naming_none() -> None:
    # What a rewrite is for is taking a button away. Said with an empty list,
    # so it does not rest on the SDK dropping a `None` and on Slack then
    # clearing blocks because the text was given.
    slack = _a_client()

    Scenario() \
        .when(lambda: update_message(SOME_CHANNEL, SOME_MESSAGE, DONT_CARE_TEXT, slack=slack)) \
        .then(_it_was_rewritten_with_no_blocks(slack))


@pytest.mark.unit
@pytest.mark.parametrize("write", [
    pytest.param(lambda slack: post_message(SOME_CHANNEL, DONT_CARE_TEXT, thread_ts=None,
                                            blocks=None, slack=slack), id="a post"),
    pytest.param(lambda slack: update_message(SOME_CHANNEL, SOME_MESSAGE, DONT_CARE_TEXT,
                                              slack=slack), id="a rewrite")
])
@pytest.mark.parametrize("failure", [
    pytest.param(OSError("connection refused"), id="never reached"),
    pytest.param(IncompleteRead(b"some of an answer"), id="an answer cut short")
])
def test_a_write_slack_gave_no_answer_to_is_survived_and_worth_another_go(
        caplog: pytest.LogCaptureFixture, write: Callable[[WebClient], Posted],
        failure: Exception) -> None:
    # No answer to read, which says nothing about the message - so it is worth
    # sending on a later pass. An answer cut short is no `OSError`, and let
    # through it would be a fault of whichever process was talking.
    slack = _a_client(failing_with=failure)

    Scenario() \
        .when(lambda: write(slack)) \
        .then(all_of(
            _it_answered(Posted(None, refusal=str(failure), worth_another_go=True)),
            one_record_was_logged(caplog, "chat_platform.slack_posting", logging.WARNING,
                                  "slack could not be reached",
                                  values={"channel": SOME_CHANNEL}, failure=type(failure))
        ))


def _a_client(failing_with: Exception | None = None) -> Any:
    """A Slack client whose post and rewrite answer with the message's id, or
    each fail."""
    slack = create_autospec(WebClient, instance=True)
    slack.chat_postMessage.return_value = {"ts": SOME_MESSAGE}
    slack.chat_update.return_value = {"ts": SOME_MESSAGE}
    slack.chat_postMessage.side_effect = failing_with
    slack.chat_update.side_effect = failing_with

    return slack


def _it_says(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if said != expected:
            raise AssertionError(f"Expected the line said as [{expected!r}], got [{said!r}].")

        return True

    return assertion


def _it_was_posted_without_previews(slack: Any) -> Assertion[object]:
    def assertion(_: object) -> bool:
        asked = [(call.kwargs.get("unfurl_links", "<absent>"),
                  call.kwargs.get("unfurl_media", "<absent>"))
                 for call in slack.chat_postMessage.call_args_list]

        if asked != [(False, False)]:
            raise AssertionError(
                f"Expected one post asking for no previews of its links or media, got {asked}."
            )

        return True

    return assertion


def _it_was_rewritten_with_no_blocks(slack: Any) -> Assertion[object]:
    def assertion(_: object) -> bool:
        named = [call.kwargs.get("blocks", "<absent>")
                 for call in slack.chat_update.call_args_list]

        if named != [[]]:
            raise AssertionError(
                f"Expected one rewrite naming an empty list of blocks, got {named}."
            )

        return True

    return assertion


def _it_answered(expected: Posted) -> Assertion[Posted]:
    def assertion(answered: Posted) -> bool:
        if answered != expected:
            raise AssertionError(f"Expected {expected!r}, got {answered!r}.")

        return True

    return assertion
