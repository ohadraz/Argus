"""What the read tier's root decides that nothing below it can: whose log it is that
one address serves, and what this tier may not be started on.

What the tools answer is `read_mcp_server`'s and each source's is its own. Which
services there are is the deployment's declaration, read where the process starts.
"""

from __future__ import annotations

import pytest
from apps.read_mcp import (
    DeclaredForTheTier,
    fit_to_start_on,
    the_one_service_declared,
)
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from log_source.target_service import TargetServiceLogSettings
from metrics_source.prometheus_settings import PrometheusSettings
from repository_index import IndexSettings
from target_repository import CodeSearch, RepositorySettings

from apps_test.framework.repositories import SOME_OTHER_SERVICE, SOME_SERVICE, declaring

DONT_CARE_ADDRESS = "http://dont-care:8080"

ANOTHER_EMBEDDING_MODEL = "kuki/another-embedding-model"


@pytest.mark.unit
def test_the_one_service_declared_is_whose_a_source_serving_one_must_be() -> None:
    Scenario() \
        .given(settings := declaring(SOME_SERVICE)) \
        .when(lambda: the_one_service_declared(settings)) \
        .then(the_answer_was(SOME_SERVICE))


@pytest.mark.unit
@pytest.mark.parametrize("services", [
    pytest.param((), id="none"),
    pytest.param((SOME_SERVICE, SOME_OTHER_SERVICE), id="several")
])
def test_a_declaration_of_none_or_of_several_names_no_one_service(
    services: tuple[str, ...]
) -> None:
    # With none, nobody has said whose the log is; with several, nothing says
    # which of them. Either way a name handed on would be a guess.
    Scenario() \
        .given(settings := declaring(*services)) \
        .when(lambda: the_one_service_declared(settings)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_the_tier_is_refused_several_services_its_own_sources_read_as_one() -> None:
    # The rule is `test_services`'s. This one holds that the tier's start asks it, and
    # of the log and the metrics it is about to read through.
    Scenario() \
        .given(a_deployment := _declared(declaring(SOME_SERVICE, SOME_OTHER_SERVICE))) \
        .when(attempting(lambda: fit_to_start_on(a_deployment))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("TARGET_SERVICE_URL"),
            the_error_mentioned("PROMETHEUS_SERVICE_LABEL")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("searching", [CodeSearch.MEANING, CodeSearch.BOTH])
def test_the_tier_is_refused_an_index_searched_under_another_model_s_floor(
    searching: CodeSearch
) -> None:
    Scenario() \
        .given(a_deployment := _declared(declaring(SOME_SERVICE, searching=searching),
                                         embedded_with=ANOTHER_EMBEDDING_MODEL)) \
        .when(attempting(lambda: fit_to_start_on(a_deployment))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"[{ANOTHER_EMBEDDING_MODEL}]")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("searching", "embedded_with"), [
    pytest.param(CodeSearch.BOTH, None, id="as-declared"),
    # It keeps no index, so there is no floor for the model to be held to.
    pytest.param(CodeSearch.GREP, ANOTHER_EMBEDDING_MODEL, id="another-model-and-no-index")
])
def test_what_the_tier_may_start_on_is_handed_back(
    searching: CodeSearch, embedded_with: str | None
) -> None:
    Scenario() \
        .given(a_deployment := _declared(declaring(SOME_SERVICE, searching=searching),
                                         embedded_with=embedded_with)) \
        .when(lambda: fit_to_start_on(a_deployment)) \
        .then(the_answer_was(a_deployment))


def _declared(repository: RepositorySettings,
              *, embedded_with: str | None = None) -> DeclaredForTheTier:
    """A deployment that declares these repositories, its index embedded with that
    model where one is named, and everything else as it is by default."""
    named = {} if embedded_with is None else {"repository_index_embedding_model": embedded_with}

    return DeclaredForTheTier(repository=repository,
                              logs=as_handed(TargetServiceLogSettings)(
                                  target_service_url=DONT_CARE_ADDRESS
                              ),
                              prometheus=as_handed(PrometheusSettings)(
                                  prometheus_base_url=DONT_CARE_ADDRESS
                              ),
                              index=as_handed(IndexSettings).model_validate(named))
