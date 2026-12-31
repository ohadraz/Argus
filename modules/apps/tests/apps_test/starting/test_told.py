"""Processes told differently of what they share are refused a start, and a memory filled
under another model is said.

Which processes are asked, and that one not up is waited for, is the worker's root's.
"""

from __future__ import annotations

import logging

import pytest
from apps.starting.told import (
    told_the_same,
    warn_where_memory_is_filled_with_another_model,
    what_a_process_was_told,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    one_record_was_logged,
    the_answer_was,
    the_error_mentioned,
)
from deployment_platform import DeployedService, DeployedServiceSettings
from evidence_contract import EvidenceWindows

from apps_test.framework.repositories import SOME_OTHER_SERVICE, SOME_SERVICE, declaring

SOME_MODEL = "kuki/an-embedding-model"
ANOTHER_MODEL = "buki/an-embedding-model"


@pytest.mark.unit
def test_two_processes_with_different_limits_are_refused_saying_who_was_told_what() -> None:
    # Started, the narrower one cuts every window the other asks for as whole.
    a_wide_window = 360
    a_narrow_window = 240

    Scenario() \
        .given(said := {
            "the worker": what_a_process_was_told(_reading_metrics_over(a_wide_window)),
            "the read tier": what_a_process_was_told(_reading_metrics_over(a_narrow_window))
        }) \
        .when(attempting(lambda: told_the_same(said))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"METRICS_WINDOW_MINUTES is {a_wide_window} to the worker and "
                                f"{a_narrow_window} to the read tier")
        ))


@pytest.mark.unit
def test_every_fact_told_differently_is_named_at_once() -> None:
    # A deployment told of one and then of the next corrects its environment twice.
    Scenario() \
        .given(said := {
            "the read tier": what_a_process_was_told(declaring(SOME_SERVICE),
                                                     _deploying(SOME_SERVICE)),
            "the write tier": what_a_process_was_told(declaring(SOME_OTHER_SERVICE),
                                                      _deploying(SOME_OTHER_SERVICE))
        }) \
        .when(attempting(lambda: told_the_same(said))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("TARGET_REPOSITORIES"),
            the_error_mentioned("DEPLOYED_SERVICES")
        ))


@pytest.mark.unit
def test_processes_told_the_same_start() -> None:
    # The services in another order are the same services, and what one process alone was
    # told is compared with nothing.
    Scenario() \
        .given(said := {
            "the read tier": what_a_process_was_told(declaring(SOME_SERVICE, SOME_OTHER_SERVICE),
                                                     as_handed(EvidenceWindows)()),
            "the write tier": what_a_process_was_told(declaring(SOME_OTHER_SERVICE, SOME_SERVICE),
                                                      _deploying(SOME_SERVICE))
        }) \
        .when(attempting(lambda: told_the_same(said))) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_memory_searched_with_a_model_nothing_was_filed_under_is_said(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Every search of it answers that nothing alike was seen, and looks like an answer.
    Scenario() \
        .given(caplog) \
        .when(lambda: warn_where_memory_is_filled_with_another_model(SOME_MODEL,
                                                                     {ANOTHER_MODEL})) \
        .then(one_record_was_logged(
            caplog, "apps.starting.told", logging.WARNING,
            "memory is searched with a model that nothing was filed under"
        ))


@pytest.mark.unit
@pytest.mark.parametrize("filled_with", [
    pytest.param({SOME_MODEL}, id="its-own-model"),
    pytest.param({SOME_MODEL, ANOTHER_MODEL}, id="its-own-and-one-before-it"),
    pytest.param(set(), id="nothing-remembered-yet")
])
def test_a_memory_filled_as_it_is_searched_is_said_nothing_of(
    caplog: pytest.LogCaptureFixture, filled_with: set[str]
) -> None:
    Scenario() \
        .given(caplog) \
        .when(lambda: warn_where_memory_is_filled_with_another_model(SOME_MODEL, filled_with)) \
        .then(_nothing_was_logged(caplog))


def _reading_metrics_over(minutes: int) -> EvidenceWindows:
    return as_handed(EvidenceWindows)(metrics_window_minutes=minutes)


def _deploying(service: str) -> DeployedServiceSettings:
    return as_handed(DeployedServiceSettings)(
        deployed_services=(DeployedService(service=service, application=f"prod-{service}"),)
    )


def _nothing_was_logged(caplog: pytest.LogCaptureFixture) -> Assertion[None]:
    def assertion(dont_care_answer: None) -> bool:
        if caplog.records:
            raise AssertionError(f"Expected nothing logged, got {caplog.messages}.")

        return True

    return assertion
