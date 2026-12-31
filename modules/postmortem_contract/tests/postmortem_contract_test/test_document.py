"""What a stored postmortem says of its own impact: whether the metrics stopped,
whether anything ended it, and which of its figures are floors - the facts every
page that shows a floor or a gap reads, so each is read one way.

Each case is one document and the answer.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from investigation_contract import ChannelReading
from postmortem_contract import (
    Impact,
    ImpactExtent,
    PostmortemDocument,
    TimelineEntry,
    TimelineMarker,
)
from pydantic import ValidationError

DONT_CARE_MOMENT = datetime(2026, 10, 11, 14, 3, tzinfo=UTC)
DONT_CARE_DURATION = timedelta(minutes=6)


@pytest.mark.unit
@pytest.mark.parametrize(("extent", "marked", "expected"), [
    pytest.param(ImpactExtent.MEASURED, False, True, id="back-to-normal"),
    pytest.param(ImpactExtent.REPORTED, False, True, id="reported"),
    pytest.param(ImpactExtent.AT_LEAST, True, False, id="never-seen-back"),
    pytest.param(ImpactExtent.DISPROVEN, True, False, id="disproven"),
    pytest.param(ImpactExtent.METRICS_MISSING, True, True, id="missing-reported-over"),
    pytest.param(ImpactExtent.METRICS_MISSING, False, False, id="missing-to-the-close"),
    pytest.param(ImpactExtent.METRICS_RESUMED, True, True, id="resumed-showing-it-back"),
    pytest.param(ImpactExtent.METRICS_RESUMED, False, False, id="resumed-not-showing-it-back")
])
def test_the_impact_ended_where_the_extent_says_so_and_the_marker_only_where_it_cannot(
        extent: ImpactExtent, *, marked: bool, expected: bool) -> None:
    # The extent knows wherever the metrics held; where they stopped, only the
    # timeline's end marker says whether a person's report or the rows they
    # came back with ended it - so a marker beside any other extent changes
    # nothing.
    Scenario() \
        .given(
            a_document := _a_document(impact=_an_impact(extent), marked=marked)
        ) \
        .when(
            lambda: a_document.the_impact_ended()
        ) \
        .then(
            the_answer_was(expected)
        )


@pytest.mark.unit
@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked"])
def test_a_document_that_measured_no_impact_ended_where_its_timeline_marks_an_end(
        *, marked: bool) -> None:
    Scenario() \
        .given(
            a_document := _a_document(impact=None, marked=marked)
        ) \
        .when(
            lambda: a_document.the_impact_ended()
        ) \
        .then(
            the_answer_was(marked)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("extent", "marked", "expected"), [
    pytest.param(ImpactExtent.AT_LEAST, False, True, id="never-seen-back"),
    pytest.param(ImpactExtent.METRICS_MISSING, False, True, id="missing-to-the-close"),
    pytest.param(ImpactExtent.METRICS_MISSING, True, False, id="missing-reported-over"),
    pytest.param(ImpactExtent.METRICS_RESUMED, False, False, id="resumed-not-showing-it-back"),
    pytest.param(ImpactExtent.METRICS_RESUMED, True, False, id="resumed-showing-it-back"),
    pytest.param(ImpactExtent.MEASURED, False, False, id="back-to-normal"),
    pytest.param(ImpactExtent.REPORTED, False, False, id="reported"),
    pytest.param(ImpactExtent.DISPROVEN, False, False, id="disproven")
])
def test_the_duration_is_a_floor_where_the_stretch_was_cut_short_and_nothing_ended_it(
        extent: ImpactExtent, *, marked: bool, expected: bool) -> None:
    # Metrics that resumed end the stretch they were missing for, so it was measured
    # whole whether or not they showed the service back.
    Scenario() \
        .given(
            a_document := _a_document(impact=_an_impact(extent), marked=marked)
        ) \
        .when(
            lambda: a_document.duration_is_a_floor()
        ) \
        .then(
            the_answer_was(expected)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("extent", "marked", "expected"), [
    pytest.param(ImpactExtent.AT_LEAST, False, True, id="never-seen-back"),
    pytest.param(ImpactExtent.METRICS_MISSING, False, True, id="missing-to-the-close"),
    pytest.param(ImpactExtent.METRICS_MISSING, True, False, id="missing-reported-over"),
    pytest.param(ImpactExtent.METRICS_RESUMED, False, True, id="resumed-not-showing-it-back"),
    pytest.param(ImpactExtent.METRICS_RESUMED, True, False, id="resumed-showing-it-back"),
    pytest.param(ImpactExtent.MEASURED, False, False, id="back-to-normal"),
    pytest.param(ImpactExtent.REPORTED, False, False, id="reported"),
    pytest.param(ImpactExtent.DISPROVEN, False, False, id="disproven")
])
def test_the_loss_is_a_floor_wherever_nothing_ended_the_impact(
        extent: ImpactExtent, *, marked: bool, expected: bool) -> None:
    # The takings were counted up to where the read stopped, with the incident still
    # going there - which metrics that resumed without showing the service back are
    # too. A disproven alarm lost nothing for more to be added to.
    Scenario() \
        .given(
            a_document := _a_document(impact=_an_impact(extent), marked=marked)
        ) \
        .when(
            lambda: a_document.loss_is_a_floor()
        ) \
        .then(
            the_answer_was(expected)
        )


@pytest.mark.unit
@pytest.mark.parametrize("is_a_floor", [
    pytest.param(PostmortemDocument.duration_is_a_floor, id="the-duration"),
    pytest.param(PostmortemDocument.loss_is_a_floor, id="the-loss")
])
def test_a_document_that_measured_no_impact_has_no_floor(
        is_a_floor: Callable[[PostmortemDocument], bool]) -> None:
    Scenario() \
        .given(
            a_document := _a_document(impact=None, marked=False)
        ) \
        .when(
            lambda: is_a_floor(a_document)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("extent", "expected"), [
    pytest.param(ImpactExtent.METRICS_MISSING, True, id="missing"),
    pytest.param(ImpactExtent.METRICS_RESUMED, True, id="resumed"),
    pytest.param(ImpactExtent.MEASURED, False, id="back-to-normal"),
    pytest.param(ImpactExtent.REPORTED, False, id="reported"),
    pytest.param(ImpactExtent.AT_LEAST, False, id="never-seen-back"),
    pytest.param(ImpactExtent.DISPROVEN, False, id="disproven")
])
def test_the_metrics_stopped_wherever_the_stretch_was_one_they_did_not_cover(
        extent: ImpactExtent, *, expected: bool) -> None:
    # Read off the extent rather than a marker: with no onset measured there is
    # no marker to place where they stopped, and the gap is still there.
    Scenario() \
        .given(
            a_document := _a_document(impact=_an_impact(extent), marked=False)
        ) \
        .when(
            lambda: a_document.the_metrics_stopped()
        ) \
        .then(
            the_answer_was(expected)
        )


@pytest.mark.unit
def test_a_document_that_measured_no_impact_saw_no_metrics_stop() -> None:
    Scenario() \
        .given(
            a_document := _a_document(impact=None, marked=False)
        ) \
        .when(
            lambda: a_document.the_metrics_stopped()
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize("reading", ["deploys_reading", "flags_reading", "logs_reading"])
def test_a_document_that_does_not_say_what_came_of_a_reading_is_refused(reading: str) -> None:
    # An empty list of what was read says three things at once, so the document always says
    # which: each is a column, and no release that had the column left it empty.
    held = _a_document(impact=None, marked=False).model_dump(mode="json")

    Scenario() \
        .given(without_it := {name: value for name, value in held.items() if name != reading}) \
        .when(attempting(lambda: PostmortemDocument.model_validate(without_it))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(reading)
        ))


def _an_impact(extent: ImpactExtent) -> Impact:
    return Impact(duration=DONT_CARE_DURATION, extent=extent, peak_error_rate=None,
                  error_rates=None, rule_series_harm=None, latency_harm=[],
                  logs_in_the_gap=None, metrics_read=True)


def _a_document(impact: Impact | None, *, marked: bool) -> PostmortemDocument:
    """A document with nothing in it but `impact`, and an end marker on its
    timeline where `marked`."""
    return PostmortemDocument(
        root_cause=None,
        executive_summary=None,
        customer_loss_estimate=None,
        estimate_currency=None,
        engineer_minutes=None,
        responders=None,
        tokens_spent=None,
        assumptions=[],
        impact=impact,
        timeline=([TimelineEntry(at=DONT_CARE_MOMENT, who=None, text="dont care",
                                 marker=TimelineMarker.IMPACT_ENDS, kind=None, channel=None,
                                 rules_out="", may_rule_out=True, put_back="")]
                  if marked else []),
        deploys_reading=ChannelReading.READ,
        flags_reading=ChannelReading.READ,
        logs_reading=ChannelReading.READ
    )
