"""What a configuration must agree with itself about, and what a settings class
may carry.

Two questions, and they are not the same one asked twice. `Settings` holds the
kernel's own configuration - the target repository and the evidence windows -
and the relationships across the windows that have to admit each other are
checked in one place because no individual field can check them. Every other
module declares what it reads on `DeclaredSettings`, and the question there is
what a declaration cannot do once read. What a module's own settings hold is
tested in that module's suite, and what a vendor needs in its adapter's.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core.config import DeclaredSettings, Settings, TelemetrySettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

# The environment variable the service's source paths are read from - spelled
# out rather than imported, because the name a deployment's `.env` holds is the
# claim.
THE_SOURCE_PATHS = "SERVICE_SOURCE_PATHS"

# The change lookback's bound as `Settings` declares it, mirrored rather than
# read off the field: where the line is drawn is the claim.
THE_CHANGE_LOOKBACK_FLOOR = 0  # change_lookback_minutes: gt


@pytest.mark.unit
def test_a_max_log_window_narrower_than_the_derived_window_is_rejected() -> None:
    # The ceiling has to admit the window the server derives for itself, or
    # `get_log_lines` hands out a 40-minute derived window while refusing a
    # 40-minute explicit one.
    Scenario() \
        .given(
            some_lookback_minutes := 30,
            some_lookahead_minutes := 10,
            too_narrow_max_window := 30 + 10 - 1,
            dont_care_metrics_window_minutes := 360
        ) \
        .when(
            attempting(
                lambda: _SettingsAsHanded(
                    log_initial_lookback_minutes=some_lookback_minutes,
                    log_initial_lookahead_minutes=some_lookahead_minutes,
                    log_max_window_minutes=too_narrow_max_window,
                    metrics_window_minutes=dont_care_metrics_window_minutes
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("log_max_window_minutes")
            )
        )


@pytest.mark.unit
def test_a_metrics_window_narrower_than_the_max_log_window_is_rejected() -> None:
    # Metrics exist to locate an onset the log budget may not reach. A metrics
    # window no wider than the logs' can only confirm what the logs showed.
    Scenario() \
        .given(
            some_max_log_window_minutes := 180,
            some_lookback_minutes := 30,
            some_lookahead_minutes := 10,
            too_narrow_metrics_window := 180 - 1
        ) \
        .when(
            attempting(
                lambda: _SettingsAsHanded(
                    log_initial_lookback_minutes=some_lookback_minutes,
                    log_initial_lookahead_minutes=some_lookahead_minutes,
                    log_max_window_minutes=some_max_log_window_minutes,
                    metrics_window_minutes=too_narrow_metrics_window
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("metrics_window_minutes")
            )
        )


@pytest.mark.unit
def test_a_max_log_window_exactly_matching_the_derived_window_is_accepted() -> None:
    # The boundary the rejection above is drawn at. Equal is admitted: the
    # derived window fits, exactly, and nothing was withheld.
    Scenario() \
        .given(
            some_lookback_minutes := 30,
            some_lookahead_minutes := 10,
            max_window_exactly_the_derived_window := 30 + 10,
            dont_care_metrics_window_minutes := 360
        ) \
        .when(
            lambda: _SettingsAsHanded(
                log_initial_lookback_minutes=some_lookback_minutes,
                log_initial_lookahead_minutes=some_lookahead_minutes,
                log_max_window_minutes=max_window_exactly_the_derived_window,
                metrics_window_minutes=dont_care_metrics_window_minutes
            )
        ) \
        .then(
            _it_kept("log_max_window_minutes",
                     max_window_exactly_the_derived_window)
        )


@pytest.mark.unit
def test_a_non_positive_change_lookback_is_rejected() -> None:
    # A zero-length change window can contain no change, so the channel could
    # only ever report "nothing changed" - the answer it exists to stop Argus
    # giving for the wrong reason.
    Scenario() \
        .given(
            a_change_lookback_that_can_hold_nothing := THE_CHANGE_LOOKBACK_FLOOR
        ) \
        .when(
            attempting(
                lambda: _SettingsAsHanded(
                    change_lookback_minutes=a_change_lookback_that_can_hold_nothing
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("change_lookback_minutes")
            )
        )


@pytest.mark.unit
def test_a_change_lookback_of_one_minute_is_accepted() -> None:
    # The boundary the rejection above is drawn at, from the side a deployment
    # may choose. Only a log ceiling narrower than it lets a one-minute
    # lookback be wider than the ceiling, so every window is nothing - the one
    # configuration in which the field's own bound is the only one that
    # binds.
    Scenario() \
        .given(
            windows_of_nothing := THE_CHANGE_LOOKBACK_FLOOR,
            a_metrics_window_wider_than_them := THE_CHANGE_LOOKBACK_FLOOR + 1,
            a_change_lookback_of_one_minute := THE_CHANGE_LOOKBACK_FLOOR + 1
        ) \
        .when(
            lambda: _SettingsAsHanded(
                log_initial_lookback_minutes=windows_of_nothing,
                log_initial_lookahead_minutes=windows_of_nothing,
                log_max_window_minutes=windows_of_nothing,
                metrics_window_minutes=a_metrics_window_wider_than_them,
                change_lookback_minutes=a_change_lookback_of_one_minute
            )
        ) \
        .then(
            _it_kept("change_lookback_minutes", a_change_lookback_of_one_minute)
        )


@pytest.mark.unit
def test_a_change_lookback_no_wider_than_the_log_ceiling_is_rejected() -> None:
    # Change events exist to surface a cause the logs cannot reach. A change
    # window no wider than the log ceiling can only ever repeat what the log
    # window already showed.
    Scenario() \
        .given(
            some_max_log_window_minutes := 180,
            some_lookback_minutes := 30,
            some_lookahead_minutes := 10,
            dont_care_metrics_window_minutes := 360,
            too_narrow_change_lookback := 180
        ) \
        .when(
            attempting(
                lambda: _SettingsAsHanded(
                    log_initial_lookback_minutes=some_lookback_minutes,
                    log_initial_lookahead_minutes=some_lookahead_minutes,
                    log_max_window_minutes=some_max_log_window_minutes,
                    metrics_window_minutes=dont_care_metrics_window_minutes,
                    change_lookback_minutes=too_narrow_change_lookback
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("change_lookback_minutes")
            )
        )


@pytest.mark.unit
def test_declared_settings_cannot_be_edited_after_they_are_built() -> None:
    # Configuration is read at the top of a process. Settings that could be
    # edited on the way down would be a second way to configure Argus, and one
    # that nothing declares.
    class _SomeModulesSettings(DeclaredSettings):
        some_setting: int = 1

    Scenario() \
        .given(
            some_declared_settings := _SomeModulesSettings(),
            some_other_value := 2
        ) \
        .when(
            attempting(
                lambda: setattr(some_declared_settings, "some_setting", some_other_value)
            )
        ) \
        .then(
            an_error_was_raised(ValidationError)
        )


@pytest.mark.unit
def test_the_telemetry_settings_carry_where_signals_go_and_the_log_level() -> None:
    # What `telemetry` is handed at the top of every process: the
    # directory every signal is written under, the general OTLP backend and the
    # level below which nothing is logged - and nothing else, so that wiring the
    # exporters names no credential of any other tier.
    Scenario() \
        .given(
            the_telemetry_settings := TelemetrySettings
        ) \
        .when(
            lambda: the_telemetry_settings.model_construct()
        ) \
        .then(
            _it_carries_exactly({
                "telemetry_directory",
                "otel_exporter_otlp_endpoint",
                "otel_exporter_otlp_headers",
                "log_level"
            })
        )


@pytest.mark.unit
def test_telemetry_is_written_under_dot_telemetry_and_sent_nowhere_by_default() -> None:
    # The configuration a fresh checkout runs with: every signal on disk, in a
    # directory the repository ignores, and no backend - an empty endpoint is
    # what switches each one off. Read off the declared defaults rather than off
    # a `TelemetrySettings()`, which would read the developer's own `.env` and
    # fail the day somebody points theirs at a backend.
    Scenario() \
        .given(
            the_telemetry_settings := TelemetrySettings
        ) \
        .when(
            lambda: the_telemetry_settings.model_construct()
        ) \
        .then(
            _it_is(TelemetrySettings(
                telemetry_directory=".telemetry",
                otel_exporter_otlp_endpoint="",
                otel_exporter_otlp_headers="",
                log_level="INFO"
            ))
        )


def _it_kept(field: str, expected: object) -> Assertion[Settings]:
    """That a setting came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: Settings) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept


