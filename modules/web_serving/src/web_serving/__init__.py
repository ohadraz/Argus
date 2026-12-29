"""What Argus's two web applications (spec §7.9) are both built on: the pool each holds
while it is up, what a route asks for by its signature, and the alerts each hears.

The pages' application is `web_pages`'s and the one other systems deliver to is
`web_deliveries`'s, each installed by a process of its own. This is apart from both,
so that neither process installs the other's half, and an alert is taken in the one
way whichever it reached.
"""

from web_serving.alerts import alert_sources_of, hear_alerts_from
from web_serving.serving import (
    LONGEST_DELIVERY,
    EndingAtAPersonsWord,
    TheBody,
    UsingConnections,
    connections_of,
    holding_a_pool,
    refuse_a_second,
    tracer_of,
)

__all__ = [
    "LONGEST_DELIVERY",
    "EndingAtAPersonsWord",
    "TheBody",
    "UsingConnections",
    "alert_sources_of",
    "connections_of",
    "hear_alerts_from",
    "holding_a_pool",
    "refuse_a_second",
    "tracer_of"
]
