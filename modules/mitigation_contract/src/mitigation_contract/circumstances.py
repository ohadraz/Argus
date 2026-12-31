from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from evidence_contract import (
    ChangeEvent,
    DeploymentChanges,
    RecordedFlagChange,
    RecordedPlacement,
    ServiceDependency,
)


@dataclass(frozen=True)
class Circumstances:
    """Everything a round established that an action can be worked out from,
    apart from the candidate the action would answer.

    One value rather than a parameter each, because what a strategy needs grows
    with the modes it answers: each new kind of evidence was one more parameter
    on every strategy, on the lookup and on the walk's four callers, read by one
    strategy and named by all of them. Here it is one more field.

    The candidate stays outside because it is the one thing that varies within a
    round - the walk asks what each of several candidates would be answered with,
    and the rest is the same for all of them.

    `service` is the alert's, because an action addressed to a service is
    addressed to the one the incident is about; a candidate's subject is never
    an address - where it names a flag or a revision it is only compared against
    the record, and otherwise it describes the fault.

    `stale_entry_keys` is the one field that is an address rather than an
    account of what happened. A cache key belongs to whoever wrote the cache, so
    nothing in Argus composes one - the evidence that named it carries it here
    as a value, never through a model's conclusion.

    `flag_changes` and `deployments` are what the provider and the platform
    recorded over the round's window. `None` is a history nobody could read and
    never an empty one, which says that nothing changed: a strategy that needs a
    history refuses where it is `None`, and the rest are not stopped by it.

    A contract rather than Mitigation's own type, because the walk builds it and
    a shape kept inside the agent is one the Orchestrator installs an agent to
    name.
    """

    service: str
    flag_changes: Sequence[RecordedFlagChange] | None
    # Empty by default, because every mode but one is answered without them -
    # and an alert that mentions no cache says nothing about entries, rather
    # than claiming none is stale.
    stale_entry_keys: Sequence[str] = ()
    # Empty by default for the same reason: few modes read them. `None` where
    # nobody could read them.
    deployments: Sequence[ChangeEvent] | None = ()
    # Where the alerting service's pods were running, as the round recorded it
    # against its onset. `None` where it was not read or could not be, and never
    # an empty placement in its place: that would claim the service runs on no
    # pod, and a strategy deciding from it would find no replica that moved.
    placement: RecordedPlacement | None = None
    # What each deployment the investigation looked into changed, by its
    # revision, as the read tier said it. Empty by default for the reason
    # `deployments` is: one mode reads it, to find the deploy that changed a
    # file its candidate blamed.
    deployment_changes: Mapping[str, DeploymentChanges] = field(default_factory=dict)
    # The minute the incident is dated from: a change that came after its end
    # (`the_end_of_the_onset`) did not begin it. `None` where the round had no
    # minute, and no change read is ruled out by when it came.
    onset: datetime | None = None
    # Whether the service published none of the incident's minutes, so that `onset` is the
    # first minute nothing was heard in. A series read less often than every minute goes
    # quiet before what ended it, so a flag that changed only since may have begun this.
    readings_stop_at_the_onset: bool = False
    # What the register says the service calls, which a dependency at fault is addressed
    # from. Empty by default: one mode reads it. Empty too where nobody could read the
    # register, since either way no name can be vouched for.
    dependencies: Sequence[ServiceDependency] = ()
