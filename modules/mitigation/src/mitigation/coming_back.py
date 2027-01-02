"""Whether the service of an incident came back before anything was done for it.

Asked before a change is made, by the measure a change is judged by after it: the two
cannot then disagree about what a service that came back looks like.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Final

from anomaly import AnomalyThresholds, find_recovery
from core import Now, utc_now
from core.models import AlarmClaim, Alert
from investigation_contract import EstablishedOnset

from mitigation.tier_ports import MetricsFetcher, RuleReader

logger = logging.getLogger(__name__)

# How far back, in minutes, the newest one may begin and the service still be reporting,
# beside the source's own lag. The minute the read is made in is not over, so it is never
# there to read.
_THE_MINUTE_NOT_OVER: Final = 1
# The one due as the read was made may not have been written yet.
_A_MINUTE_ON_ITS_WAY: Final = 1
# A minute is dated by where it begins, and the read is made some way into one.
_THE_PART_OF_A_MINUTE_GONE: Final = 1


def the_rule_that_judges(alert: Alert) -> str | None:
    """The rule an incident is over by, as the alert names it: the one that paged, where it
    watches a series. `None` where the alert names none, or where what it reports is a
    finding, whose check runs on a schedule of its own."""
    return alert.rule if alert.claim is AlarmClaim.A_SERIES_CONDITION else None


def has_come_back(alert: Alert,
                  onset: EstablishedOnset | None,
                  *,
                  fetch_metrics: MetricsFetcher,
                  read_rule: RuleReader,
                  thresholds: AnomalyThresholds,
                  reporting_lag_minutes: int,
                  now: Now = utc_now) -> bool:
    """Whether the alert's service left the incident that began at `onset`, is still
    reporting, and is normal by the rule that paged, where one judges it.

    `False` wherever that is not known: the metrics did not date the onset, so no level is
    there to come back from, or a read failed. A service still failing is then never left
    alone on the strength of a read nobody made.

    Still reporting, because one that stopped a few clear minutes after it failed has
    gone, and has not come back.
    """
    if onset is None or not onset.how_known.is_from_the_metrics:
        return False

    rule = the_rule_that_judges(alert)

    try:
        buckets = fetch_metrics(service=alert.service, rule=rule)
        oldest_that_will_do = now() - timedelta(
            minutes=(_THE_MINUTE_NOT_OVER + reporting_lag_minutes + _A_MINUTE_ON_ITS_WAY
                     + _THE_PART_OF_A_MINUTE_GONE)
        )

        if (find_recovery(buckets, thresholds, since=onset.minute) is None
                or buckets[-1].bucket_id < oldest_that_will_do):
            return False

        return rule is None or read_rule(rule, service=alert.service).has_stopped_firing
    except Exception:
        logger.warning("whether the service came back could not be read", exc_info=True,
                       extra={"service": alert.service})

        return False
