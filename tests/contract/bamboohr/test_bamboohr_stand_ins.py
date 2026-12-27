"""Whether the stand-ins for BambooHR still answer in the shape BambooHR publishes.

Two of them are believed: `bamboohr_double`, which the pay band source's suite
reads, and the Target Service's stand-in at `/bamboohr`, which every stack prices
an incident's response from. There is no free BambooHR to ask the same question
of, so each is held to the schema BambooHR publishes for its API, read where it
publishes it, closed (`PublishedSchema`). The schema is loose - no field of a
level is required - and a stand-in answers with fields of BambooHR's alone.

The route asked is the one BambooHR publishes its bands at. The setup wizard's,
under it, answers with a draft and in another shape; a stand-in that took one for
the other fails here on the figures.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from typing import Any, Final

import httpx2
import pytest
import yaml
from argus_testkit import Assertion, Scenario, calling, the_answer_was
from bamboohr_double import (
    HOURLY,
    Level,
    a_document_as_bamboohr_writes,
    a_level_as_bamboohr_writes,
    serving,
)
from fastapi.testclient import TestClient
from pay_band_source import bamboohr_adapter
from pay_band_source.bamboohr_settings import BambooHrSettings

from tests.framework.published_schema import PublishedSchema

# Where BambooHR publishes the schema, as YAML alone, and the version it calls
# latest: a change BambooHR makes is a change this has to see.
THE_SCHEMA: Final = (
    "https://openapi.bamboohr.io/main/latest/docs/openapi/public-openapi.yaml"
)

# The schema's route for the published bands, as BambooHR spells it.
PUBLISHED_PAY_BANDS: Final = "/api/v1/pay-grades-and-bands"

REQUEST_TIMEOUT_SECONDS: Final = 60.0

# Three levels between them answering every way the double writes one: paid by
# the year, paid by the hour, and one nobody has filled in.
A_SALARIED_LEVEL: Final = Level(minimum=150_000, midpoint=175_000, maximum=200_000,
                                currency_code="USD",
                                job_titles=("Some Title", "Some Other Title"))
AN_HOURLY_LEVEL: Final = Level(minimum=40, midpoint=50.25, maximum=60, currency_code="EUR",
                               job_titles=("Some Hourly Title",), compensation_type=HOURLY)
A_LEVEL_NOBODY_FILLED_IN: Final = Level(minimum=None, midpoint=None, maximum=None,
                                        currency_code=None, job_titles=())


def _the_double(route: str) -> Any:
    """The double's answer, asked in-process."""
    return TestClient(serving(a_document_as_bamboohr_writes(
        [a_level_as_bamboohr_writes(A_SALARIED_LEVEL),
         a_level_as_bamboohr_writes(AN_HOURLY_LEVEL)],
        [a_level_as_bamboohr_writes(A_LEVEL_NOBODY_FILLED_IN)]
    ))).get(route)


def _the_shop(route: str) -> Any:
    """The Target Service's answer, wherever Argus is configured to read pay
    bands from."""
    return httpx2.get(f"{BambooHrSettings().hr_base_url}{route}",
                      timeout=REQUEST_TIMEOUT_SECONDS)


@pytest.mark.contract
@pytest.mark.parametrize("asking", [
    pytest.param(_the_double, id="the double"),
    pytest.param(_the_shop, id="the shop's stand-in")
])
def test_the_pay_bands_are_answered_in_the_shape_bamboohr_publishes(
    asking: Callable[[str], Any]
) -> None:
    Scenario() \
        .given(calling(_the_schema)) \
        .when(lambda: asking(PUBLISHED_PAY_BANDS)) \
        .then(_it_is_the_published_answer())


@pytest.mark.contract
def test_a_level_is_paid_by_what_the_adapter_reads_and_nothing_else() -> None:
    # A level paid by anything the adapter does not know leaves every title
    # unpriced, so a third way BambooHR came to publish is one to hear of here.
    Scenario() \
        .given(calling(_the_schema)) \
        .when(_the_published_compensation_types) \
        .then(the_answer_was({bamboohr_adapter.SALARY, bamboohr_adapter.HOURLY}))


@cache
def _the_schema() -> PublishedSchema:
    """BambooHR's schema, read once a run. By libyaml's loader: the one written
    in Python takes many times as long over a document this size."""
    published = httpx2.get(THE_SCHEMA, timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()

    return PublishedSchema(yaml.load(published.text, Loader=yaml.CSafeLoader))


def _the_published_answer() -> Any:
    """What BambooHR publishes of its answer, as its own words."""
    responses = _the_schema().document["paths"][PUBLISHED_PAY_BANDS]["get"]["responses"]

    return responses[str(httpx2.codes.OK.value)]["content"]["application/json"]["schema"]


def _the_published_compensation_types() -> set[str]:
    group = _the_published_answer()["properties"]["groups"]["items"]
    level = group["properties"]["levels"]["items"]

    return set(level["properties"]["compensationType"]["enum"])


def _it_is_the_published_answer() -> Assertion[Any]:
    """The answer is BambooHR's, and holds a level: a document of no groups is in
    any shape at all."""
    def assertion(answer: Any) -> bool:
        if answer.status_code != httpx2.codes.OK:
            raise AssertionError(
                f"Expected the pay bands at {PUBLISHED_PAY_BANDS}, and it answered "
                f"[{answer.status_code}]."
            )

        document = answer.json()

        if not any(group["levels"] for group in document["groups"]):
            raise AssertionError(f"Expected a level to hold to BambooHR's shape, got {document}")

        apart = _the_schema().where_apart(_the_published_answer(), document)

        if apart:
            raise AssertionError(
                f"Expected the pay bands in BambooHR's shape, and {'; '.join(apart)}."
            )

        return True

    return assertion
