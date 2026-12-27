"""How the alerting platform says it could not answer."""

from __future__ import annotations


class AlertRuleUnreadable(Exception):
    """The platform would not say how the rule reads, or where it stands.

    Raised rather than answered as normal, because "normal" is the answer that
    confirms whatever was just done. A rule that was read and says nothing of a
    service is no failure: that is `ServiceUnderRule.NOT_MEASURED`.
    """
