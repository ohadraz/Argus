"""What the response cost, over an incident somebody was actually paged for.

The minutes have their own file. This is the second half of the same figure:
the pay band of each responder's title, read from an HR system Argus reaches
over the network like any other provider, and priced by the executive synopsis
from the postmortem's minutes by title. Every layer between the two is a place
the cost can quietly become absent - a credential nobody set, a title the bands
do not carry, an endpoint answering a shape the adapter cannot read - and each
of those is a legitimate answer on its own, which is why only a run of the
whole stack tells them apart from a figure that was priced.

The figure is bounded rather than named. What is not free to vary is the rate:
whatever the minutes were, they were spent by people on one of two known
bands, so the cost has to sit between those minutes at the cheaper band and the
same minutes at the dearer one. A figure outside that is a rate nobody
published.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import httpx2
import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from argus_testkit.assertions import eventually
from core import utc_now
from incident_cost import PAY_BAND_ASSUMPTION_LABEL, WORKING_YEAR_ASSUMPTION_LABEL
from incident_record.repository import postmortems, synopses
from orchestrator.sources import CostSettings
from postmortem_contract import ExecutiveSynopsis, Postmortem

from tests.e2e.framework.argus import (
    DATABASE_URL,
    RECORDED_FLAG_TOGGLE_PRICED,
    THE_SERVICE_NAME,
    WALK_TIMEOUT_SECONDS,
    argus_is_triggered_with_alert,
    argus_wrote_a_postmortem,
    incident_id_from,
    the_model_answers_from,
)
from tests.e2e.framework.builders import a_grafana_style_alert_with
from tests.e2e.framework.oncall import the_on_call_platform_holds
from tests.e2e.framework.pay_bands import (
    THE_CHEAPER_TITLE,
    THE_CHEAPEST_MIDPOINT,
    THE_DEARER_TITLE,
    THE_DEAREST_MIDPOINT,
)
from tests.e2e.framework.world import a_scenario_was_seeded

A_MINUTE = timedelta(minutes=1)
MINUTES_AN_HOUR = Decimal(60)

# Taken from the demo app: the scenario the shop stages under this name, and the
# one the priced recording was captured against - do not change unless the
# demo app does.
THE_FLAG_TOGGLE_SCENARIO = "feature-flag-toggle"


@pytest.mark.e2e
def test_an_incident_somebody_was_paged_for_prices_the_minutes_they_spent() -> None:
    dont_care_alert_name = "HighErrorRate"
    dont_care_severity = "critical"
    some_alert = a_grafana_style_alert_with(service=THE_SERVICE_NAME,
                                            alert_name=dont_care_alert_name,
                                            severity=dont_care_severity)

    dont_care_on_call_incident = "PSOMEINCIDENT"
    some_responder = "PSOMEONE"
    some_other_responder = "PSOMEONEELSE"
    some_wait_to_acknowledge = 1 * A_MINUTE
    some_other_wait_to_acknowledge = some_wait_to_acknowledge + A_MINUTE
    some_time_both_spent_on_it = 8 * A_MINUTE
    # Each acknowledges the page before it is closed, so both spent minutes on it.
    some_wait_to_resolve = some_other_wait_to_acknowledge + some_time_both_spent_on_it

    Scenario() \
        .given(
            calling(a_scenario_was_seeded(THE_FLAG_TOGGLE_SCENARIO,
                                          as_recorded_in=RECORDED_FLAG_TOGGLE_PRICED)),
            calling(the_model_answers_from(RECORDED_FLAG_TOGGLE_PRICED)),
            calling(the_on_call_platform_holds(
                dont_care_on_call_incident,
                paged_for=some_alert,
                paged_at=utc_now(),
                resolved_after=some_wait_to_resolve,
                acknowledged_after={
                    some_responder: some_wait_to_acknowledge,
                    some_other_responder: some_other_wait_to_acknowledge
                },
                titles={
                    some_responder: THE_DEARER_TITLE,
                    some_other_responder: THE_CHEAPER_TITLE
                }
            ))
        ) \
        .when(
            argus_is_triggered_with_alert(some_alert)
        ) \
        .then(
            # `eventually` on the rows alone: the webhook answers as soon as the
            # incident exists, and a worker walks it and writes the postmortem
            # and then the synopsis minutes afterwards. What each says is
            # settled the moment it appears - one insert, never updated - so
            # the figures are asserted once.
            all_of(
                eventually(argus_wrote_a_postmortem(),
                           timeout=WALK_TIMEOUT_SECONDS),
                _the_synopsis_prices_the_response(),
                _the_figure_carries_the_band_it_came_from(),
                _the_arithmetic_was_disclosed()
            )
        )


def _the_synopsis_prices_the_response() -> Assertion[httpx2.Response]:
    """A cost, over the minutes the postmortem reports.

    Bounded by the two bands rather than named exactly, which still fails
    every wrong rate - a year divided by the wrong divisor, a salary read where
    a band was meant, one responder priced and the other dropped.
    """
    def assertion(response: httpx2.Response) -> bool:
        postmortem = _the_postmortem_for(response)
        synopsis = _the_synopsis_for(response)
        incident_id = incident_id_from(response)

        if synopsis.responder_cost_estimate is None:
            raise AssertionError(
                f"Synopsis for [{incident_id}] prices no response, over an "
                f"incident two people with published bands were paged for. It "
                f"says: {synopsis.response_cost_basis}.")

        if postmortem.engineer_minutes is None:
            raise AssertionError(
                f"Synopsis for [{incident_id}] carries a response cost of "
                f"[{synopsis.responder_cost_estimate}] and its postmortem no "
                f"minutes to have priced, so the two describe different responses.")

        cheapest, dearest = _what_those_minutes_can_cost(postmortem.engineer_minutes)

        if not cheapest <= synopsis.responder_cost_estimate <= dearest:
            raise AssertionError(
                f"Synopsis for [{incident_id}] puts the response cost at "
                f"[{synopsis.responder_cost_estimate}] for "
                f"[{postmortem.engineer_minutes}] minutes, outside the "
                f"[{cheapest}] to [{dearest}] those minutes can come to at the "
                f"bands the HR source publishes.")

        return True

    return assertion


def _the_figure_carries_the_band_it_came_from() -> Assertion[httpx2.Response]:
    """The range beside the figure, and the currency it is in.

    A midpoint published alone claims a precision a band does not have, so a
    synopsis carrying the headline and neither edge has lost the thing that
    makes it honest. The minimum below the maximum, because two bands collapsed
    to one point would satisfy every other assertion here.
    """
    def assertion(response: httpx2.Response) -> bool:
        synopsis = _the_synopsis_for(response)
        incident_id = incident_id_from(response)
        low, high = synopsis.responder_cost_minimum, synopsis.responder_cost_maximum

        if low is None or high is None:
            raise AssertionError(
                f"Synopsis for [{incident_id}] publishes a response cost of "
                f"[{synopsis.responder_cost_estimate}] with no range around "
                f"it: [{low}] to [{high}].")

        if not low < high:
            raise AssertionError(
                f"Synopsis for [{incident_id}] reports a range from [{low}] "
                f"to [{high}], which is not a band.")

        if not synopsis.responder_cost_currency:
            raise AssertionError(
                f"Synopsis for [{incident_id}] prices the response at "
                f"[{synopsis.responder_cost_estimate}] and names no currency, "
                f"so the figure is a number rather than money.")

        return True

    return assertion


def _the_arithmetic_was_disclosed() -> Assertion[httpx2.Response]:
    """Both things the figure rests on that nobody measured, kept beside it -
    and nowhere in the postmortem's own assumptions, which say nothing of pay.

    The working year is the divisor that turns an annual band into a per-minute
    rate, and the band is a range collapsed to a point. Whoever is shown the
    cost cannot check it without either, and this is the one assertion here
    that could not pass without the HR source in the path.
    """
    def assertion(response: httpx2.Response) -> bool:
        postmortem = _the_postmortem_for(response)
        synopsis = _the_synopsis_for(response)
        incident_id = incident_id_from(response)
        kept = synopsis.response_cost_basis
        stated = postmortem.assumptions or []

        for label in (WORKING_YEAR_ASSUMPTION_LABEL, PAY_BAND_ASSUMPTION_LABEL):
            if not any(label in line for line in kept):
                raise AssertionError(
                    f"Synopsis for [{incident_id}] keeps no [{label}] behind its "
                    f"response cost. It keeps: {kept}.")

            if any(label in assumption for assumption in stated):
                raise AssertionError(
                    f"Postmortem for [{incident_id}] says [{label}] among its "
                    f"assumptions, which say nothing of pay. It says: {stated}.")

        return True

    return assertion


def _what_those_minutes_can_cost(minutes: int) -> tuple[Decimal, Decimal]:
    """The least and the most the figure can honestly be.

    Every responder is on one of the two bands, so the whole response cannot
    cost less than all of it at the cheaper midpoint nor more than all of it at
    the dearer one. The working year comes from the same settings the synopsis
    priced with, rather than from a number repeated here: the divisor is
    configuration, and a test hardcoding it would disagree with a deployment
    that changed it.
    """
    a_year = Decimal(str(CostSettings().working_hours_a_year)) * MINUTES_AN_HOUR

    return (THE_CHEAPEST_MIDPOINT * minutes / a_year,
            THE_DEAREST_MIDPOINT * minutes / a_year)


def _the_postmortem_for(response: httpx2.Response) -> Postmortem:
    incident_id = incident_id_from(response)

    with psycopg.connect(DATABASE_URL) as conn:
        postmortem = postmortems.get_by_incident(conn, incident_id)

    if postmortem is None:
        raise AssertionError(f"No postmortem exists for incident [{incident_id}].")

    return postmortem


def _the_synopsis_for(response: httpx2.Response) -> ExecutiveSynopsis:
    incident_id = incident_id_from(response)

    with psycopg.connect(DATABASE_URL) as conn:
        synopsis = synopses.get_by_incident(conn, incident_id)

    if synopsis is None:
        raise AssertionError(f"No executive synopsis exists for incident [{incident_id}].")

    return synopsis
