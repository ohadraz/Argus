"""The alerting platform, as the read tier asks it about a rule.

Named for the role - whatever evaluates the rules that page - and answered by
one adapter named for the vendor. What crosses is Argus's own values: a rule's
evaluation and the series it watches, never a route, a field or a unit id.

What the series measures is not asked here. The series is a query in the
metrics source's language, and only the metrics source's adapter reads one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from evidence_contract import RuleSeries, ServiceUnderRule, Unit
from pydantic import BaseModel, ConfigDict, Field


class RuleEvaluation(BaseModel):
    """What an alert rule says of one service and how it reads it, as the platform
    evaluating the rule keeps them: the platform's part of `AlertRuleStanding`.

    `service_is`, `unmeasured_because`, `evaluated_at` and the five durations mean
    what they mean on the standing. `series` is the one series the rule's condition
    is evaluated over, and `None` where no one series could be followed to. `series_unit` is
    the unit the platform shows that series in, and `None` where it shows none
    Argus can say - not that the series has no unit, which is the metrics
    source's to say next.
    """

    model_config = ConfigDict(frozen=True)

    rule: str
    service_is: ServiceUnderRule
    unmeasured_because: str = ""
    evaluated_at: datetime
    range_seconds: int = Field(ge=0)
    interval_seconds: int = Field(ge=0)
    keep_firing_for_seconds: int = Field(ge=0)
    pending_seconds: int = Field(ge=0)
    held_over_for_seconds: int = Field(ge=0)
    series: RuleSeries | None = None
    series_unit: Unit | None = None


class AlertingPlatform(Protocol):
    """The platform that evaluates the rules that page, for the two questions
    the read tier asks it."""

    def evaluation_of(self, rule: str, /, *, service: str) -> RuleEvaluation:
        """What `rule` says of `service` now, and how it reads it.

        A rule that watches several services answers for this one alone. One whose
        last evaluation measured nothing, or nothing of this service, answers
        `NOT_MEASURED` with why, and the rest of its evaluation as ever: how the
        rule reads is asked for after the incident too, when nothing may be left
        of the service under it.

        What it says may be left from an evaluation before the service went missing,
        by as much as `held_over_for_seconds`.

        Raises `AlertRuleUnreadable` for a rule that could not be read, rather than
        answering normal: "normal" is the answer that confirms whatever was just
        done.
        """
        ...

    def series_of(self, rule: str, /) -> RuleSeries | None:
        """The series `rule` is evaluated over and which way it is worse, or
        `None` where that cannot be said for certain - the platform not
        answering included: the series is a sixth signal a window can do
        without."""
        ...
