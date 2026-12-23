"""Whether anybody still wants an incident worked on - the one thing that stops
a loop from outside it.

In the kernel rather than beside the loop that asks it. The investigator and
Code-Fix ask it between turns, and the Mitigator before any change to the world
and while it watches one take; none of them may know another, and the
Mitigator asks a model nothing, so it installs no agent runtime to ask this.
"""

from __future__ import annotations

from typing import Protocol


class StillWanted(Protocol):
    """Asked between turns and before any change to the world; a loop that hears
    "no" stops where it is and says it stopped.

    Already bound to its incident, and so asked with nothing, because the agent
    asking must not know which incident it is working on or who decides: the
    walk binds both.
    """

    def __call__(self) -> bool: ...


def wanted_throughout() -> bool:
    """The answer for a loop nobody can stop - a script, the eval, a test about
    something else - which runs to its own bounds as it always did."""
    return True
