"""What is wrong with an overview, said in words the model can act on.

The postmortem's figure rules, run by the same code, and the synopsis's own:
the figures the record holds that the overview has to name, nothing in braces
but one figure's name, and Argus said by name rather than as "we". Each fault
comes back under the rule that found it, so a fault is sent back once per rule.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of
from executive_synopsis.synopsis_checking import overview_faults

# The figures' names as the synopsis knows them: the overview has to name the
# duration, the loss and the response's cost wherever the record holds them.
DURATION = "duration"
CUSTOMER_LOSS = "customer_loss"
RESPONDERS = "responders"
ENGINEER_MINUTES = "engineer_minutes"
RESPONDER_COST = "responder_cost"

SOME_FIGURES = {DURATION: "7m 12s", CUSTOMER_LOSS: "1,840.01 USD",
                RESPONDERS: "3", ENGINEER_MINUTES: "14 min", RESPONDER_COST: "31.50 USD"}
# The same figures as prose says them, which is what goes in: the duration ending
# in its unit, and the engineers' minutes in what they count, after theirs.
SOME_FIGURES_SAID = {**SOME_FIGURES, DURATION: "7 minutes 12 seconds",
                     ENGINEER_MINUTES: "14 minutes (from the page until it was closed)"}

AN_OVERVIEW_NAMING_ALL = (
    f"Checkout failed for {{{DURATION}}} after a flag change, costing the shop "
    f"{{{CUSTOMER_LOSS}}} in takings; {{{RESPONDERS}}} engineers responded, at "
    f"{{{RESPONDER_COST}}}. Argus turned the flag off and opened a draft fix for review."
)

# How a fault offers what a postmortem may write and an overview may not: a
# working of two figures, and a size said in words.
A_WORKING_OFFERED = "a working"
A_SIZE_IN_WORDS_OFFERED = "no number in it"
# What an overview is told to do with a size it has no figure for.
LEAVE_IT_OUT = "size out"


@pytest.mark.unit
def test_an_overview_naming_what_it_must_and_writing_no_figure_is_kept() -> None:
    Scenario() \
        .when(
            lambda: overview_faults(AN_OVERVIEW_NAMING_ALL, SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_exactly([])
        )


@pytest.mark.unit
def test_a_figure_the_overview_writes_itself_is_refused_by_the_postmortems_rule() -> None:
    some_number = 7

    Scenario() \
        .when(
            lambda: overview_faults(
                AN_OVERVIEW_NAMING_ALL.replace(
                    f"for {_named(DURATION)}",
                    f"for {_named(DURATION)}, {some_number} minutes,"),
                SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_quoting("numbers_in_digits", f"[{some_number}]")
        )


@pytest.mark.unit
@pytest.mark.parametrize("rule, sentence", [
    ("numbers_in_digits", "It failed for 7 minutes."),
    ("figures_spelled_out", "It lost one thousand two hundred dollars."),
    ("figures_said_in_a_word", "Errors tripled."),
    ("figures_nobody_gave", "Requests failed at {peak}."),
    ("braces_around_no_name", f"Takings fell by {{{CUSTOMER_LOSS} / {DURATION}}}.")
], ids=["in-digits", "spelled-out", "in-a-word", "a-name-nobody-gave", "a-working"])
def test_no_fault_on_a_figure_offers_what_the_ask_forbids(rule: str, sentence: str) -> None:
    # Told it might name a working, a model would name what the next check
    # refuses; told it might say "several minutes", it would write what its own
    # ask bars, and nothing would send that back.
    Scenario() \
        .when(
            lambda: overview_faults(f"{AN_OVERVIEW_NAMING_ALL} {sentence}", SOME_FIGURES,
                                    said=SOME_FIGURES_SAID)
        ) \
        .then(
            all_of(
                _refused_by_quoting(rule, LEAVE_IT_OUT),
                _never_saying(A_WORKING_OFFERED),
                _never_saying(A_SIZE_IN_WORDS_OFFERED)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("in_braces", [
    f"{{{CUSTOMER_LOSS} / {DURATION}}}",
    f"{{{DURATION} + {DURATION}}}",
    f"{{{DURATION} * {RESPONDERS}}}",
    f"{{({CUSTOMER_LOSS} + {RESPONDER_COST}) / {DURATION}}}",
    f"{{{CUSTOMER_LOSS} + {RESPONDER_COST} + {ENGINEER_MINUTES}}}",
    f"{{ {DURATION} }}",
    f"{{{DURATION}:minutes}}",
    f"{{{DURATION} in minutes}}",
    f"{{{{{DURATION}}}}}",
    f"{{{DURATION}}}}}",
    "{the time it lasted}",
    "{}"
], ids=["a-working", "a-working-of-two-spans", "an-operation-nobody-works-out",
        "a-working-in-brackets", "a-working-of-three", "a-name-in-spaces", "a-name-and-a-format",
        "a-name-and-words", "braces-doubled", "a-brace-beside-a-name", "words", "nothing"])
def test_anything_in_braces_but_one_figure_s_name_is_refused(in_braces: str) -> None:
    # Nothing can be written in for any of them, so each would go out as the model
    # wrote it: "takings fell by {customer_loss / duration}".
    Scenario() \
        .when(
            lambda: overview_faults(f"{AN_OVERVIEW_NAMING_ALL} It came to {in_braces}.",
                                    SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_quoting("braces_around_no_name", f"[{in_braces}]")
        )


@pytest.mark.unit
@pytest.mark.parametrize("half_in_braces", [f"{{{RESPONDERS}", f"{RESPONDERS}}}"],
                         ids=["never-closed", "never-opened"])
def test_a_brace_without_its_other_is_refused_with_the_word_beside_it(
        half_in_braces: str) -> None:
    Scenario() \
        .when(
            lambda: overview_faults(
                f"All {half_in_braces} went home. {AN_OVERVIEW_NAMING_ALL}",
                SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_quoting("braces_around_no_name", f"[{half_in_braces}]")
        )


@pytest.mark.unit
def test_a_required_figure_named_only_in_a_working_is_refused_as_unnamed_too() -> None:
    # Both at once: told of the working alone, a model takes it out, and its last
    # attempt is given up for the name that went with it.
    a_working_of_it = f"{{{DURATION} / {RESPONDERS}}}"

    Scenario() \
        .when(
            lambda: overview_faults(
                AN_OVERVIEW_NAMING_ALL.replace(_named(DURATION), a_working_of_it),
                SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_exactly(["braces_around_no_name", "figures_left_unnamed"])
        )


@pytest.mark.unit
@pytest.mark.parametrize("misread", [
    f"{{{DURATION}}} hours",
    f"{{{ENGINEER_MINUTES}}} hours"
], ids=["a-figure-ending-in-its-unit", "a-figure-ending-in-what-it-counts"])
def test_another_unit_said_after_a_figure_is_refused(misread: str) -> None:
    # Written in, "{duration} hours" reads "7 minutes 12 seconds hours".
    Scenario() \
        .when(
            lambda: overview_faults(f"{AN_OVERVIEW_NAMING_ALL} It took {misread}.",
                                    SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_quoting("units_against_their_figures", f"[{misread}]")
        )


@pytest.mark.unit
@pytest.mark.parametrize("said_after", [
    f"{{{DURATION}}} seconds",
    f"{{{ENGINEER_MINUTES}}} minutes",
    f"{{{RESPONDERS}}} people",
    f"{{{CUSTOMER_LOSS}}} in takings"
], ids=["its-own-unit-again", "its-own-unit-after-what-it-counts", "what-it-counts",
        "a-word-of-the-sentence"])
def test_a_word_after_a_figure_that_misreads_nothing_is_not_refused(said_after: str) -> None:
    Scenario() \
        .when(
            lambda: overview_faults(f"{AN_OVERVIEW_NAMING_ALL} It came to {said_after}.",
                                    SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_exactly([])
        )


@pytest.mark.unit
def test_a_required_figure_left_unnamed_is_refused() -> None:
    # Asked to write it, a summary once left out how long the incident ran.
    Scenario() \
        .when(
            lambda: overview_faults(AN_OVERVIEW_NAMING_ALL.replace(f" for {_named(DURATION)}", ""),
                                    SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_quoting("figures_left_unnamed", f"[{_named(DURATION)}]")
        )


@pytest.mark.unit
def test_a_figure_the_record_lacks_is_not_required() -> None:
    # A disproven alarm has no loss and no duration to name.
    some_figures_of_a_false_alarm = {RESPONDERS: "1", RESPONDER_COST: "4.10 USD"}

    Scenario() \
        .when(
            lambda: overview_faults(f"The alarm was false; {_named(RESPONDERS)} engineers "
                                    f"looked, at {_named(RESPONDER_COST)}.",
                                    some_figures_of_a_false_alarm,
                                    said=some_figures_of_a_false_alarm)
        ) \
        .then(
            _refused_by_exactly([])
        )


@pytest.mark.unit
def test_a_name_no_figure_has_is_refused() -> None:
    some_name_no_figure_has = _named("peak")

    Scenario() \
        .when(
            lambda: overview_faults(
                f"{AN_OVERVIEW_NAMING_ALL} Requests failed at {some_name_no_figure_has}.",
                SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_quoting("figures_nobody_gave", f"[{some_name_no_figure_has}]")
        )


@pytest.mark.unit
def test_an_empty_overview_is_refused() -> None:
    Scenario() \
        .when(
            lambda: overview_faults("  ", {}, said={})
        ) \
        .then(
            _refused_by_quoting("an_empty_overview", "empty")
        )


@pytest.mark.unit
@pytest.mark.parametrize("sentence_around, word", [
    (f"WORD estimate the shop lost {{{CUSTOMER_LOSS}}}.", "We"),
    (f"The shop lost {{{CUSTOMER_LOSS}}}, WORD estimate.", "we"),
    ("WORD've confirmed the change worked.", "We"),
    (f"WORD estimate is {{{CUSTOMER_LOSS}}}.", "Our"),
    (f"The flag cost WORD {{{CUSTOMER_LOSS}}}.", "us")
], ids=["we-opening", "we", "we-contracted", "our", "us"])
def test_an_overview_speaking_as_we_is_refused(sentence_around: str, word: str) -> None:
    # Argus is the system that responded; "we" credits a team with what it
    # did, or speaks for a company that said nothing.
    sentence = sentence_around.replace("WORD", word)

    Scenario() \
        .when(
            lambda: overview_faults(f"{AN_OVERVIEW_NAMING_ALL} {sentence}", SOME_FIGURES,
                                    said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_quoting("speaking_as_we", f"[{word}]")
        )


@pytest.mark.unit
@pytest.mark.parametrize("sentence", [
    "Argus used a flag to stop it.",
    "The loss is in US dollars.",
    "Users were affected, as were their sessions."
], ids=["argus-and-used", "us-dollars", "users"])
def test_a_word_merely_containing_we_or_us_is_not_refused(sentence: str) -> None:
    Scenario() \
        .when(
            lambda: overview_faults(f"{AN_OVERVIEW_NAMING_ALL} {sentence}", SOME_FIGURES,
                                    said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_exactly([])
        )


@pytest.mark.unit
@pytest.mark.parametrize("sentence", [
    'Dana Kuki resolved it, saying "rolled the flag back by hand, we\'re fine".',
    "Dana Kuki resolved it, saying “rolled the flag back by hand, we’re fine”."
], ids=["straight-quotes", "curly-quotes"])
def test_we_inside_a_person_s_quoted_words_is_not_refused(sentence: str) -> None:
    # The Resolution list quotes the person who ended it; their "we" is
    # theirs, not Argus speaking as one.
    Scenario() \
        .when(
            lambda: overview_faults(f"{AN_OVERVIEW_NAMING_ALL} {sentence}", SOME_FIGURES,
                                    said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_exactly([])
        )


@pytest.mark.unit
def test_we_outside_the_quoted_words_is_still_refused() -> None:
    some_word_as_we = "We"

    Scenario() \
        .when(
            lambda: overview_faults(
                f'{AN_OVERVIEW_NAMING_ALL} {some_word_as_we} heard Dana say "all good".',
                SOME_FIGURES, said=SOME_FIGURES_SAID)
        ) \
        .then(
            _refused_by_quoting("speaking_as_we", f"[{some_word_as_we}]")
        )


def _named(figure: str) -> str:
    """A figure's name as an overview writes it, braces and all."""
    return f"{{{figure}}}"


def _refused_by_quoting(rule: str, quoted: str) -> Assertion[dict[str, list[str]]]:
    def assertion(faults: dict[str, list[str]]) -> bool:
        if list(faults) != [rule] or not any(quoted in fault for fault in faults[rule]):
            raise AssertionError(
                f"Expected only the rule [{rule}] to refuse it, quoting {quoted}, "
                f"got {faults}.")

        return True

    return assertion


def _refused_by_exactly(rules: list[str]) -> Assertion[dict[str, list[str]]]:
    def assertion(faults: dict[str, list[str]]) -> bool:
        if sorted(faults) != sorted(rules):
            raise AssertionError(f"Expected the rules {rules} to refuse it, got {faults}.")

        return True

    return assertion


def _never_saying(words: str) -> Assertion[dict[str, list[str]]]:
    def assertion(faults: dict[str, list[str]]) -> bool:
        saying = [fault for found in faults.values() for fault in found if words in fault]
        if saying:
            raise AssertionError(f"Expected no fault to say [{words}], got {saying}.")

        return True

    return assertion
