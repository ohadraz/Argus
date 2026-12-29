"""The services this deployment declares, refused where a source a process holds takes
several for one, or was told of the others and not of one."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from target_repository import DECLARED_IN, RepositorySettings


class WhyNot(Protocol):
    """What a source's own settings say against the services declared, or `None` where
    they have nothing to say. A source that tells services apart by a label, or not at
    all, has no use for the list."""

    def __call__(self, services: Sequence[str], /) -> str | None: ...


def each_service_read_alone(settings: RepositorySettings, *mixed_by: WhyNot) -> None:
    """Refuses to start where this deployment declares several services and a source
    takes them for one.

    `mixed_by` is each source's own settings, asked why it does not tell the services
    declared apart. One service alone is mixed with nothing, so then none is asked.
    Raises `ValueError` naming the services and every reason. Checked where the process
    starts, by every root that holds such a source: past it, an incident on one service
    would be judged on another's log, answered by a change to another's flag and priced
    by both services' takings, each in the shape of a right answer.
    """
    declared = _the_services_declared(settings)

    if len(declared) < 2:
        return

    reasons = _said_by(mixed_by, declared)

    if reasons:
        raise ValueError(
            f"{DECLARED_IN} declares several services "
            f"({', '.join(f'[{service}]' for service in declared)}), and what is read or "
            f"changed for one would be for all of them: {'; '.join(reasons)}. Declare one "
            "service, or reach each through a source that tells them apart."
        )


def no_service_left_out(settings: RepositorySettings, *left_out_by: WhyNot) -> None:
    """Refuses to start where a source is told which services are its, and not of one
    this deployment declares.

    `left_out_by` is each such source's own settings, asked which of the services
    declared it was not told of. However many are declared: the one service of a
    deployment, misspelled in the source's list, is a service whose every question
    there would be refused. Raises `ValueError` naming every one of them. Past the
    start, the first incident on one would be what found out.
    """
    reasons = _said_by(left_out_by, _the_services_declared(settings))

    if reasons:
        raise ValueError(
            f"{DECLARED_IN} declares what a source here was not told of: "
            f"{'; '.join(reasons)}. Name every service in both, by the name its alerts "
            "call it."
        )


def _the_services_declared(settings: RepositorySettings) -> list[str]:
    return [entry.service for entry in settings.target_repositories]


def _said_by(sources: Sequence[WhyNot], services: Sequence[str]) -> list[str]:
    """Every reason `sources` give against `services`, in their order."""
    return [reason for why in sources if (reason := why(services)) is not None]
