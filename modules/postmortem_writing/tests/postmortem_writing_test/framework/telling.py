"""What the model is told, and what it is never told.

The suites of the brief share these: `test_prompting` reads the whole of it, as
the model is handed it, and each section's own suite the lines that section
adds. A sentence is told or it is not whichever of the two is read, so one
assertion reads both.
"""

from __future__ import annotations

from agent_runtime import Ask, ToolResults, Transcript
from argus_testkit import Assertion

# What the model was told: the conversation handed to it, or the lines one
# section of the brief adds to it. A list and no other sequence: a string is one
# of its own letters, and read letter by letter it says no phrase at all, so
# every assertion that something is not said would pass over it.
Told = Transcript | list[str]

# What the suites hold to be said in one place and never in another: one
# spelling, so a phrase reworded fails the case that wants it said.
#
# What metrics nobody could read are said to be - which metrics that were read
# never are.
WHAT_AN_UNREAD_METRIC_IS_CALLED = "could not be read"

# What the paging rule's series is said to measure where no rise in the errors
# was measured.
THE_SERIES_AS_THE_HARM = "harm"

# What the model is told the latency it is handed is, and how the harm it is
# asked to report points at it.
REQUESTS_TOOK_LONGER = "Requests took longer"

HOW_MUCH_LONGER_REQUESTS_TOOK = "how much longer requests took"


def what_was_said(told: Told) -> str:
    said: list[str] = []

    for entry in told:
        if isinstance(entry, str):
            said.append(entry)
        elif isinstance(entry, Ask):
            said.append(entry.text)
        elif isinstance(entry, ToolResults):
            said.extend(result.content for result in entry.results)

    return "\n".join(said)


def says(*expected: str) -> Assertion[Told]:
    """Everything Argus put in front of the model, in whichever shape.

    An ask and a tool result are different entries and the same act: the model
    is being told something. Which one carries it is asserted separately, by
    the tests about the shape of the second attempt.
    """
    def assertion(told: Told) -> bool:
        said = what_was_said(told)

        missing = [wanted for wanted in expected if wanted not in said]
        if missing:
            raise AssertionError(
                f"Expected the model to be told {missing}, and it was not: {said}")

        return True

    return assertion


def says_on_one_line(*expected: str) -> Assertion[Told]:
    """Every part of one fact, together on a line of what the model was told.

    For a fact made of parts - a change and its label, a series and its name -
    where each part said somewhere is not the fact said at all.
    """
    def assertion(told: Told) -> bool:
        said = what_was_said(told)

        if not any(all(wanted in line for wanted in expected) for line in said.splitlines()):
            raise AssertionError(
                f"Expected one line to tell the model {list(expected)}, and none did: {said}")

        return True

    return assertion


def says_once(expected: str) -> Assertion[Told]:
    def assertion(told: Told) -> bool:
        said = what_was_said(told)
        times = said.count(expected)

        if times != 1:
            raise AssertionError(
                f"Expected the model to be told [{expected}] once, and it was told "
                f"it {times} times: {said}")

        return True

    return assertion


def does_not_say(unwanted: str) -> Assertion[Told]:
    def assertion(told: Told) -> bool:
        said = what_was_said(told)

        if unwanted in said:
            raise AssertionError(
                f"Expected the model not to be told [{unwanted}], and it was: {said}")

        return True

    return assertion


def lowered(line: str) -> str:
    """A line as it goes on mid-sentence: its opening lowered, the rest as written."""
    return line[:1].lower() + line[1:]
