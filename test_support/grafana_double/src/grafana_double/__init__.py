"""A stand-in for the part of Grafana that Argus asks about an alert rule: the
rule's definition, its group, where it stands, and the dashboard its panel is on.

`Rule` is one rule as Grafana holds it, and `serving` the app that answers for
the rules it is handed. The rules are the case's own, so two servers share
nothing and there is no `/double-control/*` seam. In every stack Grafana's routes
are the Target Service's own stand-in's, never this.
"""

from grafana_double.rules import (
    FIRING,
    GT,
    GTE,
    HEALTHY,
    INACTIVE,
    LT,
    LTE,
    NO_DATA,
    Instance,
    Rule,
    Threshold,
)
from grafana_double.server import serving

__all__ = [
    "FIRING",
    "GT",
    "GTE",
    "HEALTHY",
    "INACTIVE",
    "Instance",
    "LT",
    "LTE",
    "NO_DATA",
    "Rule",
    "Threshold",
    "serving"
]
