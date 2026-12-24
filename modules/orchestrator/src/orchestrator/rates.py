"""The day's rates, fetched once and stood in for when nobody answers.

Fetch on first use rather than on a schedule: rates are wanted only when a
postmortem is written, and a nightly job would keep asking on the days nothing
broke. Once fetched they are held, because the European Central Bank publishes
once a working day and does not move again - so a second document written the
same afternoon has nothing to gain from a second request.

The fallback is the reason any of this is stored. An incident written up while
the rate provider is down would otherwise lose its estimate over a number that
was already known yesterday; a day's drift on a reference rate is small beside
the difference between a figure and a blank. What must never happen is the
older rate being reported as today's, which is why the day travels with the
table rather than beside it.

Where the rates are kept is not this module's business. The table belongs to
`incident_record`, and reaching it takes a connection - so both directions are
taken as collaborators with that connection already bound in, and nothing here
names a database.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date

from exchange_rate_source import ExchangeRateSource, ExchangeRateSourceUnavailable
from incident_cost import PublishedRates, RateTable

logger = logging.getLogger(__name__)

# The rates kept from an earlier reading, and how a fresh reading is kept. Two
# callables rather than a repository and a connection: the caller already holds
# the connection, so it binds one in and this module is left with the decision.
# Neither has a default for that reason - there is no connection here to make
# one out of, and a no-op default would silently stop holding anything.
type HeldRates = Callable[[str], PublishedRates | None]
type HoldRates = Callable[[PublishedRates], None]


def todays_rates(base: str,
                 *,
                 held_rates: HeldRates,
                 hold_rates: HoldRates,
                 published: ExchangeRateSource,
                 today: Callable[[], date] = date.today) -> RateTable | None:
    """The rates to convert with, or `None` if there are none to be had.

    Held rates from today answer immediately. Anything older is a reason to
    ask, and what the provider says then either replaces them or does not
    reach them at all - a provider that cannot be read leaves yesterday's
    table standing rather than emptying the answer.

    `None` only where nothing was fetched and nothing was ever held. The
    document treats that as an unanswered question and publishes no estimate,
    which is the honest end of this channel.

    `published` is where a table comes from when one has to be fetched: the
    rate source's port, with no default, since reaching the provider takes the
    address it is read from and this module has no configuration to build one
    out of. The caller holds both.
    """
    held = held_rates(base)

    if held is not None and held.on == today():
        return _a_table_of(held)

    try:
        fetched = published(base)
    except ExchangeRateSourceUnavailable:
        logger.warning("rates could not be fetched", exc_info=True, extra={
            "base": base, "held_from": held.on if held is not None else None
        })

        return _a_table_of(held) if held is not None else None

    hold_rates(fetched)

    return _a_table_of(fetched)


def _a_table_of(rates: PublishedRates) -> RateTable:
    """The same table in the vocabulary the document speaks.

    Two types for one shape, deliberately: the agent states what it needs
    without naming a provider, and this is the one place that knows both.
    """
    return RateTable(base=rates.base, on=rates.on, per_unit=rates.per_unit)
