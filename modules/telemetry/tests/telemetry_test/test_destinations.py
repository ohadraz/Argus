"""Which backends a process sends its telemetry to, besides the files.

The general OTLP backend, which receives every signal, off until it is
configured; and whatever vendor's backend the process's root hands over beside
it (`telemetry.langfuse` says Langfuse's). Both may be on at once, and then a
trace reaches both - deliberately, so each backend holds the whole picture on
its own.

What is under test is the decision, not the sending: which signal goes where,
to which URL, carrying which headers. The URLs are the part worth pinning. The
general endpoint is a base that each signal's path is appended to, as OTel's own
`OTEL_EXPORTER_OTLP_ENDPOINT` is, and an exporter handed a URL uses it exactly
as written, so a missing path segment is a backend that answers every export
with a 404.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, as_handed, the_answer_was
from core import TelemetrySettings
from telemetry import Destination, Signal, destinations_for
from telemetry.destinations import headers_skipped

DONT_CARE_DIRECTORY = "telemetry"


@pytest.mark.unit
def test_nothing_configured_sends_nothing_anywhere() -> None:
    # The default, and the one every fresh checkout runs with. The files are
    # written regardless; this is about everything else, and everything else
    # is nothing.
    Scenario() \
        .given(
            settings_naming_no_backend := _settings()
        ) \
        .when(
            lambda: destinations_for(settings_naming_no_backend, also=())
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_a_general_backend_receives_every_signal_at_its_own_path() -> None:
    # One base URL, three signals, each at the path OTLP/HTTP gives it. The
    # headers are OTel's own format - comma-separated pairs - and arrive with
    # every signal, since they are where the backend's credential goes.
    some_endpoint = "http://collector.example:4318"
    some_headers = {"x-api-key": "some-key", "x-team": "argus"}

    Scenario() \
        .given(
            settings_naming_a_general_backend := _settings(
                otel_exporter_otlp_endpoint=some_endpoint,
                otel_exporter_otlp_headers="x-api-key=some-key,x-team=argus"
            )
        ) \
        .when(
            lambda: destinations_for(settings_naming_a_general_backend, also=())
        ) \
        .then(
            the_answer_was([
                Destination(signal=Signal.TRACES,
                            endpoint=f"{some_endpoint}/v1/traces",
                            headers=some_headers),
                Destination(signal=Signal.METRICS,
                            endpoint=f"{some_endpoint}/v1/metrics",
                            headers=some_headers),
                Destination(signal=Signal.LOGS,
                            endpoint=f"{some_endpoint}/v1/logs",
                            headers=some_headers)
            ])
        )


@pytest.mark.unit
def test_a_vendors_backend_handed_over_is_sent_to_after_the_general_one() -> None:
    # The overlap is the point rather than an accident: each backend holds a
    # walk's whole trace, so neither is half a picture of an incident. The
    # general backend first, then the vendor's, which is the order a reader of
    # the configuration meets them in.
    some_endpoint = "http://collector.example:4318"
    some_vendors_traces = Destination(signal=Signal.TRACES,
                                      endpoint="https://some-vendor.example/traces",
                                      headers={})

    Scenario() \
        .given(
            settings_naming_a_general_backend := _settings(
                otel_exporter_otlp_endpoint=some_endpoint
            )
        ) \
        .when(
            lambda: [
                destination.endpoint
                for destination in destinations_for(settings_naming_a_general_backend,
                                                    also=[some_vendors_traces])
                if destination.signal is Signal.TRACES
            ]
        ) \
        .then(
            the_answer_was([
                f"{some_endpoint}/v1/traces",
                some_vendors_traces.endpoint
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize("configured, skipped", [
    pytest.param("x-team=argus,Authorization:Basic abc", [2], id="no-equals-sign"),
    pytest.param("Authorization:Basic YWJj=,x-team=argus", [1],
                 id="an-equals-sign-in-the-value-alone"),
    pytest.param("c29tZS1zZWNyZXQ=,x-team=argus", [1], id="a-credential-alone-padded-by-one"),
    pytest.param("c29tZS1zZWNyZQ==,x-team=argus", [1], id="a-credential-alone-padded-by-two"),
    pytest.param("=abc", [1], id="no-name"),
    pytest.param("x-team=argus, x-api-key=a=b,", [], id="all-read-and-a-comma-at-the-end"),
    pytest.param("", [], id="none-configured")
])
def test_a_header_that_is_no_name_and_value_is_skipped_and_told_by_its_place(
        configured: str, skipped: list[int]) -> None:
    # By its place, because its words may be the credential itself.
    Scenario() \
        .when(
            lambda: headers_skipped(configured)
        ) \
        .then(
            the_answer_was(skipped)
        )


@pytest.mark.unit
def test_a_credential_typed_with_a_colon_is_never_taken_for_a_header_s_name() -> None:
    # The padding of a Basic credential ends in an equals sign, so the pair does split:
    # what stands before it is the credential, and a header's name is what a log says.
    Scenario() \
        .given(
            settings_with_a_header_typed_wrong := _settings(
                otel_exporter_otlp_endpoint="http://collector.example:4318",
                otel_exporter_otlp_headers="Authorization:Basic YWJj="
            )
        ) \
        .when(
            lambda: [destination.headers for destination
                     in destinations_for(settings_with_a_header_typed_wrong, also=())]
        ) \
        .then(
            the_answer_was([{}, {}, {}])
        )


@pytest.mark.unit
@pytest.mark.parametrize("headers, said", [
    pytest.param({"x-team": "some-team", "authorization": "some-credential"},
                 "traces to http://collector.example/v1/traces "
                 "with ['authorization', 'x-team']", id="headers"),
    pytest.param({}, "traces to http://collector.example/v1/traces with no header",
                 id="no-header")
])
def test_a_destination_is_said_with_no_password_and_its_headers_by_name(
        headers: dict[str, str], said: str) -> None:
    Scenario() \
        .given(
            a_destination := Destination(
                signal=Signal.TRACES,
                endpoint="http://some-user:some-password@collector.example/v1/traces",
                headers=headers
            )
        ) \
        .when(
            lambda: a_destination.said
        ) \
        .then(
            the_answer_was(said)
        )


def _settings(otel_exporter_otlp_endpoint: str = "",
              otel_exporter_otlp_headers: str = "") -> TelemetrySettings:
    return as_handed(TelemetrySettings)(
        telemetry_directory=DONT_CARE_DIRECTORY,
        otel_exporter_otlp_endpoint=otel_exporter_otlp_endpoint,
        otel_exporter_otlp_headers=otel_exporter_otlp_headers,
        log_level="INFO"
    )
