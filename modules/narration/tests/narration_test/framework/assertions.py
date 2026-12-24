"""Assertions more than one of narration's suites makes."""

from __future__ import annotations

from argus_testkit import Assertion
from narration.lines import NarrationLine


def ends_with(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if not said.endswith(expected):
            raise AssertionError(f"Expected a sentence ending [{expected}], got [{said}].")

        return True

    return assertion


def no_line_mentions(absent: str) -> Assertion[list[NarrationLine]]:
    """No line says this, which is what a wrong word looks like here.

    The pin and the scale-out both end with a deployment at a size Argus chose,
    so the way this goes wrong is not a missing line but a line borrowing the
    other action's verb - which reads perfectly and says the wrong thing about
    which action owns the replica count.
    """
    def assertion(narration: list[NarrationLine]) -> bool:
        said = [line for line in narration if absent in "".join(line.text)]

        if said:
            raise AssertionError(
                f"Expected no line to say [{absent}], and {len(said)} does: "
                f"{[line.text for line in said]}."
            )

        return True

    return assertion


def the_only(narration: list[NarrationLine]) -> NarrationLine:
    """The single line one event becomes.

    Every event shapes into exactly one line, and an assertion that indexed
    `[0]` inline would be quietly checking that too, in the one place a reader
    is not looking.
    """
    if len(narration) != 1:
        raise AssertionError(f"Expected one line, got {len(narration)}.")

    return narration[0]


def the_only_line_mentions(expected: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if expected not in line.text:
            raise AssertionError(f"Expected [{expected}] in [{line.text}].")

        return True

    return assertion


def the_only_line_names_the_minute(expected: str) -> Assertion[list[NarrationLine]]:
    """The minute a line is about, carried as a value rather than as a link.

    The account's job stops here: a page turns this into an anchor at the
    minute's own row, and a channel with no table reads the sentence alone.
    """
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.names_minute != expected:
            raise AssertionError(
                f"Expected it about [{expected}], it is about [{line.names_minute}]."
            )

        return True

    return assertion


def the_only_line_marks(expected: str) -> Assertion[list[NarrationLine]]:
    """The word the page sets apart, and the sentence still reading as one.

    Both together, because the three strings are a split rather than a rewrite:
    a marked word that did not come out of the text would be the page inventing
    emphasis.
    """
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.emphasis != expected:
            raise AssertionError(f"Expected [{expected}] marked, got [{line.emphasis}].")

        rejoined = f"{line.before_emphasis}{line.emphasis}{line.after_emphasis}"

        if rejoined != line.text:
            raise AssertionError(
                f"Expected the three parts to rejoin as [{line.text}], got [{rejoined}]."
            )

        return True

    return assertion


def the_lines_are_credited_to(expected: list[str]) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        credited = [line.who for line in narration]

        if credited != expected:
            raise AssertionError(f"Expected {expected} credited, got {credited}.")

        return True

    return assertion


def the_only_line_does_not_mention(unwanted: str) -> Assertion[list[NarrationLine]]:
    """The ordinary restart, and the clause it must not acquire.

    A line saying an action was taken on a dependency is only worth anything if
    the line about the service that alerted does not say it too - said of every
    restart, the clause stops distinguishing anything and becomes noise on the
    one account a responder reads under pressure.
    """
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if unwanted in line.text:
            raise AssertionError(f"Expected no [{unwanted}] in [{line.text}].")

        return True

    return assertion


def the_only_line_names_the_incident(expected: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.names_incident != expected:
            raise AssertionError(
                f"Expected the line to name incident [{expected}], got "
                f"[{line.names_incident}]."
            )

        return True

    return assertion


def the_only_line_reads(expected: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.text != expected:
            raise AssertionError(f"Expected the line to read [{expected}], got [{line.text}].")

        return True

    return assertion


def the_only_line_says(*wanted: str) -> Assertion[list[NarrationLine]]:
    """The one line mentions each of these, wherever it puts them.

    Substrings rather than a whole sentence, because what is held is which facts
    a reader is given and not the prose around them: a test pinning the wording
    fails on every rewording and passes a sentence that quietly dropped a fact.
    """
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)
        missing = [one for one in wanted if one not in line.text]

        if missing:
            raise AssertionError(
                f"Expected the line to say {missing}, and it said [{line.text}]."
            )

        return True

    return assertion


def the_only_line_does_not_say(*unwanted: str) -> Assertion[list[NarrationLine]]:
    """The pair to the assertion above, for the lines that are as much about what
    they leave out.

    Its own helper rather than a flag on that one, because the two are different
    claims and a case usually makes both: what the line has to tell a reader, and
    what it must not tell them that is false.
    """
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)
        present = [one for one in unwanted if one in line.text]

        if present:
            raise AssertionError(
                f"Expected the line not to say {present}, and it said "
                f"[{line.text}]."
            )

        return True

    return assertion
