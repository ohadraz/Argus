"""Where a deployment draws the lines a window of minutes is judged by.

Declared here because the lines are this package's - what counts as an incident
starting and as its recovery - and the worker, the one process that judges a
window, installs it. The rules themselves read none of it: the worker's root
builds an `AnomalyThresholds` from these and hands that value to every agent
that measures against it, so there is exactly one.
"""

from __future__ import annotations

from core import DeclaredSettings
from pydantic import Field


class AnomalySettings(DeclaredSettings):
    """How far a minute must depart, for how long, and how far it must fall back."""

    # How far a minute has to sit from the service's own calm baseline before
    # it counts as the incident starting. Measured in the baseline's own
    # spread, not in error-rate points, so one number works for a service that
    # idles at 0.5% errors and one that idles at 8% - an absolute threshold
    # would be wrong for both.
    # Must be positive: at zero every minute counts as anomalous, including
    # the calm ones the baseline is derived from.
    anomaly_deviations_from_baseline: float = Field(default=3.0, gt=0.0)

    # How many consecutive minutes have to stay departed before the first of
    # them counts as the incident starting. An incident is a state, so it
    # holds; a lone departed minute is sampling noise that had already
    # recovered by the next one. Two rather than more because the onset is
    # what every retrieval window is anchored on: a longer requirement buys
    # little against noise and starts missing brief real incidents.
    anomaly_persistence_minutes: int = Field(default=2, ge=1)

    # How far a minute has to have fallen back, as a fraction of the rise the
    # incident made, before Mitigation calls it recovery. Starting an incident
    # and ending one are asked of the same numbers and are not the same
    # question: the onset is the first minute to leave the quiet stretch, and a
    # service that has come down from a third of its requests failing to two in
    # a hundred has visibly recovered while still sitting above that stretch's
    # own noise. Judged there, a correct mitigation is refuted and put back.
    #
    # Below 1 by construction - at 1 this is the departure threshold again, and
    # the failure it exists to prevent returns.
    recovery_fraction_of_the_rise: float = Field(default=0.8, gt=0.0, lt=1.0)
