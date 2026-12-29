"""The worker's sources as its root wires them, one of them read from where it is
served.

Which collaborator each part is handed is `worker/test_assembling.py`'s, which reaches
nothing. Here a stand-in for the HR vendor answers on loopback, because the two halves of
a title's pay - the band the adapter reads and the year it is divided by - meet only once
the band has been read.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import replace
from decimal import Decimal
from unittest.mock import create_autospec

import pytest
from anomaly import AnomalyThresholds
from apps.worker.assembling import Vendors, the_sources_for
from apps.worker.lookups import Lookups
from argus_testkit import Scenario, as_handed, the_answer_was
from bamboohr_double import (
    HOURLY,
    Level,
    a_document_as_bamboohr_writes,
    a_level_as_bamboohr_writes,
    serving,
)
from core.replay import Recorder
from pay_band_source.bamboohr_settings import BambooHrSettings
from postmortem_sources import CostSettings
from serving_testkit import served

from apps_test.framework.assembling import (
    a_configuration,
    a_read_tier_that_must_not_be_reached,
    connections_that_must_not_be_opened,
)

# What a postmortem's metrics are judged by, which no case here reads.
DONT_CARE_THRESHOLDS = AnomalyThresholds(deviations_from_baseline=3.0,
                                         persistence_minutes=3,
                                         recovery_fraction_of_the_rise=0.5)


@pytest.mark.component
def test_an_hour_s_pay_becomes_a_year_s_by_the_working_year_the_response_is_priced_with() -> None:
    # The response is priced by dividing a band by this year. A band multiplied by
    # any other would cost an hour of the title's time something nobody is paid.
    some_title = "Contract Engineer"
    some_pay_an_hour = 50
    some_working_year = 1_800.0
    settings = replace(a_configuration(),
                       costs=as_handed(CostSettings)(working_hours_a_year=some_working_year))

    with _an_hr_source_paying(some_title, an_hour=some_pay_an_hour) as where_it_is_served:
        Scenario() \
            .given(
                sources := the_sources_for(settings,
                                           _vendors_reading_pay_from(where_it_is_served),
                                           connections_that_must_not_be_opened(),
                                           a_read_tier_that_must_not_be_reached(),
                                           DONT_CARE_THRESHOLDS,
                                           _lookups_nobody_reads())
            ) \
            .when(
                lambda: (sources.money.bands() or {})[some_title].midpoint
                / Decimal(sources.money.working_hours_a_year)
            ) \
            .then(
                the_answer_was(Decimal(some_pay_an_hour))
            )


def _lookups_nobody_reads() -> Lookups:
    """What files each lookup, for a process that holds no run."""
    return Lookups(lambda: None, create_autospec(Recorder, instance=True))


def _vendors_reading_pay_from(where_it_is_served: str) -> Vendors:
    """The process's vendors' settings, with an HR source served there and a
    credential for it."""
    dont_care_key = "some-hr-key"

    return replace(Vendors.read(as_handed), pay_bands=as_handed(BambooHrSettings)(
        hr_api_key=dont_care_key,
        hr_base_url=where_it_is_served
    ))


def _an_hr_source_paying(title: str, *, an_hour: int) -> AbstractContextManager[str]:
    """Where BambooHR answers, on loopback, with one level paid by the hour and
    one title on it. Served because the root binds the adapter to its vendor's
    settings alone, so an address is the only way in."""
    return served(serving(a_document_as_bamboohr_writes([
        a_level_as_bamboohr_writes(Level(
            minimum=an_hour,
            midpoint=an_hour,
            maximum=an_hour,
            currency_code="USD",
            job_titles=(title,),
            compensation_type=HOURLY
        ))
    ])))
