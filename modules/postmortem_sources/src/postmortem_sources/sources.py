"""The real answers to everything the Postmortem asks of the world (spec §7.6).

One module, and one job: build the `Sources` record a postmortem is written
against, from the ports each provider is reached through. Which vendor answers
each - the payment provider, the rate provider, the HR source, the on-call
platform - is chosen where processes are assembled (`apps`), and each arrives
here already built; this module names none of them.

Each source answers `None` where it could not be read, never zero. A provider
that is down must not become a postmortem reporting that an incident cost
nothing - the document is built to tell the two apart, and can only do so if
what reaches it admits the difference.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from anomaly import AnomalyThresholds
from core import DeclaredSettings
from core.models import ON_CALL_INCIDENT, Lifespan
from evidence_contract import AlertRuleStanding, MetricBucket, MetricsRead, Window
from exchange_rate_source import ExchangeRateSource
from incident_cost import MoneySources, PayBand, PublishedRates, RateTable
from incident_record import (
    incident_names_on,
    incident_names_over,
    incident_reads_over,
    pages_about_an_incident,
)
from oncall_source import (
    OnCallPlatformUnavailable,
    PagedIncident,
    ReportedIncident,
    engagement_with,
)
from pay_band_source import PayBandSource, PayBandSourceUnavailable
from postgres import Connections
from postmortem_writing import EngagedResponder, EngagementAnswer, NotPaged, Sources
from pydantic import Field, field_validator
from revenue_source import RevenueSource, taken_between

from postmortem_sources.rates import todays_rates
from postmortem_sources.rates_cache import rates_cache_on

logger = logging.getLogger(__name__)


class MetricsBetween(Protocol):
    """One service's metrics, minute by minute, over one window.

    Whoever answers may serve less of the window than was asked for, from its start,
    and says in the answer how far it went. `rule` is the alert rule that paged, whose
    own series each minute then carries, or `None` where the alert names none. Raises
    where they could not be read.
    """

    def __call__(self, *, service: str, window: Window,
                 rule: str | None) -> MetricsRead: ...


class RuleAsDefined(Protocol):
    """An alert rule as its own definition reads: how long it waits with its
    condition holding before it fires, and what the series it watches measures of
    `service`.

    Raises where it could not be read.
    """

    def __call__(self, rule: str, /, *, service: str) -> AlertRuleStanding: ...


class OnCallReads(Protocol):
    """The on-call platform, for what a postmortem asks of it: which of its incidents
    are under a key, and one of them as it holds it. Every `OnCallPlatform` is one.

    Both questions raise `OnCallPlatformUnavailable` where it cannot say.
    """

    @property
    def name(self) -> str:
        """The platform's name, which the record files its incidents under."""
        ...

    def incidents_for(self, keys: Iterable[str], /) -> list[PagedIncident]: ...

    def reported_incident(self, platform_incident: str, /) -> ReportedIncident: ...


class CostSettings(DeclaredSettings):
    """What a postmortem's estimate of the loss is stated in, and the working
    year a salary is quoted against.

    Declared here because these sources are the one reader - each is handed on
    inside the money a postmortem is measured with - and the worker, the one
    process that writes a postmortem, installs this package.
    """

    # The currency a postmortem states its loss estimate in, and the base every
    # rate is quoted against. A shop paid in several currencies has no total
    # until one of them is chosen, and choosing is a business decision rather
    # than an arithmetic one - so it is configured, and the document discloses
    # what it converted at to get there. Held lower case, as every currency
    # Argus compares is spelled (`_a_currency_as_argus_spells_one`).
    reporting_currency: str = Field(default="usd")

    # How many hours of work a year a salary is quoted against, which is what
    # turns an annual band into what a minute of it costs. 2080 is the standard
    # full-time year - 40 hours a week, 52 weeks - and it is configuration
    # because it is a fact about an organisation's working norms rather than
    # about this code. The executive synopsis states whatever it is set to, since
    # a figure derived from a divisor is only reproducible with the divisor.
    working_hours_a_year: float = Field(default=2080.0, gt=0.0)

    @field_validator("reporting_currency")
    @classmethod
    def _a_currency_as_argus_spells_one(cls, currency: str) -> str:
        """The reporting currency lower case, as the revenue source's keys,
        the rate table and the pay bands spell theirs. Read as written, a
        deployment that configured "USD" would match none of them: on a day
        the rates could not be read, its own currency's takings would be
        stated as nothing."""
        return currency.lower()