def _it_carries_exactly(field_names: set[str]) -> Assertion[DeclaredSettings]:
    """That the settings declare these fields and no others.

    Asserted as a whole set rather than field by field, because the claim is
    about what a consumer cannot reach: settings that grew an extra field would
    pass every check written about the ones they were supposed to have.
    """
    def carries_exactly(declared: DeclaredSettings) -> bool:
        carried = set(type(declared).model_fields)
        if carried != field_names:
            raise AssertionError(
                f"Expected the settings to carry exactly {sorted(field_names)}, "
                f"and they carry {sorted(carried)}."
            )

        return True

    return carries_exactly


def _it_is(expected: TelemetrySettings) -> Assertion[TelemetrySettings]:
    """That the settings hold exactly these values.

    Compared whole rather than field by field, so that a default nobody meant
    to change is reported beside the one the test was written about.
    """
    def it_is(declared: TelemetrySettings) -> bool:
        if declared != expected:
            raise AssertionError(
                f"Expected the telemetry settings {expected!r}, "
                f"and they are {declared!r}."
            )

        return True

    return it_is


@pytest.mark.unit
def test_an_environment_naming_the_service_source_paths_is_read(tmp_path: Path) -> None:
    some_paths = "src/io_shop,deploy"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"{THE_SOURCE_PATHS}={some_paths}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).service_source_paths) \
        .then(the_answer_was(some_paths))


class _SettingsAsHanded(Settings):
    """`Settings`, reading what a case hands over and nothing else - never the
    environment the suite runs in or a developer's `.env`, either of which
    could hold a window the case does not name, and the relationships across
    the windows are checked whichever of them a case names."""

    @classmethod
    def settings_customise_sources(cls,
                                   settings_cls: type[BaseSettings],
                                   init_settings: PydanticBaseSettingsSource,
                                   env_settings: PydanticBaseSettingsSource,
                                   dotenv_settings: PydanticBaseSettingsSource,
                                   file_secret_settings: PydanticBaseSettingsSource
                                   ) -> tuple[PydanticBaseSettingsSource, ...]:
        """What is handed over, and never the process's environment or a
        `.env`: every field a case does not name is its declared default."""
        return (init_settings,)


def _settings_read_from(env_file: Path) -> Settings:
    """The whole configuration as read from `env_file` alone - every validator
    inherited, and nothing from the environment the suite runs in."""
    class ReadFromThatFile(Settings):
        model_config = SettingsConfigDict(env_file=env_file)

        @classmethod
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
