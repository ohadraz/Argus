"""What is said of Code-Fix's work: the fix it attempted, and what came of it."""

from __future__ import annotations

from typing import assert_never

from fix_contract import FixOutcome
from incident_events import FixAttempted

from narration.lines import Said
from narration.voices import CODEFIX


def said_of_fix_attempted(event: FixAttempted) -> Said:
    who = CODEFIX
    emphasis, text = _what_came_of_looking_at_the_code(event)

    return Said(who=who, text=text, emphasis=emphasis)


def _what_came_of_looking_at_the_code(event: FixAttempted) -> tuple[str, str]:
    """What Code-Fix found, and the one word on the line worth marking.

    Three sentences rather than one with the outcome appended, because the
    three are read by different people for different reasons: a proposal sends
    somebody to a pull request, a verdict on the code closes the question, and
    a refusal is a thing to go and repair. The marked word follows the same
    logic - the address where there is one, the reason where there is not, and
    nothing at all where the finding is the whole line.
    """
    match event.outcome:
        case FixOutcome.PROPOSED:
            # The URL rather than the number: a number identifies a pull
            # request to the API that issued it and to nobody reading this.
            where = event.pull_request.url if event.pull_request else ""
            return where, f"Proposed a fix as a draft pull request - {where}"
        case FixOutcome.NOT_WARRANTED:
            return "", "Read the code and found no code-level fix to make"
        case FixOutcome.NOT_POSSIBLE:
            return event.detail, f"Could not propose a fix - {event.detail}"
        case FixOutcome.NOT_ANSWERED:
            # Said as what it is: the looking stopped, not the question. A
            # reader who took this for "there is nothing to fix" would close an
            # incident on code nobody finished reading.
            #
            # Which bound ran out comes from the detail rather than the
            # sentence. It used to say "turns", which was the only way to run
            # out until the answer itself could be too large to write - and a
            # fix that overflowed the model's whole output ceiling reported as
            # having run out of turns would send somebody to widen a budget
            # that was never the problem.
            return "", f"Stopped before proposing a fix - {event.detail}"
        case FixOutcome.DECLINED:
            # Neither an outage nor a verdict. Said plainly so that nobody
            # goes looking for something to repair: the model was asked and
            # said no, and the same question would be declined again. A
            # refusal comes with no reason, so there is usually none to add.
            declined = "The model declined to propose a fix"
            return "", f"{declined} - {event.detail}" if event.detail else declined
        case FixOutcome.NOT_OPENED:
            # Neither a proposal nor a verdict: a fix was written and none of it
            # kept, and what else it needs is the reason. Said as not kept: "did not
            # open it" read as a draft waiting somewhere, and two write-ups asked for
            # it to be opened.
            return "", f"Wrote a fix and kept none of it - {event.detail}"
        case FixOutcome.NO_REPOSITORY:
            # Nothing broke and no code was read. The detail is the service's name,
            # and it is marked because it is what somebody has to declare.
            return event.detail, ("Did not look for a code fix - Argus was given no repository "
                                  f"for {event.detail}")
        case unreachable:
            assert_never(unreachable)