def the_real_sources(settings: CostSettings,
                     connections: Connections,
                     thresholds: AnomalyThresholds,
                     *,
                     metrics_between: MetricsBetween,
                     rule_as_defined: RuleAsDefined,
                     metrics_reporting_lag_minutes: int,
                     oncall: OnCallReads | None,
                     charges: RevenueSource,
                     published: ExchangeRateSource,
                     bands: PayBandSource) -> Sources:
    """Every port answered by the provider this deployment is configured for.

    Each provider arrives already built and bound to its own vendor's settings
    - `charges` the payment provider's listing, `published` the
    rate provider's latest table, `bands` the HR source's - by the process's
    root, which is the one place that names a vendor. What is read off
    `settings` here is Argus's own: the currency it reports in and the working
    year. `metrics_reporting_lag_minutes` is how long after a minute ends the metrics
    source reports it, declared in `evidence_contract.EvidenceWindows` and handed in
    by the root.

    `metrics_between` and `rule_as_defined` are the two reads of the service a
    postmortem needs, and the root says who answers them: a postmortem's metrics
    are one more question asked over the session an investigation has been using
    all along.

    `connections` rather than a connection: two sources reach a table - the
    rates and who responded - and each takes one for the reads and writes it
    makes there. Holding a connection open across the whole document for the
    sake of those would keep it out of the pool for the length of a model call.

    `thresholds` is handed in rather than read off `settings`, because there
    must be exactly one of them. The same value went to the Investigator and to
    Mitigation, and the postmortem dating recovery on lines of its own is how
    it would come to report a recovery at a minute Mitigation had refused to
    confirm on.

    `oncall` is the on-call platform, already built - or `None`, since a
    deployment need not have one. Handed in because which vendor it is, is the
    composition root's to decide, and a source that held the port alone would
    be one no test has to stand a vendor in for.
    """
    return Sources(
        thresholds=thresholds,
        money=MoneySources(
            revenue=lambda service, started_at, ended_at: _the_services_takings(
                service, started_at, ended_at, charges=charges
            ),
            rates=lambda: _todays_rates(connections,
                                        base=settings.reporting_currency,
                                        published=published),
            bands=lambda: _what_a_title_is_worth(read=bands),
            working_hours_a_year=settings.working_hours_a_year,
            reporting_currency=settings.reporting_currency
        ),
        engagement=lambda incident_id: _who_responded(
            incident_id, platform=oncall, connections=connections
        ),
        metrics=lambda service, window, rule: _the_metrics_over(
            service, window, rule, read=metrics_between
        ),
        alert_rule=lambda rule, *, service: _the_alert_rule(
            rule, service=service, read=rule_as_defined
        ),
        metrics_reporting_lag_minutes=metrics_reporting_lag_minutes
    )


def _the_services_takings(service: str,
                          started_at: datetime,
                          ended_at: datetime,
                          *,
                          charges: RevenueSource) -> Mapping[str, Decimal] | None:
    """What the service took over the incident, read from the payment provider.

    A provider that cannot be read or cannot say whose money some of it is - or a
    deployment holding no credential - answers `None` rather than zero. The agent
    already knows what to do with an unanswered question, and "the incident cost
    nothing" is not it.
    """
    takings = taken_between(service, started_at, ended_at, charges=charges)

    return takings.amounts if takings is not None else None


def _todays_rates(connections: Connections,
                  *,
                  base: str,
                  published: ExchangeRateSource) -> RateTable | None:
    """The day's rates, fetched once and held against the day nobody answers.

    A connection is taken for the read of the held rates and another for the
    write of fresh ones, and none is held while the provider is asked: a
    provider slow to answer would otherwise keep one out of the pool for as
    long as it took.
    """
    def held_rates(currency: str) -> PublishedRates | None:
        with connections() as work:
            return rates_cache_on(work).latest_for(currency)

    def hold_rates(rates: PublishedRates) -> None:
        with connections() as work:
            rates_cache_on(work).keep(rates)

    return todays_rates(base, held_rates=held_rates, hold_rates=hold_rates, published=published)


def _who_responded(incident_id: str,
                   *,
                   platform: OnCallReads | None,
                   connections: Connections) -> EngagementAnswer | NotPaged | None:
    """What human attention the incident took, read from the on-call platform.

    Read on the platform's own incident, never on Argus's id: they are two
    incidents opened by one alert. A platform that cannot be read - or a
    deployment with no platform at all - answers `None` rather than zero. An
    incident nobody acknowledged answers zero, and one no platform incident
    is linked to answers `NotPaged`; both are measurements, and different ones.

    The minutes are person-minutes, already summed across the people who
    responded, and the titles say what those people were rather than who. Both
    cross as the source answered them; nothing here reinterprets either.
    """
    if platform is None:
        # Still "could not say": nobody looked. Said as information, because
        # the platform is optional and a deployment without one chose that.
        logger.info("no on-call platform configured")

        return None

    try:
        platform_incidents = _the_pages_of(incident_id, platform, connections)
    except OnCallPlatformUnavailable:
        logger.warning("engagement could not be read", exc_info=True)

        return None

    if not platform_incidents:
        logger.info("no on-call incident linked")

        return NotPaged()

    if len(platform_incidents) > 1:
        # Nothing here can say which page's minutes were spent on this
        # incident, and summing them would count one response twice.
        logger.warning("several on-call incidents match", extra={
            "platform_incidents": platform_incidents
        })

        return None

    engaged = engagement_with(platform_incidents[0], reported=platform.reported_incident)

    if engaged is None:
        # Warned where the reason is known (`engagement_with`).
        return None

    return EngagementAnswer(minutes=engaged.minutes,
                            responders=engaged.responders,
                            titles=engaged.titles,
                            engaged=[EngagedResponder(minutes=responder.minutes,
                                                      job_title=responder.job_title)
                                     for responder in engaged.engaged],
                            shared_with=_the_others_paged_under(platform_incidents[0],
                                                                incident_id, connections))


