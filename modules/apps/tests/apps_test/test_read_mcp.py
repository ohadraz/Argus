"""What the read tier's root decides that nothing below it can: whose log it is that
one address serves, whether several services can be told apart at all, and what this
tier may not be started on.

What the tools answer is `read_mcp_server`'s and each source's is its own. Which
services there are is the deployment's declaration, read where the process starts.
"""

from __future__ import annotations

import pytest
from apps.read_mcp import (
    DeclaredForTheTier,
    each_service_read_alone,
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
from target_repository import CodeSearch, DeclaredRepository, RepositorySettings

SOME_SERVICE = "kukibuki-service"
SOME_OTHER_SERVICE = "shuki-service"

SOME_REASON = "the kuki log is one service's"
SOME_OTHER_REASON = "the buki metrics carry no name"
A_SOURCE_THAT_TELLS_THEM_APART = None

ANOTHER_EMBEDDING_MODEL = "kuki/another-embedding-model"


@pytest.mark.unit
def test_the_one_service_declared_is_whose_a_source_serving_one_must_be() -> None:
    Scenario() \
        .given(settings := _declaring(SOME_SERVICE)) \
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
        .given(settings := _declaring(*services)) \
        .when(lambda: the_one_service_declared(settings)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_several_services_read_as_one_refuse_the_start_saying_every_reason() -> None:
    # Started, an incident on one would be investigated on both, and nothing it
    # published would say so. Every reason at once, since a deployment told of one
    # and then of the next corrects its environment twice.
    where_the_services_are_declared = "TARGET_REPOSITORIES"

    Scenario() \
        .given(settings := _declaring(SOME_SERVICE, SOME_OTHER_SERVICE)) \
        .when(attempting(lambda: each_service_read_alone(
            settings, SOME_REASON, A_SOURCE_THAT_TELLS_THEM_APART, SOME_OTHER_REASON
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(where_the_services_are_declared),
            the_error_mentioned(f"[{SOME_SERVICE}], [{SOME_OTHER_SERVICE}]"),
            the_error_mentioned(SOME_REASON),
            the_error_mentioned(SOME_OTHER_REASON)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("services", "reasons"), [
    pytest.param((), (SOME_REASON,), id="no-service"),
    pytest.param((SOME_SERVICE,), (SOME_REASON, SOME_OTHER_REASON), id="one-service"),
    pytest.param((SOME_SERVICE, SOME_OTHER_SERVICE),
                 (A_SOURCE_THAT_TELLS_THEM_APART, A_SOURCE_THAT_TELLS_THEM_APART),
                 id="several-told-apart")
])
def test_a_deployment_that_mixes_no_services_starts(
    services: tuple[str, ...], reasons: tuple[str | None, ...]
) -> None:
    Scenario() \
        .given(settings := _declaring(*services)) \
        .when(attempting(lambda: each_service_read_alone(settings, *reasons))) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_the_tier_is_refused_several_services_its_own_sources_read_as_one() -> None:
    # The rule has cases of its own above. This one holds that the tier's start asks
    # it, and of the log and the metrics it is about to read through.
    Scenario() \
        .given(a_deployment := _declared(_declaring(SOME_SERVICE, SOME_OTHER_SERVICE))) \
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
        .given(a_deployment := _declared(_declaring(SOME_SERVICE, searching=searching),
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
        .given(a_deployment := _declared(_declaring(SOME_SERVICE, searching=searching),
                                         embedded_with=embedded_with)) \
        .when(lambda: fit_to_start_on(a_deployment)) \
        .then(the_answer_was(a_deployment))


def _declared(repository: RepositorySettings,
              *, embedded_with: str | None = None) -> DeclaredForTheTier:
    """A deployment that declares these repositories, its index embedded with that
    model where one is named, and everything else as it is by default."""
    named = {} if embedded_with is None else {"repository_index_embedding_model": embedded_with}

    return DeclaredForTheTier(repository=repository,
                              logs=as_handed(TargetServiceLogSettings)(),
                              prometheus=as_handed(PrometheusSettings)(),
                              index=as_handed(IndexSettings).model_validate(named))


def _declaring(*services: str,
               searching: CodeSearch = CodeSearch.BOTH) -> RepositorySettings:
    """A deployment that declares these services, each in a repository of its own,
    and searches their code this way."""
    return as_handed(RepositorySettings)(code_search=searching, target_repositories=tuple(
        DeclaredRepository(service=service, repository=f"some-owner/{service}",
                           deployed_branch="main", source_paths=(),
                           test_files=("test_*.py",))
        for service in services
    ))
