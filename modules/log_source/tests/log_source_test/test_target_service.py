"""The service's logs, as the demo Target Service serves them.

What the adapter decides is where it asks, how the lines it is served make up what
the service logged, and what it does with an answer that is not one. The address
is the deployment's and the route the service's, and a service answering an error
must arrive as a failure - never as a service that wrote nothing, which a reader
would take for a quiet incident.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any, override
from unittest.mock import Mock

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    on_a_small_stack,
    the_answer_was,
    the_error_left_out,
    the_error_mentioned,
    the_logged_error_left_out,
)
from evidence_contract import LogEntry
from log_source import LogSource, LogSourceUnavailable
from log_source.target_service import LOGS_PATH, TargetServiceLogs, TargetServiceLogSettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from log_source_test.framework.target_service_world import (
    Answers,
    a_service_answering,
    a_service_holding,
    a_service_nothing_reaches,
)

SOME_ADDRESS = "http://target.invalid"
# A host with an empty label, which no name can be spelled as: the client takes the
# URL, and fails to encode the host only as it dials.
AN_ADDRESS_WHOSE_HOST_CANNOT_BE_SPELLED = "http://target..invalid"
SOME_LINES = ("2026-11-25T09:00:00Z INFO GET /account 200",
              "2026-11-25T09:00:01Z ERROR GET /account 500")
SOME_SERVICE = "kukibuki-service"
SOME_OTHER_SERVICE = "shuki-service"
DONT_CARE_SERVICE = "dont-care-service"
# A window with every line here inside it.
SOME_START = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
SOME_END = SOME_START + timedelta(minutes=30)

A_STAMPED_LINE = "2026-11-25T09:00:00Z ERROR target-service: request failed"
A_LATER_STAMPED_LINE = "2026-11-25T09:00:01Z INFO target-service: request succeeded"
A_LINE_WITH_NO_STAMP = "Traceback (most recent call last):"
ANOTHER_LINE_WITH_NO_STAMP = "ZeroDivisionError: division by zero"


@pytest.mark.unit
def test_the_logs_are_asked_for_at_the_address_the_deployment_configured() -> None:
    Scenario() \
        .given(service := Mock(wraps=a_service_holding(SOME_LINES))) \
        .given(fetch := TargetServiceLogs(
            _some_settings(SOME_ADDRESS), transport=httpx2.MockTransport(service),
            written_by=SOME_SERVICE)) \
        .when(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(_the_url_asked_for(service, f"{SOME_ADDRESS}{LOGS_PATH}"))


@pytest.mark.unit
@pytest.mark.parametrize("an_error_status", [
    pytest.param(HTTPStatus.NOT_FOUND, id="404"),
    pytest.param(HTTPStatus.INTERNAL_SERVER_ERROR, id="500"),
    pytest.param(HTTPStatus.SERVICE_UNAVAILABLE, id="503")
])
def test_a_service_answering_an_error_status_is_unavailable_not_an_empty_log(
    an_error_status: HTTPStatus
) -> None:
    # "Could not ask" must never arrive as "it wrote nothing": a quiet window is
    # evidence. The
    # body is the lines, so only the status can be what refuses them.
    Scenario() \
        .given(fetch := TargetServiceLogs(
            _some_settings(),
            transport=httpx2.MockTransport(a_service_answering(list(SOME_LINES), an_error_status)),
            written_by=SOME_SERVICE
        )) \
        .when(attempting(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(all_of(
            an_error_was_raised(LogSourceUnavailable),
            # And not in the HTTP library's sentence, which says the address again.
            the_error_mentioned(f"the Target Service answered {an_error_status.value} "
                                f"{an_error_status.phrase}"),
            the_error_left_out("for url")
        ))


@pytest.mark.unit
def test_a_service_nobody_answers_for_is_unavailable_and_says_why() -> None:
    Scenario() \
        .given(fetch := TargetServiceLogs(
            _some_settings(), transport=httpx2.MockTransport(a_service_nothing_reaches()),
            written_by=SOME_SERVICE)) \
        .when(attempting(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(all_of(
            an_error_was_raised(LogSourceUnavailable),
            the_error_mentioned("could not be read: connection refused")
        ))


@pytest.mark.unit
def test_an_address_whose_host_cannot_be_spelled_is_unavailable() -> None:
    # A deployment's typo, refused by the client before anything is asked - and
    # still a failure to get the lines, so still the port's.
    Scenario() \
        .given(fetch := TargetServiceLogs(
            _some_settings(AN_ADDRESS_WHOSE_HOST_CANNOT_BE_SPELLED), written_by=SOME_SERVICE)) \
        .when(attempting(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(an_error_was_raised(LogSourceUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("some_body", [
    pytest.param({"lines": list(SOME_LINES)}, id="an-object"),
    pytest.param([len(SOME_LINES), len(SOME_LINES[0])], id="a-list-of-numbers")
])
def test_a_body_that_is_not_a_list_of_lines_is_unavailable_not_lines(some_body: object) -> None:
    # The port promises lines or a failure. A body of any other shape, handed
    # on, would be taken for the lines the service wrote.
    Scenario() \
        .given(fetch := TargetServiceLogs(
            _some_settings(), transport=httpx2.MockTransport(a_service_answering(some_body)),
            written_by=SOME_SERVICE)) \
        .when(attempting(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(an_error_was_raised(LogSourceUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize(("body", "kind"), [
    pytest.param("<html>login</html>", "JSONDecodeError", id="a-page"),
    # Lists inside lists, past what the parser follows, which it says by no `ValueError`.
    pytest.param("[" * 100_000, "RecursionError", id="nested-too-deep-to-parse")
])
def test_a_body_that_is_not_json_is_said_to_be_no_list_of_lines(
    body: str, kind: str
) -> None:
    # A login page answered 200. The service was reached; what it said is no
    # lines.
    Scenario() \
        .given(fetch := TargetServiceLogs(
            _some_settings(),
            transport=httpx2.MockTransport(
                lambda dont_care: httpx2.Response(HTTPStatus.OK, text=body)
            ),
            written_by=SOME_SERVICE
        )) \
        .when(attempting(on_a_small_stack(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END)))) \
        .then(all_of(
            an_error_was_raised(LogSourceUnavailable),
            the_error_mentioned(f"are not a list of lines: {kind}: ")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("service", "asked_about"), [
    pytest.param(a_service_nothing_reaches(), SOME_SERVICE, id="nobody-answers"),
    pytest.param(lambda dont_care: httpx2.Response(
        HTTPStatus.OK, text="<html>login</html>"
    ), SOME_SERVICE, id="a-page"),
    pytest.param(lambda dont_care: httpx2.Response(
        HTTPStatus.UNAUTHORIZED
    ), SOME_SERVICE, id="an-error-status"),
    pytest.param(a_service_answering({"no": "lines"}), SOME_SERVICE, id="no-lines"),
    pytest.param(a_service_holding(SOME_LINES), SOME_OTHER_SERVICE, id="another-s")
])
def test_no_failure_says_the_password_in_the_service_s_address(
    service: Answers, asked_about: str
) -> None:
    some_password = "kuki-password"
    settings = _some_settings(f"http://bobi:{some_password}@target.invalid")

    Scenario() \
        .given(fetch := TargetServiceLogs(
            settings, transport=httpx2.MockTransport(service), written_by=SOME_SERVICE)) \
        .when(attempting(lambda: fetch(asked_about, SOME_START, SOME_END))) \
        .then(all_of(
            an_error_was_raised(LogSourceUnavailable),
            the_error_mentioned(f"[http://target.invalid{LOGS_PATH}]"),
            the_error_left_out(some_password),
            the_logged_error_left_out(some_password)
        ))


@pytest.mark.unit
def test_a_line_with_no_time_belongs_to_the_entry_above_it() -> None:
    # The service stamps what it logs once, at the start, and an error's
    # traceback runs on for as many lines as it needs.
    some_lines = (A_STAMPED_LINE, A_LINE_WITH_NO_STAMP, ANOTHER_LINE_WITH_NO_STAMP,
                  A_LATER_STAMPED_LINE)

    Scenario() \
        .given(fetch := _a_source_over(some_lines)) \
        .when(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([
            LogEntry(at=_the_stamp_of(A_STAMPED_LINE),
                     text="\n".join((_what_follows_the_stamp_of(A_STAMPED_LINE),
                                     A_LINE_WITH_NO_STAMP, ANOTHER_LINE_WITH_NO_STAMP))),
            LogEntry(at=_the_stamp_of(A_LATER_STAMPED_LINE),
                     text=_what_follows_the_stamp_of(A_LATER_STAMPED_LINE))
        ]))


@pytest.mark.unit
def test_each_line_ahead_of_the_first_time_is_an_entry_nothing_dates() -> None:
    # A log whose oldest lines were rotated away can begin halfway through an
    # entry, and nothing says how many entries those lines were.
    some_lines = (A_LINE_WITH_NO_STAMP, ANOTHER_LINE_WITH_NO_STAMP, A_STAMPED_LINE)

    Scenario() \
        .given(fetch := _a_source_over(some_lines)) \
        .when(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([
            LogEntry(at=None, text=A_LINE_WITH_NO_STAMP),
            LogEntry(at=None, text=ANOTHER_LINE_WITH_NO_STAMP),
            LogEntry(at=_the_stamp_of(A_STAMPED_LINE),
                     text=_what_follows_the_stamp_of(A_STAMPED_LINE))
        ]))


@pytest.mark.unit
def test_a_traceback_stays_with_its_line_in_a_log_that_begins_halfway_through_an_entry() -> None:
    some_lines = (ANOTHER_LINE_WITH_NO_STAMP, A_STAMPED_LINE, A_LINE_WITH_NO_STAMP)

    Scenario() \
        .given(fetch := _a_source_over(some_lines)) \
        .when(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([
            LogEntry(at=None, text=ANOTHER_LINE_WITH_NO_STAMP),
            LogEntry(at=_the_stamp_of(A_STAMPED_LINE),
                     text="\n".join((_what_follows_the_stamp_of(A_STAMPED_LINE),
                                     A_LINE_WITH_NO_STAMP)))
        ]))


@pytest.mark.unit
def test_a_traceback_stays_outside_with_the_line_outside_the_window() -> None:
    # Cut line by line, a window opening just after an error would begin with
    # the error's traceback, dated by nothing.
    just_after_the_error = _the_stamp_of(A_STAMPED_LINE) + timedelta(seconds=1)
    some_lines = (A_STAMPED_LINE, A_LINE_WITH_NO_STAMP, A_LATER_STAMPED_LINE)

    Scenario() \
        .given(fetch := _a_source_over(some_lines)) \
        .when(lambda: fetch(SOME_SERVICE, just_after_the_error, SOME_END)) \
        .then(the_answer_was([
            LogEntry(at=_the_stamp_of(A_LATER_STAMPED_LINE),
                     text=_what_follows_the_stamp_of(A_LATER_STAMPED_LINE))
        ]))


@pytest.mark.unit
def test_a_line_that_opens_with_a_date_alone_says_no_time() -> None:
    # Python's own default format parts the date from the time with a space. Read
    # as a time, the date alone puts every line of such a log at midnight.
    a_line_dated_the_way_python_dates_one = "2026-11-25 09:00:00,125 ERROR request failed"

    Scenario() \
        .given(fetch := _a_source_over((a_line_dated_the_way_python_dates_one,))) \
        .when(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([
            LogEntry(at=None, text=a_line_dated_the_way_python_dates_one)
        ]))


@pytest.mark.unit
def test_a_line_whose_date_and_time_are_parted_by_a_small_t_is_dated() -> None:
    # RFC 3339 lets the letter between them be written small.
    what_it_said = "ERROR target-service: request failed"
    a_line_stamped_with_a_small_t = f"2026-11-25t09:00:00+00:00 {what_it_said}"

    Scenario() \
        .given(fetch := _a_source_over((a_line_stamped_with_a_small_t,))) \
        .when(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([
            LogEntry(at=datetime(2026, 11, 25, 9, 0, tzinfo=UTC), text=what_it_said)
        ]))


@pytest.mark.unit
def test_another_service_is_refused_with_whose_log_it_is_and_what_does_not_declare_it() -> None:
    # The address is one service's, and one service is declared. What reads this
    # is a person working out why an incident has no log lines, so it says which
    # variable to correct - and nothing is asked of the address.
    the_variable_a_deployment_declares_services_in = "TARGET_REPOSITORIES"
    service = Mock(wraps=a_service_holding(SOME_LINES))

    Scenario() \
        .given(fetch := TargetServiceLogs(
            _some_settings(), transport=httpx2.MockTransport(service),
            written_by=SOME_SERVICE)) \
        .when(attempting(lambda: fetch(SOME_OTHER_SERVICE, SOME_START, SOME_END))) \
        .then(all_of(
            an_error_was_raised(LogSourceUnavailable),
            the_error_mentioned(f"are [{SOME_SERVICE}]'s"),
            the_error_mentioned(f"[{SOME_OTHER_SERVICE}] is not in "
                                f"{the_variable_a_deployment_declares_services_in}"),
            lambda dont_care: _nothing_was_asked(service)
        ))


@pytest.mark.unit
def test_a_source_that_was_closed_asks_nothing_more() -> None:
    # Closed as the process that opened it ends, and its connections with it.
    service = Mock(wraps=a_service_holding(SOME_LINES))
    fetch = TargetServiceLogs(_some_settings(), transport=httpx2.MockTransport(service),
                              written_by=SOME_SERVICE)
    fetch.close()

    Scenario() \
        .given(fetch) \
        .when(attempting(lambda: fetch(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(lambda dont_care: _nothing_was_asked(service))


@pytest.mark.unit
def test_an_address_no_declared_service_is_named_for_is_read_for_whoever_is_asked_about(
) -> None:
    # A deployment that declares no service has said nothing about whose log
    # this is, so nothing can be refused.
    Scenario() \
        .given(fetch := TargetServiceLogs(
            _some_settings(),
            transport=httpx2.MockTransport(a_service_holding((A_STAMPED_LINE,))),
            written_by=None
        )) \
        .when(lambda: fetch(SOME_OTHER_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([
            LogEntry(at=_the_stamp_of(A_STAMPED_LINE),
                     text=_what_follows_the_stamp_of(A_STAMPED_LINE))
        ]))


@pytest.mark.unit
def test_the_service_is_configured_by_the_variable_a_deployment_sets(
    tmp_path: Path
) -> None:
    # The name a deployment sets it by: renamed, that deployment does not start.
    some_url = "http://kuki.invalid:8181"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"TARGET_SERVICE_URL={some_url}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).model_dump()) \
        .then(the_answer_was(as_handed(TargetServiceLogSettings)(target_service_url=some_url).model_dump()))


@pytest.mark.unit
@pytest.mark.parametrize("handed", [
    pytest.param({}, id="left-out"),
    pytest.param({"target_service_url": ""}, id="left-empty")
])
def test_a_service_nobody_said_the_address_of_is_refused(handed: dict[str, str]) -> None:
    # Taken for the demo's, the process would start, and the first incident would
    # be what found out.
    Scenario() \
        .given(handed) \
        .when(attempting(lambda: as_handed(TargetServiceLogSettings).model_validate(handed))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("target_service_url")
        ))


@pytest.mark.unit
def test_the_one_log_is_said_to_tell_no_services_apart() -> None:
    # The route names no service, so whatever the address, a second service would
    # be read off the first one's log. Named by the variable, which is what whoever
    # is refused a start looks for.
    the_variable_that_aims_it = "TARGET_SERVICE_URL"

    Scenario() \
        .when(lambda: _some_settings().why_it_tells_no_services_apart((DONT_CARE_SERVICE,))) \
        .then(_it_says(the_variable_that_aims_it))


def _it_says(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if expected not in said:
            raise AssertionError(f"Expected [{expected}] said, got [{said}].")

        return True

    return assertion


def _some_settings(address: str = SOME_ADDRESS) -> TargetServiceLogSettings:
    return as_handed(TargetServiceLogSettings)(target_service_url=address)


def _a_source_over(lines: tuple[str, ...]) -> LogSource:
    return TargetServiceLogs(
            _some_settings(), transport=httpx2.MockTransport(a_service_holding(lines)),
            written_by=SOME_SERVICE)


def _the_stamp_of(line: str) -> datetime:
    """When a line says it was written, read apart from the code under test."""
    return datetime.strptime(line.split(" ", 1)[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _what_follows_the_stamp_of(line: str) -> str:
    """What a line says once its time is taken out of it, read as `_the_stamp_of`
    reads the time."""
    return line.split(" ", 1)[1]


def _nothing_was_asked(service: Mock) -> bool:
    if service.called:
        raise AssertionError(f"Expected the service not to be asked, got [{service.call_args}].")

    return True


def _the_url_asked_for(service: Mock, expected: str) -> Assertion[Any]:
    def assertion(dont_care: Any) -> bool:
        asked = str(service.call_args.args[0].url) if service.called else None

        if asked != expected:
            raise AssertionError(
                f"Expected the service to be asked for [{expected}], and it was "
                f"asked for [{asked}]."
            )

        return True

    return assertion


def _settings_read_from(env_file: Path) -> TargetServiceLogSettings:
    """The log source's settings as read from `env_file` alone - everything else
    inherited, and nothing from the environment the suite runs in."""
    class ReadFromThatFile(TargetServiceLogSettings):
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
            process's own environment, which would outrank the file."""
            return init_settings, dotenv_settings

    return ReadFromThatFile()
