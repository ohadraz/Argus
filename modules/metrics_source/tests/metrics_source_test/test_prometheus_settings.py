"""What the Prometheus adapter is told about where it answers.

The address a deployment configures and the label that tells its services apart
arrive intact, under the variables it sets them by. A composition root reads these
settings at the top of a process, so a variable they do not declare is a process
that does not start, or reads every service's metrics as one's. And a
label no Prometheus could carry is refused there, rather than by every query.
"""

from __future__ import annotations

from pathlib import Path
from typing import override

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from metrics_source.prometheus_settings import PrometheusSettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

DONT_CARE_ADDRESS = "http://dont-care:9090"


@pytest.mark.unit
def test_the_address_a_deployment_configures_is_the_one_the_source_is_given(
        tmp_path: Path) -> None:
    some_base_url = "http://some-prometheus:9090"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"PROMETHEUS_BASE_URL={some_base_url}\n", encoding="utf-8")

    Scenario() \
        .given(
            an_env_file
        ) \
        .when(
            lambda: _settings_read_from(an_env_file).prometheus_base_url
        ) \
        .then(
            the_answer_was(some_base_url)
        )


@pytest.mark.unit
@pytest.mark.parametrize("handed", [
    pytest.param({}, id="left-out"),
    pytest.param({"prometheus_base_url": ""}, id="left-empty")
])
def test_metrics_nobody_said_the_address_of_are_refused(handed: dict[str, str]) -> None:
    # Taken for the demo's, the process would start, and the first incident would
    # be what found out.
    Scenario() \
        .given(
            handed
        ) \
        .when(
            attempting(lambda: as_handed(PrometheusSettings).model_validate(handed))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("prometheus_base_url")
        ))


@pytest.mark.unit
def test_the_label_a_deployment_configures_is_the_one_the_source_is_given(
        tmp_path: Path) -> None:
    some_label = "namespace"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"PROMETHEUS_BASE_URL={DONT_CARE_ADDRESS}\n"
                           f"PROMETHEUS_SERVICE_LABEL={some_label}\n", encoding="utf-8")

    Scenario() \
        .given(
            an_env_file
        ) \
        .when(
            lambda: _settings_read_from(an_env_file).prometheus_service_label
        ) \
        .then(
            the_answer_was(some_label)
        )


@pytest.mark.unit
def test_a_deployment_that_names_no_label_tells_no_services_apart() -> None:
    Scenario() \
        .when(
            lambda: as_handed(PrometheusSettings)(
                prometheus_base_url=DONT_CARE_ADDRESS
            ).prometheus_service_label
        ) \
        .then(
            the_answer_was("")
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_name_no_label_has", [
    pytest.param("name space", id="a-space"),
    pytest.param("kubernetes.io/name", id="a-kubernetes-label"),
    pytest.param("1st", id="a-digit-first"),
    pytest.param('namespace="x",job', id="a-matcher")
])
def test_a_name_prometheus_gives_no_label_is_refused(a_name_no_label_has: str) -> None:
    # Refused as the process starts: taken, every query of the first incident
    # would be one Prometheus cannot parse.
    Scenario() \
        .when(
            attempting(lambda: as_handed(PrometheusSettings)(
                prometheus_base_url=DONT_CARE_ADDRESS,
                prometheus_service_label=a_name_no_label_has
            ))
        ) \
        .then(
            an_error_was_raised(ValidationError)
        )


@pytest.mark.unit
def test_metrics_with_no_label_are_said_to_tell_no_services_apart() -> None:
    # Named by the variable, which is what whoever is refused a start looks for.
    the_variable_that_tells_them_apart = "PROMETHEUS_SERVICE_LABEL"

    Scenario() \
        .given(
            settings := as_handed(PrometheusSettings)(prometheus_base_url=DONT_CARE_ADDRESS,
                                                      prometheus_service_label="")
        ) \
        .when(lambda: settings.why_it_tells_no_services_apart) \
        .then(_it_says(the_variable_that_tells_them_apart))


@pytest.mark.unit
def test_a_label_leaves_nothing_to_say_against_several_services() -> None:
    Scenario() \
        .given(
            settings := as_handed(PrometheusSettings)(prometheus_base_url=DONT_CARE_ADDRESS,
                                                      prometheus_service_label="namespace")
        ) \
        .when(lambda: settings.why_it_tells_no_services_apart) \
        .then(the_answer_was(None))


def _it_says(expected: str) -> Assertion[str | None]:
    def assertion(said: str | None) -> bool:
        if said is None or expected not in said:
            raise AssertionError(f"Expected [{expected}] said, got [{said}].")

        return True

    return assertion


def _settings_read_from(env_file: Path) -> PrometheusSettings:
    """The adapter's settings as read from `env_file` alone - everything else
    inherited, and nothing from the environment the suite runs in."""
    class ReadFromThatFile(PrometheusSettings):
        model_config = SettingsConfigDict(env_file=env_file)

        @classmethod
        @override
        def settings_customise_sources(cls,
                                       settings_cls: type[BaseSettings],
                                       init_settings: PydanticBaseSettingsSource,
                                       env_settings: PydanticBaseSettingsSource,
                                       dotenv_settings: PydanticBaseSettingsSource,
                                       file_secret_settings: PydanticBaseSettingsSource
                                       ) -> tuple[PydanticBaseSettingsSource, ...]:
            """What is handed over and what the file says, and never the
            process's own environment - which on a CI runner already names a
            repository, an API and more of its own, and would outrank the file."""
            return init_settings, dotenv_settings

    return ReadFromThatFile()
