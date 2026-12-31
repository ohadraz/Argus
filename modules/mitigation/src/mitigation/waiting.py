"""What the verification wait is handed: what it watches, and what it watches it with
(spec §7.3).

`trying.py` builds both and `watching.py` waits by them, so they are neither's: each is
named by the two modules, and `watching.py` is imported by the other.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from anomaly import AnomalyThresholds
from core import Now, Sleep
from core.still_wanted import StillWanted
from incident_events import Publisher
from investigation_contract import EstablishedOnset
from mitigation_contract import RestartService

from mitigation.actions import Action
from mitigation.arriving import HasArrived
from mitigation.settings import MitigationSettings
from mitigation.tier_ports import MetricsFetcher, RuleReader

__all__ = ["IncidentWaitedOn", "Watched", "WatchingWith"]


@dataclass(frozen=True, kw_only=True)
class IncidentWaitedOn:
    """What the verification wait knows of the incident whose change it waits
    on, whoever made the change.

    Nothing here is defaulted: `None` is an answer about the incident, so it is
    said by whoever knows the incident and never by leaving a field out.

    `service` is the one the incident is on, whose metrics the change is judged by.
    Never read off the action: a dependency restarted for this incident is judged by
    whether this service came back.

    `still_wanted` is the walk's question already bound to the incident, and is
    how the wait hears that somebody stopped the walk.

    `onset` is the minute the *alert* stated, and is `None` for every incident
    whose onset was measured. It answers whether the incident's own minutes were
    ever published: one whose minutes were not is judged by whether readings
    come back rather than by whether a level does.

    `incident_began` is the minute the investigation dated the incident from and
    how that minute is known - not to be confused with `onset`. The recovery is
    measured from the calm before it and dated after it, and how it is known says
    whether a level moved in this incident at all.
    A recovery found by re-reading where the incident began from the window
    being polled can be the end of an earlier episode of a service that flaps,
    which would date this incident's end before its start.

    `rule` is the alert rule that paged, for an alert about a series: the action
    is judged by whether it stops firing. `None` leaves it to the judgement it
    has without a rule - the levels, the readings returning, or the action's own
    receipt - which is what a finding and an alert naming no rule get.
    """

    incident_id: str
    service: str
    still_wanted: StillWanted
    onset: datetime | None
    incident_began: EstablishedOnset | None
    rule: str | None


@dataclass(frozen=True, kw_only=True)
class Watched:
    """One change being watched: the action that made it, the moment it is dated from and
    the incident it was made for.

    `acted_from` is when the action's claim was written, which on a resumed walk is long
    before the watch began.
    """

    action: Action
    acted_from: datetime
    waiting_on: IncidentWaitedOn

    @property
    def a_dependency_was_restarted(self) -> bool:
        """Whether the change was a restart of another service than the one watched, whose
        own process it leaves as it was - and which its minutes say nothing about."""
        return (isinstance(self.action, RestartService)
                and self.action.service != self.waiting_on.service)


@dataclass(frozen=True, kw_only=True)
class WatchingWith:
    """What a change is watched with: how the service and its rule are read, how its
    arrival is known, where the wait is narrated, and what it is judged and timed by.

    `has_arrived` is the one chosen for this action; the rest is the Mitigator's, the same
    for every incident. The two reads are bound to no service and no rule: which to ask
    for is the incident's (`Watched.waiting_on`).

    `reporting_lag_minutes` is how long after a minute ends the metrics source reports it.
    """

    fetch_metrics: MetricsFetcher
    read_rule: RuleReader
    has_arrived: HasArrived
    publisher: Publisher
    settings: MitigationSettings
    reporting_lag_minutes: int
    thresholds: AnomalyThresholds
    now: Now
    sleep: Sleep
