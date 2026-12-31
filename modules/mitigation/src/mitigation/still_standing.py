"""Whether a change Argus made is still as Argus left it, asked by a walk that is
about to say what the change did - and what a person is told where it is not."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any, Final

from core import said_in_its_words
from mitigation_contract import ChangeFound, Planned, UndoDescriptor, WriteTierUnreachable

logger = logging.getLogger(__name__)

# Clauses about a change already named, for whoever named it to finish a sentence with.
_IT_HAS_BEEN_CHANGED_SINCE: Final = "it has been changed since"
_NOTHING_SAYS_IT_STILL_STANDS: Final = (
    "nothing can say whether it still stands as it was left"
)


def whether_it_still_stands(
    still_argus_s: Callable[[Planned[Any] | None, UndoDescriptor], ChangeFound],
    planned: Planned[Any] | None,
    descriptor: UndoDescriptor,
    *,
    logged_with: Mapping[str, object]
) -> ChangeFound:
    """What `still_argus_s` answers of the change `descriptor` records, made from
    `planned` - or, where the read itself failed, that nobody can say, in the
    failure's own words, and logged with what the caller knows it by. A lost run
    raises: the incident is another claim's walk. So does a write tier that was not
    there: the change is on its row, and a later try of the run asks again."""
    try:
        return still_argus_s(planned, descriptor)
    except WriteTierUnreachable:
        raise
    except Exception as error:
        logger.warning("whether a change still stands could not be read", exc_info=True,
                       extra=dict(logged_with))

        return ChangeFound(still_argus_s=None, found=said_in_its_words(error))


def why_it_is_a_person_s(found: ChangeFound) -> str | None:
    """Why a change is handed to a person rather than judged, as a clause about it
    that ends with what was found - or `None` where it still stands as Argus left it.

    Somebody's change since and a read that says nothing are the same decision and
    different situations: the service is no longer Argus's change alone to answer
    for, or nobody knows whether it is.
    """
    if found.still_argus_s is True:
        return None

    said = (_IT_HAS_BEEN_CHANGED_SINCE if found.still_argus_s is False
            else _NOTHING_SAYS_IT_STILL_STANDS)

    return said if found.found is None else f"{said}: {found.found}"
