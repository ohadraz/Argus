"""What each process was told of what they share, compared where one starts that asks the
others.

Each process reads the environment for itself, so one fact two of them act on - how wide
a window is, which services there are, how each is deployed - is told to each apart. Where
they share one file of settings the two agree; where each has its variables set apart,
nothing else would say that they do not.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Collection, Mapping

from core import DeclaredSettings

logger = logging.getLogger(__name__)


def what_a_process_was_told(*settings: DeclaredSettings) -> dict[str, str]:
    """Every value `settings` hold, each by the variable it is configured in and spelled
    as JSON, defaults included: two releases can hold two.

    A setting that is a list is spelled in one order whatever order its entries were
    declared in, since nothing goes by that order. A secret is not said.
    """
    return {name.upper(): _spelled(value)
            for held in settings
            for name, value in held.model_dump(mode="json").items()}


def told_the_same(said: Mapping[str, Mapping[str, str]]) -> None:
    """Refuses to start where two processes were told differently of one fact.

    `said` is what each process was told, by what a reader calls it. A fact that one of
    them was told of alone is compared with nothing. Raises `ValueError` naming every
    fact that differs, with who was told what. Past the start, a service's state would be
    read under one name and rolled back under another, or a window be cut that whoever
    asked takes for whole.
    """
    facts = sorted({fact for told in said.values() for fact in told})
    differing = [fact for fact in facts
                 if len({told[fact] for told in said.values() if fact in told}) > 1]

    if differing:
        raise ValueError(
            "The processes of this deployment were told differently of what they share: "
            + "; ".join(f"{fact} is {_who_was_told_what(fact, said)}" for fact in differing)
            + ". Set each alike for every process."
        )


def warn_where_memory_is_filled_with_another_model(searched_with: str,
                                                   filled_with: Collection[str]) -> None:
    """Says once on the log that memory is searched with a model nothing was filed under.

    `filled_with` is every model incidents were delivered under. None at all is a
    deployment that has remembered nothing yet, and is said nothing of. Never refused:
    just after the model is changed everywhere, the deliverer has still to file every
    incident again, and until it has, this is how it looks.
    """
    if filled_with and searched_with not in filled_with:
        logger.warning(
            "memory is searched with a model that nothing was filed under",
            extra={"searched_with": searched_with, "filed_under": sorted(filled_with)}
        )


def _spelled(value: object) -> str:
    if isinstance(value, list):
        return f"[{', '.join(sorted(_spelled(each) for each in value))}]"

    return json.dumps(value, sort_keys=True)


def _who_was_told_what(fact: str, said: Mapping[str, Mapping[str, str]]) -> str:
    return " and ".join(f"{told[fact]} to {process}"
                        for process, told in said.items() if fact in told)
