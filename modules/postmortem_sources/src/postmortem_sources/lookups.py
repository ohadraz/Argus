"""What a write-up asks its sources outside the read tier, filed as it is answered.

No model asks for these and no tool server answers them: who answered the page for
the incident, what was taken, what a title is worth and the day's exchange rates.
Each source is asked here through its own port, once for each time it is asked, and
hands back what it handed back before. What is filed, in Argus's own values, is enough to
work the incident's cost out again - with the rates kept in `exchange_rate`, on a day
the rates had already been asked for.

What is not filed: a charge, a person's id at the on-call platform, and a vendor's words.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Final

from core.replay import CallType, Recorder, Replay, as_recorded
from exchange_rate_source import ExchangeRateSource, ExchangeRateSourceUnavailable
from oncall_source import OnCallPlatformUnavailable, PagedIncident, ReportedIncident
from pay_band_source import PayBandSource, PayBandSourceUnavailable
from revenue_source import Charge, RevenueSource, RevenueSourceUnavailable, add_to_the_takings

from postmortem_sources.sources import OnCallReads

# What each lookup is filed as: the source by its role, and what it was asked.
TAKINGS: Final = "revenue.takings"
LATEST_RATES: Final = "exchange_rates.latest"
BANDS_BY_TITLE: Final = "pay_bands.by_title"
PAGES_UNDER_KEYS: Final = "on_call.incidents_for"
REPORTED_INCIDENT: Final = "on_call.reported_incident"


class Lookups:
    """What files every lookup, for the incident whose run is held as it is answered.

    `incident` says whose run is held now, by the incident's id, or `None` between
    runs - `Holding.current_incident`. Where none is, nothing is filed: there is no
    incident to file it under.

    Filing cannot fail the lookup but for a lost run, as for every other call
    (`core.replay.record`).
    """

    def __init__(self, incident: Callable[[], str | None], recorder: Recorder) -> None:
        self._incident = incident
        self._recorder = recorder

    def asked[Answer](self,
                      target: str,
                      request: Mapping[str, object],
                      ask: Callable[[], Answer],
                      *,
                      unavailable: type[Exception],
                      filed_as: Callable[[Answer], object] = as_recorded) -> Answer:
        """What `ask` answers, once it is filed as `filed_as` says it. Raises what `ask`
        raises, once that is filed as `failed` says it."""
        try:
            answer = ask()
        except Exception as error:
            self.failed(target, request, error, unavailable=unavailable)
            raise

        self.answered(target, request, filed_as(answer))

        return answer

    def answered(self, target: str, request: Mapping[str, object], answer: object) -> None:
        """Files one lookup and its answer, both as JSON."""
        self._file(target, request, {"answer": answer})

    def failed(self,
               target: str,
               request: Mapping[str, object],
               error: Exception,
               *,
               unavailable: type[Exception]) -> None:
        """Files one lookup nobody answered, by the type of its failure and of what was
        behind it. A cost is missing from a write-up because of it, and nothing else in
        the record says why.

        The failure's own words only where it is the port's (`unavailable`) and nothing
        was behind it. Only then are they Argus's: otherwise they may quote a vendor's
        error, which may repeat a key, or an address with a password in it.
        """
        # A failure raised while another was handled may quote it without naming it as
        # its cause.
        behind = error.__cause__ or error.__context__
        said: dict[str, object] = {"error": type(error).__name__}

        if behind is not None:
            said["cause"] = type(behind).__name__
        elif isinstance(error, unavailable):
            said["detail"] = str(error)

        self._file(target, request, said)

    def _file(self,
              target: str,
              request: Mapping[str, object],
              response: Mapping[str, object]) -> None:
        incident_id = self._incident()

        if incident_id is None:
            return

        Replay(incident_id, self._recorder).record(
            call_type=CallType.LOOKUP,
            target=target,
            request={name: as_recorded(value) for name, value in request.items()},
            response={name: as_recorded(value) for name, value in response.items()}
        )


def takings_filed(charges: RevenueSource, lookups: Lookups) -> RevenueSource:
    """`charges`, each listing filed as what the service took over the stretch, by
    currency, once it is drawn to its end.

    Never the charges themselves: a stretch may be a week of a shop's. They are added up
    as they are handed on, by the rule a loss is worked out with, so none is held. A
    listing let go before its end files nothing, since a part of it is not what was
    taken.
    """
    def listing(service: str, started_at: datetime, ended_at: datetime, /) -> Iterable[Charge]:
        request = {"service": service, "started_at": started_at, "ended_at": ended_at}

        # Asked here and not at the first draw: a source with no credential refuses at
        # the call.
        try:
            drawn = charges(service, started_at, ended_at)
        except Exception as error:
            lookups.failed(TAKINGS, request, error, unavailable=RevenueSourceUnavailable)
            raise

        return _added_up_as_drawn(drawn, request, lookups)

    return listing


def _added_up_as_drawn(drawn: Iterable[Charge],
                       request: Mapping[str, object],
                       lookups: Lookups) -> Generator[Charge]:
    taken: dict[str, Decimal] = {}

    try:
        for charge in drawn:
            add_to_the_takings(taken, charge)
            yield charge
    except Exception as error:
        lookups.failed(TAKINGS, request, error, unavailable=RevenueSourceUnavailable)
        raise
    finally:
        # The source closes its connection as its own listing closes, and a reader that
        # stops early closes only this one.
        if isinstance(drawn, Generator):
            drawn.close()

    lookups.answered(TAKINGS, request, taken)


def rates_filed(published: ExchangeRateSource, lookups: Lookups) -> ExchangeRateSource:
    """`published`, each table filed whole, with its day. Rates kept from an earlier
    reading are read elsewhere, and are no lookup."""
    return lambda base, /: lookups.asked(LATEST_RATES,
                                         {"base": base},
                                         lambda: published(base),
                                         unavailable=ExchangeRateSourceUnavailable)


def bands_filed(bands: PayBandSource,
                lookups: Lookups,
                *,
                working_hours_a_year: float) -> PayBandSource:
    """`bands`, each reading filed whole, with the working year it was made under: a
    title paid by the hour was multiplied by it, and a response is priced by dividing
    by it."""
    return lambda: lookups.asked(BANDS_BY_TITLE,
                                 {"working_hours_a_year": working_hours_a_year},
                                 bands,
                                 unavailable=PayBandSourceUnavailable)


def on_call_filed(platform: OnCallReads | None, lookups: Lookups) -> OnCallReads | None:
    """`platform`, each question of it filed, or `None` where there is none."""
    return _OnCallFiled(platform, lookups) if platform is not None else None


class _OnCallFiled:
    """An on-call platform, for the questions a write-up asks of it, each filed."""

    def __init__(self, platform: OnCallReads, lookups: Lookups) -> None:
        self._platform = platform
        self._lookups = lookups

    @property
    def name(self) -> str:
        return self._platform.name

    def incidents_for(self, keys: Iterable[str], /) -> list[PagedIncident]:
        asked_for = list(keys)

        return self._lookups.asked(PAGES_UNDER_KEYS,
                                   {"keys": asked_for},
                                   lambda: self._platform.incidents_for(asked_for),
                                   unavailable=OnCallPlatformUnavailable)

    def reported_incident(self, platform_incident: str, /) -> ReportedIncident:
        return self._lookups.asked(REPORTED_INCIDENT,
                                   {"platform_incident": platform_incident},
                                   lambda: self._platform.reported_incident(platform_incident),
                                   unavailable=OnCallPlatformUnavailable,
                                   filed_as=_with_nobody_s_id)


def _with_nobody_s_id(reported: ReportedIncident) -> object:
    """The incident as reported, each person by a number within it instead of the
    platform's id for them.

    A number still tells two people of one title apart, and knows one who took the
    incident twice, which is all that counting them and their minutes needs.
    """
    numbered: dict[str, int] = {}

    return {
        "began_at": reported.began_at,
        "ended_at": reported.ended_at,
        "acknowledgements": [
            {"at": acknowledgement.at,
             "responder": numbered.setdefault(acknowledgement.responder_id, len(numbered) + 1),
             "job_title": acknowledgement.job_title}
            for acknowledgement in reported.acknowledgements
        ]
    }
