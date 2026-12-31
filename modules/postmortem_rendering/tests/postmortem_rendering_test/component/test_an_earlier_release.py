"""A postmortem from before its sections came to carry what they carry now, shown.

Its later fields say they were not recorded, and a reader is shown what the same document
says where each of those holds nothing: no destination prints that a field is missing, and
none stops at one.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from argus_testkit import Scenario, the_answer_was
from mitigation_contract import Refusal
from postmortem_contract import Postmortem, PricedResponse
from postmortem_rendering import (
    RenderedPostmortem,
    as_text,
    render,
    the_resolution_list,
    the_synopsis_figures,
)
from postmortem_rendering.pdf import as_pdf

from postmortem_rendering_test.framework.builders import (
    DONT_CARE_MOMENT,
    a_person_resolved_it,
    a_postmortem_with_every_section_filled,
    an_alert,
    the_page_of,
)
from postmortem_rendering_test.framework.paper import text_of
from postmortem_rendering_test.framework.sections import (
    a_chain_step,
    a_checked_point,
    an_action_step,
    an_impact,
    as_an_earlier_release_left_it,
)

SOME_ALERT = an_alert()
SOME_REPORT = a_person_resolved_it(by="Dana")


def _the_page(postmortem: Postmortem) -> RenderedPostmortem:
    return render(postmortem, SOME_ALERT, [SOME_REPORT], the_page_of)


@pytest.mark.component
@pytest.mark.parametrize("shown", [
    _the_page,
    lambda postmortem: as_text(_the_page(postmortem)),
    lambda postmortem: text_of(as_pdf(_the_page(postmortem))),
    lambda postmortem: the_resolution_list(postmortem, None),
    lambda postmortem: the_synopsis_figures(postmortem, SOME_ALERT, PricedResponse())
], ids=["page", "text", "pdf", "resolution-list", "synopsis-figures"])
def test_a_document_whose_later_fields_were_not_recorded_reads_as_one_where_they_hold_nothing(
        shown: Callable[[Postmortem], object]) -> None:
    Scenario() \
        .given(
            some_postmortem := _a_postmortem_holding_nothing_in_its_later_fields()
        ) \
        .when(
            lambda: shown(as_an_earlier_release_left_it(some_postmortem))
        ) \
        .then(
            the_answer_was(shown(some_postmortem)))


def _a_postmortem_holding_nothing_in_its_later_fields() -> Postmortem:
    """Something in every section, a refusal and a step with nothing to put back among its
    actions, and none of what its sections came to carry."""
    filled = a_postmortem_with_every_section_filled()
    assert filled.impact is not None and filled.detection is not None

    return filled.model_copy(update={
        "impact": an_impact(duration=filled.impact.duration, extent=filled.impact.extent,
                            peak_error_rate=filled.impact.peak_error_rate),
        "causal_chain": [a_chain_step(text=step.text, cites=step.cites)
                         for step in filled.causal_chain],
        "review": [a_checked_point(criterion=check.criterion, met=check.met)
                   for check in filled.review],
        "resolution": [
            *filled.resolution,
            an_action_step(at=DONT_CARE_MOMENT, action="C1 held back", by="Argus",
                           has_a_way_back=False, outcome="not taken", label=None,
                           refused=Refusal.NO_MITIGATION_PROPOSED),
            an_action_step(at=DONT_CARE_MOMENT, action="Restarted the service", by="Argus",
                           has_a_way_back=False, outcome="recovered, nothing to put back",
                           label="M2")]
    })
