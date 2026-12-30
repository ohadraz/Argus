"""What the worker's process may not be started on, what it waits out, and what it
ends of.

How a run is taken, walked and settled is `orchestrator.worker`'s, and tested
there; how often a pass is made is `background_loop`'s.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest
from apps.worker.assembling import Configuration, Vendors
from apps.worker.process import fit_to_start_on, keep_taking_runs
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    dont_care_sleep,
    the_answer_was,
    the_error_mentioned,
    these_were_collected,
)
from core.stored import NewerShape
from incident_memory import IncidentMemorySettings
from llm_anthropic import context_window_of
from postgres import StoreError
from revenue_source.stripe_settings import StripeSettings

from apps_test.framework.assembling import a_configuration
from apps_test.framework.passes import (
    A_REFUSAL,
    MORE_THAN_THE_TRIES,
    THE_DATABASE_OUT_OF_REACH,
    TheCaseIsOver,
    passes_that_fail_with,
)
from apps_test.framework.repositories import SOME_OTHER_SERVICE, SOME_SERVICE, declaring

ANOTHER_EMBEDDING_MODEL = "kuki/another-embedding-model"


def _remembering(*, searching: bool) -> Configuration:
    """The process's settings, with memory on or off and embedded with another model
    than its floor was measured for."""
    return replace(a_configuration(), memory=as_handed(IncidentMemorySettings)(
        incident_memory_enabled=searching,
        incident_memory_embedding_model=ANOTHER_EMBEDDING_MODEL
    ))


def _watching_two_services() -> Configuration:
    return replace(a_configuration(), repository=declaring(SOME_SERVICE, SOME_OTHER_SERVICE))


def _reading_an_account(service_key: str = "") -> Vendors:
    """Every vendor as it is by default, but for a payment account that is read."""
    return replace(Vendors.read(as_handed), revenue=as_handed(StripeSettings)(
        stripe_api_key="sk_test_dont_care", stripe_service_key=service_key
    ))


@pytest.mark.unit
def test_the_worker_is_refused_a_token_bound_past_its_model_s_window() -> None:
    # Which bounds are refused is `test_assembling`'s. This holds that the start asks.
    vendors = Vendors.read(as_handed)
    the_model = vendors.model_settings.investigation_model
    as_read = a_configuration()
    settings = replace(as_read, investigation=as_read.investigation.model_copy(
        update={"investigation_max_tokens": context_window_of(the_model)}))

    Scenario() \
        .given(settings) \
        .when(attempting(lambda: fit_to_start_on(settings, vendors))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(the_model)
        ))


@pytest.mark.unit
def test_the_worker_is_refused_a_memory_searched_under_another_model_s_floor() -> None:
    # Which floors are refused is `test_floors`'s. This holds that the start asks.
    settings = _remembering(searching=True)

    Scenario() \
        .given(settings) \
        .when(attempting(lambda: fit_to_start_on(settings, Vendors.read(as_handed)))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"[{ANOTHER_EMBEDDING_MODEL}]")
        ))


@pytest.mark.unit
def test_the_worker_is_refused_several_services_whose_takings_are_one() -> None:
    # Which sources are refused is `test_services`'s. This holds that the start asks, and
    # of the takings a postmortem's loss is worked out from.
    settings = _watching_two_services()

    Scenario() \
        .given(settings) \
        .when(attempting(lambda: fit_to_start_on(settings, _reading_an_account()))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("STRIPE_API_KEY")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("settings", [
    pytest.param(a_configuration(), id="as-declared"),
    pytest.param(replace(a_configuration(), repository=declaring(SOME_SERVICE)),
                 id="one-service"),
    # It searches none, so there is no floor for the model to be held to.
    pytest.param(_remembering(searching=False), id="another-model-and-no-memory")
])
def test_what_the_worker_may_start_on_is_handed_back(settings: Configuration) -> None:
    vendors = Vendors.read(as_handed)

    Scenario() \
        .given(settings) \
        .when(lambda: fit_to_start_on(settings, vendors)) \
        .then(the_answer_was((settings, vendors)))


@pytest.mark.unit
@pytest.mark.parametrize("vendors", [
    # No account is read, so the takings of no two services are added together, and a
    # postmortem says its loss is unknown.
    pytest.param(lambda: Vendors.read(as_handed), id="no-account"),
    pytest.param(lambda: _reading_an_account(service_key="deployed_service"),
                 id="charges-that-name-their-service")
])
def test_the_worker_starts_on_several_services_whose_takings_are_never_mixed(
    vendors: Callable[[], Vendors]
) -> None:
    settings = _watching_two_services()

    Scenario() \
        .given(declared := vendors()) \
        .when(lambda: fit_to_start_on(settings, declared)) \
        .then(the_answer_was((settings, declared)))


@pytest.mark.unit
@pytest.mark.parametrize("met", [
    # A worker that ended of an outage would leave every incident after it in the
    # queue until something started it again.
    pytest.param(THE_DATABASE_OUT_OF_REACH, id="a-database-out-of-reach"),
    # During an upgrade the older worker meets rows of the newer one's, and nobody
    # is at fault: a worker of that release takes those runs, and this one the others.
    pytest.param(NewerShape("a row a newer Argus wrote"), id="a-row-a-newer-release-wrote")
])
def test_the_worker_waits_out_what_is_nobodys_fault(met: Exception) -> None:
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(the_passes := passes_that_fail_with(met, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_taking_runs(the_passes, pause=some_pause,
                                                  sleep=waited.take),
                         even=TheCaseIsOver)) \
        .then(all_of(
            an_error_was_raised(TheCaseIsOver),
            these_were_collected(waited, [some_pause] * MORE_THAN_THE_TRIES)
        ))


@pytest.mark.unit
def test_the_worker_ends_of_a_database_that_keeps_refusing_it() -> None:
    # Asked again it refuses again, and a worker that went on would take nothing
    # and look alive.
    dont_care_pause = 2.5

    Scenario() \
        .given(the_passes := passes_that_fail_with(A_REFUSAL, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_taking_runs(the_passes, pause=dont_care_pause,
                                                  sleep=dont_care_sleep),
                         even=TheCaseIsOver)) \
        .then(an_error_was_raised(StoreError))
