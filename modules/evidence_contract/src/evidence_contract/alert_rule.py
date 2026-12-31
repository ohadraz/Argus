"""Where the alert rule that paged stands."""
from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final, Self

from pydantic import BaseModel, Field, model_validator

from evidence_contract.measure import Measure
from evidence_contract.metrics import SeriesQuery
from evidence_contract.unit import Unit


class ServiceUnderRule(StrEnum):
    """What a rule says of one service it watches.

    `NORMAL` is the service measured, and found normal. `NORMAL_FOR_WANT_OF_DATA`
    is the rule finding no data for it, under a rule that calls no data normal:
    the same for a service that came back and for one that stopped reporting.
    `NOT_NORMAL` is anything short of the rule having stopped firing for that
    service: a rule whose condition holds but has not yet held long enough to
    fire says it too. `NOT_MEASURED` is a rule that says nothing of the service,
    which is none of the others: read as normal it would confirm whatever was
    just done, and read as not normal it would undo it.
    """

    NORMAL = "normal"
    NORMAL_FOR_WANT_OF_DATA = "normal-for-want-of-data"
    NOT_NORMAL = "not-normal"
    NOT_MEASURED = "not-measured"


# What a rule says of a service it no longer fires for.
_NOT_FIRING: Final = frozenset({ServiceUnderRule.NORMAL,
                                ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA})


class AlertRuleStanding(BaseModel):
    """What an alert rule says of one service, as of an evaluation that can be
    dated, and how the rule reads that service.

    A contract rather than one module's value, because the parties naming it
    span modules: the read tier reads it off whatever evaluates the rules, the
    read client carries it across the wire, Mitigation judges an action on a
    series alert by it, and the postmortem reads how long the rule waits and
    what series it watches. It names no vendor - the rule's identity is whatever
    the alert carried, and which monitoring stack answers for it is the read
    tier's to know.

    `service_is` is of the one service the standing was asked for: one rule can
    watch several, and still fires for one of them after another came back.
    `unmeasured_because` is why nothing was measured of it, in words for a person,
    and empty where something was. `evaluated_at` is when the rule was last
    evaluated, because an evaluation that came before an action says nothing about
    the action. What it says of the service may have been measured earlier still, by
    as much as `held_over_for_seconds`.

    Everything else is the rule's definition, and is said whatever the rule says
    of the service.

    The five durations are how the rule reads its service. Three of them say
    how long a recovery takes to show in it: the rule looks back over
    `range_seconds`, is evaluated every `interval_seconds`, and goes on firing for
    `keep_firing_for_seconds` after its condition stops holding. A rule that is
    a check rather than a query over a range looks back over nothing. The fourth,
    `pending_seconds`, is how long its condition has to hold before it fires -
    part of the time from an onset to its alert, and none at all for a rule that
    fires as soon as its condition holds. The fifth, `held_over_for_seconds`, is how
    long the rule may go on saying of a service what it last measured, once the
    service is gone from what it reads: nothing in the standing tells such an answer
    from a fresh one. It is none where the service is dropped at the first evaluation
    without it, and where whoever answers does not say.

    `series_query` is the query of the series the rule's condition is evaluated
    over - what the series is, where the alert's words say only when it pages -
    and `None` where no one series could be followed to.

    `series_unit` is the unit that series is in, and `None` where nothing said
    one: unknown, never guessed, since a level said in the wrong unit is wrong
    by its scale.

    `series_measures` is what that series measures, and `None` where there is no
    series to say it of. `Measure.ERROR_RATE` is the very query the error rate is
    read by: then what the rule watched is a figure every reader is already given,
    and saying both says it twice. `Measure.LATENCY` is the same for the queries a
    latency is read by: then what the rule watched is how long requests took.

    Two parties answer for it, which is why it is composed rather than read:
    whatever evaluates the rules says where the rule stands and which series it
    watches, and the unit its dashboard shows that series in; whatever reads the
    metrics says what the series measures, and the unit its metric's name
    carries where the dashboard shows none.
    """

    rule: str
    service_is: ServiceUnderRule
    unmeasured_because: str = ""
    evaluated_at: datetime
    range_seconds: int = Field(ge=0)
    interval_seconds: int = Field(ge=0)
    keep_firing_for_seconds: int = Field(ge=0)
    pending_seconds: int = Field(ge=0)
    held_over_for_seconds: int = Field(default=0, ge=0)
    series_query: SeriesQuery | None = None
    series_unit: Unit | None = None
    series_measures: Measure | None = None

    @model_validator(mode="after")
    def _only_what_was_not_measured_says_why(self) -> Self:
        if (self.service_is is ServiceUnderRule.NOT_MEASURED) != bool(self.unmeasured_because):
            raise ValueError(
                f"a service that is [{self.service_is}] under a rule cannot be unmeasured "
                f"because [{self.unmeasured_because}]"
            )

        return self

    @property
    def has_stopped_firing(self) -> bool:
        """Whether the rule no longer fires for the service. A rule that finds no data for
        it, and calls that normal, has: one counting failures finds none once they stop."""
        return self.service_is in _NOT_FIRING

    def when_it_would_have_resolved(self, since: datetime,
                                    reporting_lag_minutes: int) -> datetime:
        """The moment past which the rule still firing is an answer, for a service that was
        well again `since` then.

        What was wrong has left the rule's range once the range has passed, and the next
        evaluation sees that. Where the service left what the rule reads instead, the rule
        may say it is firing for as long as it holds such an answer over, so the longer of
        the two is waited for. A rule that keeps firing for a while after its condition
        clears says so that much later, and in whole evaluations: it stops at one. The
        source's lag is added for the reason a deadline on the metrics adds it: the minutes
        the rule reads arrive `reporting_lag_minutes` late from a source that reports them
        once they end.

        The sum is then carried to the rule's next evaluation after it, because the rule
        evaluates on its own ticks and not on the service's: a change arriving a tenth of a
        second after a minute turned is first judged a whole interval after its range has
        passed, and a deadline ending a tenth of a second after that evaluation left one
        look to read it, which read the evaluation before - and a revert that had worked
        was put back.

        Every term but the lag is the rule's own; the lag is the one setting, and the
        levels' deadline adds the same one.
        """
        interval = timedelta(seconds=self.interval_seconds)
        held_over_for = timedelta(seconds=self.held_over_for_seconds)
        keeps_firing_for = timedelta(seconds=self.keep_firing_for_seconds)
        out_of_its_range = since + timedelta(seconds=self.range_seconds,
                                             minutes=reporting_lag_minutes)

        # A rule with no interval has no evaluations to count in, and no next one to carry
        # the wait to.
        if not interval:
            return out_of_its_range + held_over_for + keeps_firing_for

        evaluations_it_keeps_firing_through = -(-keeps_firing_for // interval)
        unrounded = (
            out_of_its_range
            + max(interval, held_over_for)
            + evaluations_it_keeps_firing_through * interval
        )

        return self.evaluated_at + ((unrounded - self.evaluated_at) // interval + 1) * interval
