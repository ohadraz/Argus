"""The repository of the shop, as this deployment declares it.

For the cross-module suites, which all put their incidents on the shop: the
branch a fix is cut from, the name a call to the code host carries and the
directories an index is built of are read from the one declaration every process
of the stack reads, so a case cannot be arranging one repository while Argus
reads another.
"""

from __future__ import annotations

from typing import Final

from target_repository import RepositorySettings, TargetRepository, the_repository_holding

# The shop, by the name its alerts and its deployments call it.
THE_SHOP: Final = "io-shop"


def the_shops_repository() -> TargetRepository:
    """The repository that holds the shop. Read when it is asked for rather than
    at import, so that a suite collected where nothing is configured is still
    collected."""
    return the_repository_holding(THE_SHOP, RepositorySettings().of)
