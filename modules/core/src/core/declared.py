"""What a deployment writes down of each service it watches, one entry for each.

Several modules declare such a list, each on its own settings. What is the same in all
of them is here.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated

from pydantic import StringConstraints

# A name or an address somebody has to have written: never blank, and with no space at
# either end, which would make it another one.
WrittenStr = Annotated[str, StringConstraints(min_length=1, pattern=r"^\S(.*\S)?$")]


def services_left_out(services: Sequence[str], declared: Sequence[str]) -> str | None:
    """Which of `services` a list of the `declared` ones leaves out, each in brackets, or
    `None` where it leaves none out, and where nothing is declared: every service is then
    where the one setting says."""
    left_out = [service for service in services if service not in declared]

    if not declared or not left_out:
        return None

    return ", ".join(f"[{service}]" for service in left_out)