def _the_others_paged_under(platform_incident: str,
                            incident_id: str,
                            connections: Connections) -> int:
    """How many other Argus incidents the platform's incident is linked to.

    Linked is what the record knows: a person's resolution links every
    incident the page was open for, and engagement links the one it found.
    An incident still to come is not counted - nothing can be - which is why
    the one written last is the one that can say most.
    """
    with connections() as work:
        linked = incident_names_on(work).incidents_known_as(ON_CALL_INCIDENT,
                                                            [platform_incident])

    return len([incident for incident in linked if incident.id != incident_id])


def _the_pages_of(incident_id: str,
                  platform: OnCallReads,
                  connections: Connections) -> list[str]:
    """The platform's incidents this one may be: none, one, or - where nothing
    can tell them apart - several. Which they are is the record's to say
    (`pages_about_an_incident`); what the platform holds under a key is read
    from it here."""
    def pages_under(keys: Sequence[str], /) -> Mapping[str, Lifespan]:
        return {paged.id: paged.lifespan for paged in platform.incidents_for(keys)}

    return pages_about_an_incident(incident_names_over(connections),
                                   incident_reads_over(connections),
                                   incident_id,
                                   platform=platform.name,
                                   pages_under=pages_under)


def _what_a_title_is_worth(*, read: PayBandSource) -> Mapping[str, PayBand] | None:
    """What each job title the HR source prices is worth a year.

    Bands rather than anybody's pay: a band belongs to a level that titles are
    assigned to, so the response is priced without any person's compensation
    being read, and this deployment's credential never needs to be able to.

    Answers `None` where the source could not be read - including a deployment
    holding no HR credential at all. A postmortem is written either way; it
    simply publishes no cost and says why.
    """
    try:
        priced = read()
    except PayBandSourceUnavailable:
        logger.warning("pay bands could not be read", exc_info=True)

        return None

    return {title: PayBand(minimum=band.minimum,
                           midpoint=band.midpoint,
                           maximum=band.maximum,
                           currency=band.currency)
            for title, band in priced.items()}


def _the_alert_rule(rule: str,
                    *,
                    service: str,
                    read: RuleAsDefined) -> AlertRuleStanding | None:
    """`rule` as its definition reads - how long it waits with its condition
    holding before it fires, and what the series it watches measures of `service`.

    `None` where the rule could not be read, however the read failed -
    a refusal, no server, or an answer that never came back in time - never a
    standing made up: a rule that fires at once and one nobody could read are
    told differently, and a postmortem is written without the rule rather than
    lost for want of it.
    """
    try:
        return read(rule, service=service)
    except Exception:
        logger.warning("alert rule could not be read", exc_info=True, extra={"rule": rule})

        return None


def _the_metrics_over(service: str,
                      window: Window,
                      rule: str | None,
                      *,
                      read: MetricsBetween) -> list[MetricBucket]:
    """The metrics channel, asked of `service` for a window spanning the whole incident and
    for the rule that paged, so the document's figures are read off the series
    the walk's were.

    Asked for all that is left, and asked again from where each answer says it
    stopped. `read` has a ceiling, which bounds what a model is handed and cuts a
    wider window down from the start; the postmortem is code, and a week-long
    incident read as its first six hours is one whose recovery, and most of whose
    failing, was never seen. The ceiling is whoever answers', and is not known here:
    a copy of it that said more than was served would leave holes nothing tells of.

    A range read answers for both its ends, so the minute two windows share
    comes back from each - and is kept once, or it would weigh double in every
    level the document reports.

    Nothing where any window could not be read, however the read failed - a
    refusal, no server, an answer that never came back in time, or one that served
    no part of what was asked for - which the
    document already says as no minute of the metrics read. Never raised, for
    `_the_alert_rule`'s reason: raised, a read of the shop that timed out failed
    the run of an incident already over, and nothing was written up. And never
    the windows that answered alone: rows stopping where a failed window begins
    are what a metrics outage looks like, and the document would say the
    service's metrics stopped where only the read did.
    """
    kept: dict[datetime, MetricBucket] = {}
    start = window.start

    try:
        while start < window.end:
            answered = read(
                service=service, window=Window(start=start, end=window.end), rule=rule
            )

            if answered.window.end <= start:
                raise ValueError(f"asked for the metrics from {start} on, and served none of it")

            for bucket in answered.buckets:
                kept.setdefault(bucket.bucket_id, bucket)

            start = answered.window.end
    except Exception:
        logger.warning("metrics could not be read", exc_info=True, extra={"rule": rule})

        return []

    return list(kept.values())
