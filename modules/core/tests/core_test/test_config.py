"""What a declaration of settings cannot do once read, and what the kernel's own
carries.

Every package declares what it reads on `DeclaredSettings`, so what holds of the
base holds of all of them. The one declaration the kernel makes itself is where
every process's signals go (`TelemetrySettings`). What a package's own settings
hold is tested in that package's suite, and what a vendor needs in its
adapter's.
"""
from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    as_handed,
    attempting,
)
from core.config import DeclaredSettings, TelemetrySettings
from pydantic import ValidationError


@pytest.mark.unit
def test_declared_settings_cannot_be_edited_after_they_are_built() -> None:
    # Configuration is read at the top of a process. Settings that could be
    # edited on the way down would be a second way to configure Argus, and one
    # that nothing declares.
    class _SomeModulesSettings(DeclaredSettings):
        some_setting: int = 1

    Scenario() \
        .given(
            some_declared_settings := as_handed(_SomeModulesSettings)(),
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
    # what switches each one off. Read off the declared defaults, handed nothing,
    # rather than off a `TelemetrySettings()`, which would read the developer's
    # own `.env` and fail the day somebody points theirs at a backend.
    Scenario() \
        .given(
            the_telemetry_settings := as_handed(TelemetrySettings)
        ) \
        .when(
            lambda: the_telemetry_settings()
        ) \
        .then(
            _it_is(as_handed(TelemetrySettings)(
                telemetry_directory=".telemetry",
                otel_exporter_otlp_endpoint="",
                otel_exporter_otlp_headers="",
                log_level="INFO"
            ))
        )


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
