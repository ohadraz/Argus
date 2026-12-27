"""What an alerting platform holds before anybody asks it anything.

The seed both adapters in the port's suite are built from: the double reads it
directly, and the suite's Grafana stand-in serves it in Grafana's own shapes.
Every value is frozen and every collection a tuple, so a seed is the same seed
whoever holds it and however many platforms are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass

from alerting_platform import RuleEvaluation
from evidence_contract import ServiceUnderRule


@dataclass(frozen=True)
class HeldService:
    """What a rule's last evaluation found of one of the services it watches."""

    service: str
    service_is: ServiceUnderRule


@dataclass(frozen=True)
class HeldRule:
    """One rule the platform evaluates: its last evaluation as the platform
    keeps it, whether that evaluation measured anything, and what it found of
    each service.

    `services` is every service the evaluation found something of. A rule that
    holds none does not tell its services apart, and says `evaluation.service_is`
    of whichever is asked about. One that found any normal for want of data calls no
    data normal, and says that of a service it found nothing of.

    `measured` is False for an evaluation whose query failed or found no data -
    one the platform still reports a state for, and which says nothing about
    the service. The rule's definition is read all the same, so its series is
    still there to be followed.

    `evaluation.series_unit` is the unit the rule's panel shows its values in,
    and may be held for a rule with no series: the platform shows a unit for a
    panel whatever the rule's shape, and the port answers one only beside the
    series it is the unit of.
    """

    evaluation: RuleEvaluation
    measured: bool = True
    services: tuple[HeldService, ...] = ()


@dataclass(frozen=True)
class AlertingState:
    """Every rule the platform evaluates."""

    rules: tuple[HeldRule, ...]
