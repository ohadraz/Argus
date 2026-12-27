"""Text read out of Slack's spelling, and put into it.

The spellings are Slack's own, most of them from docs.slack.dev, "Formatting message
text": what it delivers a mention, a link, a moment and the three characters it keeps
for itself as. A row that says so is in none of its words there, and is read in case it
arrives. They are written out here rather than taken from the adapter, whose reading
of them is what is asked about.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from chat_platform.slack_text import as_plain_text, escaped


@pytest.mark.unit
def test_a_whole_message_reads_as_the_person_wrote_it() -> None:
    Scenario() \
        .given(delivered := "<@U0DANA|dana>, latency &gt; 2s, see <https://grafana.invalid/d/1"
                            "?a=1&amp;b=2|the dashboard>") \
        .when(lambda: as_plain_text(delivered)) \
        .then(the_answer_was(
            "@dana, latency > 2s, see the dashboard (https://grafana.invalid/d/1?a=1&b=2)"
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("delivered", "plain"), [
    # Only in an example, on the page of the `message` event.
    pytest.param("<@U0DANA|dana>", "@dana", id="a-person-by-name"),
    pytest.param("<@U0DANA>", "@U0DANA", id="a-person-by-id-alone"),
    pytest.param("<@W0DANA>", "@W0DANA", id="a-person-of-an-enterprise"),
    pytest.param("<#C0OPS|ops>", "#ops", id="a-channel-by-name"),
    pytest.param("<#C0OPS>", "#C0OPS", id="a-channel-by-id-alone"),
    # Not documented.
    pytest.param("<#C0OPS|>", "#C0OPS", id="a-channel-with-its-name-left-empty"),
    # Not documented.
    pytest.param("<!subteam^S0ONCALL|@oncall>", "@oncall", id="a-group-by-name"),
    pytest.param("<!subteam^S0ONCALL>", "@S0ONCALL", id="a-group-by-id-alone"),
    pytest.param("<!here>", "@here", id="everybody-active"),
    pytest.param("<!channel>", "@channel", id="everybody-in-the-channel"),
    pytest.param("<!everyone>", "@everyone", id="everybody"),
    # Not documented.
    pytest.param("<!here|@here>", "@here", id="everybody-active-with-words")
])
def test_whoever_is_called_on_is_said_by_name(delivered: str, plain: str) -> None:
    Scenario() \
        .given(delivered) \
        .when(lambda: as_plain_text(delivered)) \
        .then(the_answer_was(plain))


@pytest.mark.unit
@pytest.mark.parametrize(("delivered", "plain"), [
    pytest.param("<https://a.invalid/x|the runbook>", "the runbook (https://a.invalid/x)",
                 id="under-words-of-its-own"),
    pytest.param("<https://a.invalid/x>", "https://a.invalid/x", id="an-address-alone"),
    pytest.param("<https://a.invalid/x|https://a.invalid/x>", "https://a.invalid/x",
                 id="under-the-address-itself"),
    # Neither is documented: typed with no scheme, which Slack adds, so the words are
    # what the person typed.
    pytest.param("<http://a.invalid|a.invalid>", "a.invalid", id="typed-with-no-scheme"),
    pytest.param("<mailto:dana@a.invalid|dana@a.invalid>", "dana@a.invalid",
                 id="an-email-address")
])
def test_a_link_is_its_words_and_its_address_and_neither_twice(delivered: str,
                                                               plain: str) -> None:
    Scenario() \
        .given(delivered) \
        .when(lambda: as_plain_text(delivered)) \
        .then(the_answer_was(plain))


@pytest.mark.unit
@pytest.mark.parametrize(("delivered", "plain"), [
    pytest.param("<!date^1392734382^{date} at {time}|February 18th, 2014>",
                 "February 18th, 2014", id="leading-nowhere"),
    pytest.param("<!date^1392734382^{date}^https://a.invalid/x|February 18th, 2014>",
                 "February 18th, 2014 (https://a.invalid/x)", id="leading-somewhere")
])
def test_a_moment_is_said_in_its_words_for_a_reader_who_cannot_draw_it(delivered: str,
                                                                       plain: str) -> None:
    Scenario() \
        .given(delivered) \
        .when(lambda: as_plain_text(delivered)) \
        .then(the_answer_was(plain))


@pytest.mark.unit
@pytest.mark.parametrize("delivered", [
    pytest.param("<!some-new-word|some words>", id="a-word-of-slacks-not-known"),
    pytest.param("<!date^1392734382^{date}>", id="a-moment-with-no-words"),
    pytest.param("<!subteam>", id="a-group-with-no-id"),
    pytest.param("<@>", id="nobody"),
    pytest.param("no reference, *some emphasis* and :tada:", id="nothing-to-read-out")
])
def test_what_is_in_none_of_these_shapes_is_left_as_it_came(delivered: str) -> None:
    # Dropped or guessed at, a person's words would be lost with nothing to show for it.
    Scenario() \
        .given(delivered) \
        .when(lambda: as_plain_text(delivered)) \
        .then(the_answer_was(delivered))


@pytest.mark.unit
@pytest.mark.parametrize("typed", [
    pytest.param("p99 > 2s & errors < 1%", id="the-three-characters"),
    # Read out in the wrong order, each of these comes back as something else.
    pytest.param("the page prints &lt;b&gt; and &amp;", id="entities-a-person-typed"),
    pytest.param("<@U0DANA> is how Slack spells it", id="a-reference-a-person-typed")
])
def test_what_was_put_into_slacks_spelling_reads_back_the_same(typed: str) -> None:
    Scenario() \
        .given(typed) \
        .when(lambda: as_plain_text(escaped(typed))) \
        .then(the_answer_was(typed))


@pytest.mark.unit
def test_what_argus_says_is_escaped_once() -> None:
    Scenario() \
        .when(lambda: escaped("a & b < c > d")) \
        .then(the_answer_was("a &amp; b &lt; c &gt; d"))
