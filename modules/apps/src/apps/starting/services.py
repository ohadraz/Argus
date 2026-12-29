"""Several services declared, refused where a source a process holds takes them for
one."""

from __future__ import annotations

from target_repository import DECLARED_IN, RepositorySettings


def each_service_read_alone(settings: RepositorySettings, *mixed_by: str | None) -> None:
    """Refuses to start where this deployment declares several services and a source
    takes them for one.

    `mixed_by` is what each source's own settings say of it: why it tells no services
    apart, or `None` where it does. Raises `ValueError` naming the services and every
    reason. Checked where the process starts, by every root that holds such a source:
    past it, an incident on one service would be judged on another's log, answered by a
    change to another's flag and priced by both services' takings, each in the shape of
    a right answer.
    """
    declared = [entry.service for entry in settings.target_repositories]
    reasons = [reason for reason in mixed_by if reason is not None]

    if len(declared) > 1 and reasons:
        raise ValueError(
            f"{DECLARED_IN} declares several services "
            f"({', '.join(f'[{service}]' for service in declared)}), and what is read or "
            f"changed for one would be for all of them: {'; '.join(reasons)}. Declare one "
            "service, or reach each through a source that tells them apart."
        )
