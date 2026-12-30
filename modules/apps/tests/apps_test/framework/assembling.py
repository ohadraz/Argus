"""What assembling the worker is handed, for the cases that assemble it: the settings
as declared, and a database, a tier and sources of money that say so when they are
reached."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from functools import partial
from typing import Any, cast
from unittest.mock import create_autospec

import psycopg
from apps.worker.assembling import Configuration, MoneyProviders
from argus_testkit import as_handed
from core import DeclaredSettings
from exchange_rate_source import ExchangeRateSource
from pay_band_source import PayBandSource
from postgres import Connections
from read_mcp_client import ReadTier
from revenue_source import RevenueSource
from target_repository import RepositorySettings


def a_configuration() -> Configuration:
    """The process's settings as each module declares them, for a deployment that
    declares no repository."""
    return Configuration.read(_declaring_no_repository)


def connections_that_must_not_be_opened() -> Connections:
    @contextmanager
    def no_connections() -> Generator[psycopg.Connection]:
        raise AssertionError("Assembling must not open a connection.")
        yield  # unreachable, and what makes this a generator

    return no_connections


def a_read_tier_that_must_not_be_reached() -> ReadTier:
    """The read tier, every question to which fails.

    The parallel of the connections above, and it holds for the same reason:
    assembling binds the tier's reads and asks none of them, so anything that
    asked one would fail here rather than quietly be answered.
    """
    tier: ReadTier = a_tier_refusing_every_question(ReadTier)

    return tier


def money_that_must_not_be_asked() -> MoneyProviders:
    """The sources of money, every question to which fails, for the read tier's
    reason."""
    return MoneyProviders(charges=_refusing_to_be_asked(RevenueSource, "what was taken"),
                          rates=_refusing_to_be_asked(ExchangeRateSource, "the day's rates"),
                          pay_bands=_refusing_to_be_asked(PayBandSource, "what a title is paid"))


def _refusing_to_be_asked(source: type[object], what_it_says: str) -> Any:
    return create_autospec(source, instance=True, side_effect=AssertionError(
        f"Assembling must not ask for {what_it_says}."))


def a_tier_refusing_every_question(tier: type[object]) -> Any:
    stood_in = create_autospec(tier, instance=True)

    for name in dir(tier):
        if not name.startswith("_") and callable(getattr(tier, name)):
            getattr(stood_in, name).side_effect = AssertionError(
                f"Assembling must not ask the tier [{name}].")

    return stood_in


def _declaring_no_repository[S: DeclaredSettings](settings_class: type[S]) -> type[S]:
    """Each class reading what it is handed alone (`as_handed`), and the repositories
    handed as none: that is the one field here with no default to be read as."""
    handed = as_handed(settings_class)

    if settings_class is RepositorySettings:
        return cast(type[S], partial(cast(Any, handed), target_repositories=()))

    return handed
