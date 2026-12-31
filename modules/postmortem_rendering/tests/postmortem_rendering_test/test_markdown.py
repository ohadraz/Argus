"""A model's Markdown, read once for whoever shows it: the runs its marks set apart,
and what opens an item of a list. What each role looks like is each destination's.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from postmortem_rendering.lines import Role, Run
from postmortem_rendering.markdown import runs_of_markdown, the_item_in


@pytest.mark.unit
@pytest.mark.parametrize(("markdown", "runs"), [
    ("Reverted **the flag** *quickly* with `kuki`.",
     (Run(text="Reverted "), Run(text="the flag", role=Role.STRONG), Run(text=" "),
      Run(text="quickly", role=Role.EMPHASIS), Run(text=" with "),
      Run(text="kuki", role=Role.CODE), Run(text="."))),
    ("**The script: `kuki.py`. Not run.**",
     (Run(text="The script: ", role=Role.STRONG), Run(text="kuki.py", role=Role.CODE),
      Run(text=". Not run.", role=Role.STRONG))),
    ("*so **very** slow*",
     (Run(text="so ", role=Role.EMPHASIS), Run(text="very", role=Role.STRONG),
      Run(text=" slow", role=Role.EMPHASIS))),
    ("***both***", (Run(text="both", role=Role.STRONG),)),
    ("**one\nstress**", (Run(text="one\nstress", role=Role.STRONG),)),
    ("(**kuki**)", (Run(text="("), Run(text="kuki", role=Role.STRONG), Run(text=")"))),
    ("**kuki**.", (Run(text="kuki", role=Role.STRONG), Run(text="."))),
    ("**kuki()** returned", (Run(text="kuki()", role=Role.STRONG), Run(text=" returned"))),
    ("f(**kwargs) is **slow**", (Run(text="f(**kwargs) is "), Run(text="slow", role=Role.STRONG)))
], ids=["each-of-them", "code-inside-bold", "bold-inside-italics", "bold-and-italic-at-once",
        "bold-over-two-lines", "bold-in-brackets", "bold-before-a-stop", "bold-up-to-a-bracket",
        "bold-after-code"])
def test_what_is_marked_is_a_run_of_its_own_without_its_marks(
        markdown: str, runs: tuple[Run, ...]) -> None:
    Scenario() \
        .given(markdown) \
        .when(lambda: runs_of_markdown(markdown)) \
        .then(the_answer_was(runs))


@pytest.mark.unit
@pytest.mark.parametrize("words", [
    "It costs 2 * 3 * 4",
    "It costs 2 ** 3 ** 4",
    "**never closed",
    "*never closed\non its line*",
    "f(**kwargs) and g(**kwargs)",
    "f(*args) and g(*args)"
], ids=["a-sum", "a-power", "nothing-closes-it", "italics-over-two-lines", "keywords-in-two-calls",
        "arguments-in-two-calls"])
def test_an_asterisk_that_sets_nothing_apart_stays_in_the_words(words: str) -> None:
    Scenario() \
        .given(words) \
        .when(lambda: runs_of_markdown(words)) \
        .then(the_answer_was((Run(text=words),)))


@pytest.mark.unit
def test_a_heading_and_a_link_stay_the_text_they_were_written_as() -> None:
    # A model is asked for neither.
    Scenario() \
        .given(words := "# no heading, and [no link](https://example.invalid)") \
        .when(lambda: runs_of_markdown(words)) \
        .then(the_answer_was((Run(text=words),)))


@pytest.mark.unit
def test_what_is_between_backticks_is_code_whatever_it_holds() -> None:
    Scenario() \
        .given(some_code := "log(*lines*2) ** kuki**") \
        .when(lambda: runs_of_markdown(f"`{some_code}`")) \
        .then(the_answer_was((Run(text=some_code, role=Role.CODE),)))


@pytest.mark.unit
@pytest.mark.parametrize(("line", "item"), [
    ("- kuki", "kuki"),
    ("* kuki", "kuki"),
    ("*kuki* buki", None),
    ("kuki - buki", None)
], ids=["after-a-dash", "after-a-star", "a-stress-at-the-start", "a-dash-inside"])
def test_an_item_of_a_list_opens_on_a_dash_or_a_star(line: str, item: str | None) -> None:
    Scenario() \
        .given(line) \
        .when(lambda: the_item_in(line)) \
        .then(the_answer_was(item))
