"""The feature-flag provider as Unleash serves it, said in Argus's own values.

The one suite in Argus that knows Unleash's wire shape. The read tier, the write
tier and Mitigation are tested against the port, so what is pinned here is the
whole of what they rely on: which route each question goes to under which of the
two credentials, how each answer is read, and which failures mean the provider
could not be asked at all.

Four surfaces, and they fail differently. Evaluation says which flags are on now,
and an outage there must never read as the flag being off. The admin read of one flag says
what the provider itself holds for it, dated by the provider's own clock - which
is what a change is planned over, since evaluation is a cache and says nothing of
when. The event log says what changed, in which direction and by whom - which
current state cannot, since a flag switched off into an incident evaluates exactly
like one off for a year. And the admin toggle changes a flag, and is not done
until evaluation agrees: Unleash accepts the write before the change reaches
evaluation, and a caller trusting the write would judge a service nothing had yet
been done to.

The provider is a `MockTransport` rather than a stubbed function, so what is
asserted is the request as it would leave the process: method, path and the
credential it carries.
"""

from __future__ import annotations

import json
import logging
import math
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any, override

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    dont_care_sleep,
    one_record_was_logged,
    the_answer_was,
    the_error_mentioned,
    the_logged_error_left_out,
)
from core import AUTHORIZATION_HEADER
from evidence_contract import (
    AudienceChange,
    FlagChange,
    RecordedFlagChange,
    flag_state_name,
    the_switches_among,
)
from flag_provider import FlagProviderUnavailable, FlagWriteFailed
from flag_provider.unleash import ServiceProject, Unleash, UnleashSettings
from mitigation_contract import FlagState, FlagUndo
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

DONT_CARE_BASE_URL = "http://flags.invalid"
SOME_FRONTEND_TOKEN = "default:production.some-frontend-token"
A_TOKEN_OF_EVERY_PROJECT = "*:production.some-frontend-token"
A_TOKEN_OF_A_LIST_OF_PROJECTS = "[]:production.some-frontend-token"
SOME_ADMIN_TOKEN = "*:*.some-admin-token"
SOME_PROJECT = "kuki-project"
SOME_ENVIRONMENT = "production"
SOME_OTHER_ENVIRONMENT = "development"
# The name the provider records Argus's own writes under.
SOME_ARGUS_ACTOR = "Shuki Tuki"
SOME_HUMAN = "admin"
# No name configured: Argus and its operators share one credential, and the
# provider cannot tell their changes apart.
NO_ACTOR = ""

SOME_SERVICE = "monthly-spend"
SOME_OTHER_SERVICE = "kuki-search"
# A service no project is declared for, where two others have one each.
A_SERVICE_LEFT_OUT = "buki-billing"
SOME_SERVICE_S_PROJECT = "monthly-spend-flags"
SOME_OTHER_SERVICE_S_PROJECT = "kuki-search-flags"

SOME_FLAG = "monthly-spend-feature"
SOME_OTHER_FLAG = "recommendations-v2"

# The routes, as a real Unleash spells them.
THE_EVALUATION = "/api/frontend"
THE_EVENT_SEARCH = "/api/admin/search/events"

# The same route asked for the segments changed: a question of its own, since a segment's
# row names no flag, no project and no environment.
THE_SEGMENT_SEARCH = f"{THE_EVENT_SEARCH}?type=IS:segment-updated"

# The largest page the event search serves, as it is asked for. Asked for a
# larger one, it serves 50 and says nothing of it.
THE_LARGEST_PAGE = "1000"

# The provider's own names for the events that change what a service evaluates, spelled
# out rather than imported: this file is what pins them.
ENABLED_EVENT = "feature-environment-enabled"
DISABLED_EVENT = "feature-environment-disabled"
STRATEGY_ADDED = "feature-strategy-add"
STRATEGY_UPDATED = "feature-strategy-update"
STRATEGY_REMOVED = "feature-strategy-remove"
SEGMENT_UPDATED = "segment-updated"
WHAT_CHANGES_A_FLAG = (
    f"IS_ANY_OF:{ENABLED_EVENT},{DISABLED_EVENT},{STRATEGY_ADDED},{STRATEGY_UPDATED},"
    f"{STRATEGY_REMOVED}"
)

GET = "GET"
POST = "POST"

# The share a strategy that leaves nobody out gives a flag to.
EVERYBODY_S_SHARE = "100"
SOME_STRATEGY = "some-strategy-id"
ANOTHER_STRATEGY = "another-strategy-id"
SOME_SEGMENT = 3

SINCE = datetime(2026, 8, 20, 11, 0, tzinfo=UTC)
BEFORE_THE_WINDOW = SINCE - timedelta(minutes=28, seconds=52.119)
INSIDE_THE_WINDOW = SINCE + timedelta(minutes=4, seconds=38.033)
LATER_IN_THE_WINDOW = SINCE + timedelta(minutes=9, seconds=12.581)

# The provider's own time on its answer to an admin read. Whole seconds, since a
# `Date` header carries no finer.
SOME_READ_AT = datetime(2026, 9, 6, 17, 37, tzinfo=UTC)
# The same moment in the asctime format RFC 9110 (5.6.7) has a recipient accept,
# which names no zone - every HTTP date being GMT.
SOME_READ_AT_IN_ASCTIME = "Sun Sep  6 17:37:00 2026"
# A `Date` in the IMF-fixdate shape whose year no `datetime` holds: it parses,
# and its numbers overflow on the way to a moment.
A_DATE_PAST_ANY_MOMENT = "Sun, 06 Sep 99999999999999999999 17:37:00 GMT"

# What a refused connection says of itself, which is the tail of every message a
# failure to reach the provider carries.
REFUSED = "connection refused"

# A number no float holds, as JSON may carry it and Python's own JSON writer
# never writes it: it reads as infinity.
PAST_ANY_FLOAT = "1e999"
# How Python's JSON writer spells an infinity, which no JSON reader need accept.
_INFINITY_AS_PYTHON_WRITES_IT = json.dumps(math.inf)


A_PROJECT_EACH = (
    ServiceProject(service=SOME_SERVICE, project=SOME_SERVICE_S_PROJECT),
    ServiceProject(service=SOME_OTHER_SERVICE, project=SOME_OTHER_SERVICE_S_PROJECT)
)


# ---------------------------------------------------------------------------
# The provider
# ---------------------------------------------------------------------------


# One answer to one request, built fresh each time it is asked for - or raising,
# for a provider that never answered.
_Answer = Callable[[], httpx2.Response]


@dataclass
class _Provider:
    """Unleash's routes, answering what each case set and recording what was asked.

    A route given several answers gives them in turn and then repeats the last,
    which is how a provider that catches up after some reads is staged. A route
    nobody set answers 404, so a request sent somewhere it should not go fails
    the case rather than being quietly answered. The search for the segments changed is
    the exception: every read of a history makes it, so it finds none until a case says.
    """

    answers: dict[tuple[str, str], list[_Answer]] = field(default_factory=dict)
    asked: list[httpx2.Request] = field(default_factory=list)

    def answering(self, method: str, path: str, *answers: _Answer) -> _Provider:
        self.answers[(method, path)] = list(answers)
        return self

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request)
        route = _the_route_of(request)
        queued = self.answers.get((request.method, route))

        if not queued:
            return _recording()() if route == THE_SEGMENT_SEARCH else httpx2.Response(404)

        answer = queued.pop(0) if len(queued) > 1 else queued[0]

        return answer()

    def requests_to(self, method: str, path: str) -> list[httpx2.Request]:
        return [
            request for request in self.asked
            if (request.method, _the_route_of(request)) == (method, path)
        ]


def _the_route_of(request: httpx2.Request) -> str:
    """The path a request asks, told apart where one path answers two questions."""
    asks_for_segments = request.url.params.get("type") == f"IS:{SEGMENT_UPDATED}"

    return THE_SEGMENT_SEARCH if asks_for_segments else request.url.path


def _evaluating(*flags: str) -> _Answer:
    """Evaluation as Unleash answers it: the flags that evaluate true, and only
    those - a flag that is off is absent rather than present and false."""
    return lambda: httpx2.Response(200, json={
        "toggles": [_a_toggle(flag) for flag in flags]
    })


def _evaluating_toggles(*toggles: dict[str, Any]) -> _Answer:
    return lambda: httpx2.Response(200, json={"toggles": list(toggles)})


def _recording(*events: dict[str, Any]) -> _Answer:
    """The event search as Unleash answers it when every event it matches fits
    one page: the events newest first, and how many it matched."""
    return _a_page(*events, total=len(events))


def _a_page(*events: dict[str, Any], total: int) -> _Answer:
    """One page of the event search, and `total`, how many events it matched in
    all - which the pages before and after this one hold the rest of."""
    return lambda: httpx2.Response(200, json={"events": list(events), "total": total})


def _holding(flag: str,
             environments: dict[str, bool],
             dated: str | None = format_datetime(SOME_READ_AT, usegmt=True),
             strategies: tuple[dict[str, Any], ...] = ()) -> _Answer:
    """One feature as the admin API answers for it - its `featureSchema`, with
    each environment the flag can be used in, whether it is on there and the `strategies`
    it has there - and the `Date` header the answer was sent with, or none."""
    headers = {} if dated is None else {"Date": dated}

    return lambda: httpx2.Response(200, json={
        "name": flag,
        "project": SOME_PROJECT,
        "type": "release",
        "stale": False,
        "environments": [
            {"name": environment, "enabled": enabled, "type": "production",
             "sortOrder": 1, "strategies": list(strategies)}
            for environment, enabled in environments.items()
        ]
    }, headers=headers)


def _on_with(*strategies: dict[str, Any]) -> _Answer:
    """A flag that is on in the configured environment, with these strategies there."""
    return _holding("dont-care-name", {SOME_ENVIRONMENT: True}, strategies=strategies)


def _accepting(dated: str | None = None) -> _Answer:
    """The admin toggle taking the write, with the `Date` header it was sent
    with - or none. No body, as Unleash sends none: a write that read one as
    JSON would fail here as it would there."""
    headers = {} if dated is None else {"Date": dated}

    return lambda: httpx2.Response(200, headers=headers)


def _answering_status(status: int) -> _Answer:
    return lambda: httpx2.Response(status, json={"error": "dont-care"})


def _answering_text(text: str) -> _Answer:
    return lambda: httpx2.Response(200, text=text)


def _answering_json(body: dict[str, Any]) -> _Answer:
    return lambda: httpx2.Response(200, json=body)


def _answering_json_past_any_float(body: dict[str, Any]) -> _Answer:
    """`body` as JSON, every infinity in it written as `PAST_ANY_FLOAT` - which
    JSON allows, and which the client's own writer refuses to write."""
    return _answering_text(json.dumps(body).replace(_INFINITY_AS_PYTHON_WRITES_IT,
                                                    PAST_ANY_FLOAT))


def _failing_with(error: Exception) -> _Answer:
    def answer() -> httpx2.Response:
        raise error

    return answer


def _the_feature(flag: str) -> str:
    return f"/api/admin/projects/{SOME_PROJECT}/features/{flag}"


def _the_toggle_of(flag: str, *, enabled: bool) -> str:
    return f"{_the_feature(flag)}/environments/{SOME_ENVIRONMENT}/{'on' if enabled else 'off'}"


def _a_toggle(name: str, *, enabled: bool = True) -> dict[str, Any]:
    return {"name": name, "enabled": enabled, "variant": {"name": "disabled"}}


def _an_event(event_type: str,
              flag: str | None,
              at: datetime,
              created_by: str | None = "dont-care-actor",
              environment: str = SOME_ENVIRONMENT,
              event_id: int = 11) -> dict[str, Any]:
    """One row of the provider's event log, in its own wire shape. A row with no
    author has no `createdBy` at all."""
    event: dict[str, Any] = {
        "id": event_id,
        "type": event_type,
        "createdAt": _as_the_provider_dates(at),
        "featureName": flag,
        "project": SOME_PROJECT,
        "environment": environment
    }

    if created_by is not None:
        event["createdBy"] = created_by

    return event


def _an_enabling_of(flag: str,
                    at: datetime,
                    created_by: str | None = "dont-care-actor",
                    environment: str = SOME_ENVIRONMENT,
                    event_id: int = 11) -> dict[str, Any]:
    return _an_event(ENABLED_EVENT, flag, at, created_by, environment, event_id)


def _a_strategy(strategy_id: str,
                *,
                share: str = EVERYBODY_S_SHARE,
                segments: tuple[int, ...] = (),
                disabled: bool = False,
                title: str = "dont-care-title",
                **of: Any) -> dict[str, Any]:
    """One strategy, in the shape a flag's read and the log's rows both write it."""
    return {
        "id": strategy_id,
        "name": "flexibleRollout",
        "title": title,
        "parameters": {"rollout": share, "stickiness": "default", "groupId": "dont-care-group"},
        "constraints": [],
        "segments": list(segments),
        "disabled": disabled,
        **of
    }


# A condition with no operator, which says nothing of whom it lets through.
A_RULE_NOBODY_CAN_READ = _a_strategy("dont-care-strategy",
                                     constraints=[{"contextName": "country"}])


def _a_strategy_changed(flag: str,
                        *,
                        before: dict[str, Any] | None = None,
                        after: dict[str, Any] | None = None,
                        at: datetime | None = None,
                        event_id: int = 11,
                        created_by: str | None = "dont-care-actor",
                        environment: str = SOME_ENVIRONMENT,
                        group: str | None = None) -> dict[str, Any]:
    """A strategy of `flag`'s added, updated or removed, by which of the two there is, in an
    act of its own unless a `group` is said."""
    kind = (STRATEGY_ADDED if before is None
            else STRATEGY_REMOVED if after is None else STRATEGY_UPDATED)

    return {
        **_an_event(kind, flag, at or INSIDE_THE_WINDOW, created_by, environment, event_id),
        "preData": before,
        "data": after,
        "groupId": group or f"an-act-of-its-own-{event_id}"
    }


def _in_one_act_with(group: str, row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "groupId": group}


def _a_segment_changed(segment: int,
                       *,
                       before: tuple[str, ...],
                       after: tuple[str, ...],
                       at: datetime | None = None,
                       event_id: int = 11,
                       created_by: str = "dont-care-actor") -> dict[str, Any]:
    """A segment's users changed, as the log records it: naming no flag, no project and no
    environment."""
    def holding(users: tuple[str, ...]) -> dict[str, Any]:
        return {"id": segment, "name": "dont-care-name", "constraints": [
            {"contextName": "userId", "operator": "IN", "values": list(users)}
        ]}

    return {
        **_an_event(SEGMENT_UPDATED, None, at or INSIDE_THE_WINDOW, created_by,
                    event_id=event_id),
        "project": None,
        "environment": None,
        "preData": holding(before),
        "data": holding(after)
    }


def _used_by(*strategies: tuple[str, str, str]) -> _Answer:
    """Which strategies use a segment now, each by its flag, project and environment."""
    return _answering_json({"strategies": [
        {"id": "dont-care-id", "featureName": flag, "projectId": project,
         "environment": environment}
        for flag, project, environment in strategies
    ]})


def _the_users_of_segment(segment: int) -> str:
    return f"/api/admin/segments/{segment}/strategies"


def _without(row: dict[str, Any], missing: str) -> dict[str, Any]:
    """A row of the provider's answer as it would have written it with
    `missing` left out."""
    return {name: value for name, value in row.items() if name != missing}


def _a_disabling_of(flag: str,
                    at: datetime,
                    created_by: str | None = "dont-care-actor",
                    environment: str = SOME_ENVIRONMENT,
                    event_id: int = 11) -> dict[str, Any]:
    return _an_event(DISABLED_EVENT, flag, at, created_by, environment, event_id)


def _as_the_provider_dates(moment: datetime) -> str:
    """A moment as the event log spells it: milliseconds, and `Z` for UTC."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _settings(actor: str = SOME_ARGUS_ACTOR,
              environment: str = SOME_ENVIRONMENT,
              projects: tuple[ServiceProject, ...] = (),
              frontend_token: str = SOME_FRONTEND_TOKEN,
              base_url: str = DONT_CARE_BASE_URL) -> UnleashSettings:
    """Every field named, so a developer's own environment reaches no case."""
    return as_handed(UnleashSettings)(
        base_url=base_url,
        frontend_token=frontend_token,
        admin_token=SOME_ADMIN_TOKEN,
        project=SOME_PROJECT,
        projects=projects,
        environment=environment,
        actor=actor
    )


def _unleash_over(provider: _Provider,
                  actor: str = SOME_ARGUS_ACTOR,
                  environment: str = SOME_ENVIRONMENT,
                  sleep: Callable[[float], None] = dont_care_sleep) -> Unleash:
    """The write adapter, reaching only `provider` and never sleeping.

    The host does not resolve, so a request that escaped the transport would fail
    as a connection error rather than reach anything real.
    """
    return Unleash(
        _settings(actor=actor, environment=environment),
        transport=httpx2.MockTransport(provider),
        sleep=sleep
    )


def _unleash_with_a_project_each(provider: _Provider) -> Unleash:
    """The adapter where each of two services has a project of its own."""
    return Unleash(
        _settings(projects=A_PROJECT_EACH, frontend_token=A_TOKEN_OF_EVERY_PROJECT),
        transport=httpx2.MockTransport(provider),
        sleep=dont_care_sleep
    )


def _in_project(project: str, row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "project": project}


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_a_flag_is_set_with_the_admin_credential() -> None:
    # The write tier exists to hold this one. A change authenticating with the
    # evaluation credential fails against a real provider.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(lambda _: _every_request_to_carried(
            provider, POST, _the_toggle_of(SOME_FLAG, enabled=False), SOME_ADMIN_TOKEN
        ))


@pytest.mark.integration
def test_a_flag_set_is_confirmed_with_the_evaluation_credential() -> None:
    # Confirmed as the service sees it: the evaluation the Target Service reads
    # is answered to the evaluation credential.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(lambda _: _every_request_to_carried(
            provider, GET, THE_EVALUATION, SOME_FRONTEND_TOKEN
        ))


@pytest.mark.integration
def test_the_history_is_read_with_the_admin_credential() -> None:
    # The provider serves its event log to admin tokens alone, which is why the
    # audit lives in the write tier at all.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(lambda _: _every_request_to_carried(
            provider, GET, THE_EVENT_SEARCH, SOME_ADMIN_TOKEN
        ))


@pytest.mark.integration
def test_a_flags_state_is_read_with_the_admin_credential() -> None:
    # The admin API answers admin tokens alone, which is why the read a change
    # is planned over lives in the write tier.
    provider = _Provider().answering(
        GET, _the_feature(SOME_FLAG), _holding(SOME_FLAG, {SOME_ENVIRONMENT: True})
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG)) \
        .then(lambda _: _every_request_to_carried(
            provider, GET, _the_feature(SOME_FLAG), SOME_ADMIN_TOKEN
        ))


# ---------------------------------------------------------------------------
# A flag's state, as the provider holds it
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("enabled", [False, True], ids=["off", "on"])
def test_a_flags_state_is_read_as_the_provider_holds_it_and_dated_by_its_own_clock(
    *, enabled: bool
) -> None:
    # Both directions, since a change is planned from whichever the flag is in.
    # Dated by the answer's own `Date`, not this process's clock: the history a
    # change is later made over is stamped by the provider, and two clocks
    # compared hide whatever they disagree by.
    provider = _Provider().answering(
        GET, _the_feature(SOME_FLAG),
        _holding(SOME_FLAG, {SOME_ENVIRONMENT: enabled},
                 dated=format_datetime(SOME_READ_AT, usegmt=True))
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG)) \
        .then(the_answer_was(FlagState(enabled=enabled, read_at=SOME_READ_AT)))


@pytest.mark.integration
def test_a_date_naming_no_zone_is_read_as_utc() -> None:
    # Every HTTP date is GMT, and the asctime format is the one that does not
    # say so. Read in this process's zone it would move with the machine; read
    # as no moment, a provider answering in it could never be planned over.
    provider = _Provider().answering(
        GET, _the_feature(SOME_FLAG),
        _holding(SOME_FLAG, {SOME_ENVIRONMENT: True}, dated=SOME_READ_AT_IN_ASCTIME)
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG).read_at) \
        .then(the_answer_was(SOME_READ_AT))


@pytest.mark.integration
@pytest.mark.parametrize("enabled", [False, True], ids=["off", "on"])
def test_a_flags_state_is_read_in_the_configured_environment_alone(*, enabled: bool) -> None:
    # The answer lists every environment the flag can be used in, and the one
    # listed first is not the one asked about. A flag read in an environment
    # nobody is looking at is a change planned from the wrong state.
    provider = _Provider().answering(
        GET, _the_feature(SOME_FLAG),
        _holding(SOME_FLAG, {SOME_OTHER_ENVIRONMENT: not enabled, SOME_ENVIRONMENT: enabled})
    )

    Scenario() \
        .given(unleash := _unleash_over(provider, environment=SOME_ENVIRONMENT)) \
        .when(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG).enabled) \
        .then(the_answer_was(enabled))


@pytest.mark.integration
def test_a_flags_state_is_never_read_from_the_evaluation() -> None:
    # Evaluation is a cache, and says neither what the provider holds nor when.
    # Staged to disagree, so an adapter that read it would answer on.
    provider = _Provider() \
        .answering(GET, _the_feature(SOME_FLAG), _holding(SOME_FLAG, {SOME_ENVIRONMENT: False})) \
        .answering(GET, THE_EVALUATION, _evaluating(SOME_FLAG))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG).enabled) \
        .then(all_of(
            the_answer_was(expected=False),
            lambda _: _it_was_asked_once(provider, GET, _the_feature(SOME_FLAG)),
            lambda _: _evaluation_was_read(provider, times=0)
        ))


@pytest.mark.integration
@pytest.mark.parametrize("dated", [None, "the day before yesterday"],
                         ids=["no date", "an unreadable date"])
def test_a_flags_state_the_provider_did_not_date_is_unavailable(dated: str | None) -> None:
    # Not dated by this process instead: the date is what the change is later
    # made over, and a read with no time of the provider's own cannot be
    # compared with its history.
    provider = _Provider().answering(
        GET, _the_feature(SOME_FLAG), _holding(SOME_FLAG, {SOME_ENVIRONMENT: True}, dated=dated)
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG))) \
        .then(an_error_was_raised(FlagProviderUnavailable))


@pytest.mark.integration
@pytest.mark.parametrize(
    "answer",
    [
        _failing_with(httpx2.ConnectError(REFUSED)),
        _answering_status(401),
        _answering_status(404),
        _answering_status(503),
        _answering_text("<html>login</html>"),
        _holding(SOME_FLAG, {SOME_OTHER_ENVIRONMENT: True})
    ],
    ids=["unreachable", "refused the credential", "no such flag", "down", "not json",
         "not in the configured environment"]
)
def test_a_flags_state_the_provider_could_not_give_is_unavailable(answer: _Answer) -> None:
    # Never a state: a flag read as off because nothing was read is a change
    # planned from a state the flag was never in.
    provider = _Provider().answering(GET, _the_feature(SOME_FLAG), answer)

    Scenario() \
        .given(unleash := _unleash_over(provider, environment=SOME_ENVIRONMENT)) \
        .when(attempting(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG))) \
        .then(an_error_was_raised(FlagProviderUnavailable))


@pytest.mark.integration
def test_an_unreadable_flag_state_says_which_flag_and_where_it_was_asked() -> None:
    provider = _Provider().answering(
        GET, _the_feature(SOME_FLAG), _failing_with(httpx2.ConnectError(REFUSED))
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG))) \
        .then(_it_said(
            f"could not read flag [{SOME_FLAG}] at "
            f"[{DONT_CARE_BASE_URL}{_the_feature(SOME_FLAG)}]: {REFUSED}"
        ))


@pytest.mark.unit
@pytest.mark.parametrize("signed_in_as", ["bobi:kuki-password", "kuki-password"],
                         ids=["a-user-and-a-password", "a-user-alone"])
def test_a_password_in_the_provider_s_address_is_refused_without_being_said(
    signed_in_as: str
) -> None:
    # Unleash is asked by its tokens, and a password in the address would be sent in
    # their place: every request refused, as though the token were wrong.
    Scenario() \
        .given(signed_in_as) \
        .when(attempting(lambda: _settings(base_url=f"http://{signed_in_as}@unleash.invalid"))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("base_url"),
            _it_never_said("kuki-password"),
            the_logged_error_left_out("kuki-password")
        ))


@pytest.mark.integration
def test_a_flag_state_in_a_shape_this_cannot_read_is_said_with_the_type_of_what_failed(
) -> None:
    # The key alone, as the read once said it, says nothing of what went wrong.
    missing = "enabled"
    provider = _Provider().answering(
        GET, _the_feature(SOME_FLAG),
        _answering_json({"environments": [{"name": SOME_ENVIRONMENT}]})
    )

    Scenario() \
        .given(unleash := _unleash_over(provider, environment=SOME_ENVIRONMENT)) \
        .when(attempting(lambda: unleash.state_of(SOME_SERVICE, SOME_FLAG))) \
        .then(all_of(
            an_error_was_raised(FlagProviderUnavailable),
            _it_said(
                f"could not read flag [{SOME_FLAG}] at "
                f"[{DONT_CARE_BASE_URL}{_the_feature(SOME_FLAG)}]: "
                f"an answer in a shape this cannot read: {KeyError.__name__}: {missing!r}"
            )
        ))


# ---------------------------------------------------------------------------
# Setting a flag
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("enabled", [False, True], ids=["off", "on"])
def test_setting_a_flag_addresses_it_in_the_configured_environment(*, enabled: bool) -> None:
    # Both directions, because an incident can be caused by a flag being
    # withdrawn - a fallback disabled - and an agent that could only turn flags
    # off could not mitigate it.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=enabled), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating(*([SOME_FLAG] if enabled else [])))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=enabled)) \
        .then(lambda _: _it_was_asked_once(provider, POST, _the_toggle_of(SOME_FLAG,
                                                                          enabled=enabled)))


@pytest.mark.integration
def test_setting_a_flag_off_returns_only_once_it_evaluates_off() -> None:
    # A toggle is not instantly visible through evaluation. Returning before it
    # is would hand Mitigation a window in which it reads the old value and
    # refutes a hypothesis that was right. Two stale answers and then the new
    # one: fewer reads returned early, more kept asking after it caught up.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION,
                   _evaluating(SOME_FLAG), _evaluating(SOME_FLAG), _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(lambda _: _evaluation_was_read(provider, times=3))


@pytest.mark.integration
def test_setting_a_flag_on_returns_only_once_it_evaluates_on() -> None:
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=True), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating(), _evaluating(), _evaluating(SOME_FLAG))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=True)) \
        .then(lambda _: _evaluation_was_read(provider, times=3))


@pytest.mark.integration
def test_a_flag_reported_as_not_enabled_is_seen_to_be_off() -> None:
    # Off is said by a flag's absence, and honoured where it is said outright: a
    # provider that started reporting disabled toggles would otherwise have every
    # one of them read as on, and no flag could be switched off.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION,
                   _evaluating_toggles(_a_toggle(SOME_FLAG, enabled=False)))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(lambda _: _evaluation_was_read(provider, times=1))


@pytest.mark.integration
def test_a_flag_reported_without_saying_whether_it_is_enabled_is_seen_to_be_on() -> None:
    # Being in the answer is what says a flag is on. One that had to say so as
    # well would be read as off wherever the provider left the field out.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=True), _accepting()) \
        .answering(GET, THE_EVALUATION,
                   _evaluating_toggles(_without(_a_toggle(SOME_FLAG), missing="enabled")))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=True)) \
        .then(lambda _: _evaluation_was_read(provider, times=1))


@pytest.mark.integration
def test_a_flag_not_yet_evaluating_as_set_is_waited_for_between_one_look_and_the_next() -> None:
    # Without a wait every look is spent in the moment the provider has not yet
    # caught up in, and a write that took is reported as one that did not. None
    # after the last look: nothing is asked again, so it would only hold up the
    # answer.
    waits: Kept[float] = Kept()
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating(SOME_FLAG))

    Scenario() \
        .given(unleash := _unleash_over(provider, sleep=waits.take)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(lambda _: _it_waited_between_looks_alone(provider, waits.taken))


@pytest.mark.integration
def test_a_provider_that_was_closed_is_asked_nothing_more() -> None:
    # Closed as the process that opened it ends, and its connections with it.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording())
    unleash = _unleash_over(provider)
    unleash.close()

    Scenario() \
        .given(unleash) \
        .when(attempting(lambda: unleash.changes_since(SOME_SERVICE, SOME_READ_AT))) \
        .then(lambda _: _nothing_was_asked(provider))


@pytest.mark.integration
def test_a_provider_closed_while_a_flag_is_waited_for_is_not_asked_again() -> None:
    # Evaluation is asked over a connection of its own, under a credential of its
    # own, and is asked only after a write was accepted: closed before that, it is
    # the write that fails, whether or not evaluation's was closed too.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating(SOME_FLAG))
    unleash = _unleash_over(provider, sleep=lambda dont_care_seconds: unleash.close())

    Scenario() \
        .given(unleash) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(lambda _: _evaluation_was_read(provider, times=1))


@pytest.mark.integration
def test_switching_a_flag_off_records_that_it_had_been_on_where_it_was_set() -> None:
    # The undo names the state to restore, not the call that would restore it,
    # and the environment it was changed in - a flag restored in an environment
    # nobody touched leaves the incident's own as the mitigation left it.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(the_answer_was(FlagUndo(
            flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True,
            environment=SOME_ENVIRONMENT, written_at=None
        )))


@pytest.mark.integration
def test_switching_a_flag_on_records_that_it_had_been_off() -> None:
    # The undo of a mitigation that undid a switch-off. Recording `was_enabled`
    # as true here would have the undo leave the flag in the state that caused
    # the incident.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=True), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating(SOME_FLAG))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=True).was_enabled) \
        .then(the_answer_was(expected=False))


@pytest.mark.integration
def test_the_undo_is_dated_by_the_providers_own_clock() -> None:
    # An undo asks the provider what changed *since* Argus wrote, and a time
    # taken from Argus's own clock would be compared against the provider's.
    # The write's own response carries the provider's.
    some_moment_the_provider_recorded = datetime(2026, 9, 6, 17, 38, tzinfo=UTC)
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting(
            dated=format_datetime(some_moment_the_provider_recorded, usegmt=True)
        )) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False).written_at) \
        .then(the_answer_was(some_moment_the_provider_recorded))


@pytest.mark.integration
def test_a_write_dated_naming_no_zone_is_read_as_utc() -> None:
    # As a read's date is. Kept naive, the undo's moment would be compared with
    # the provider's aware history and raise, or be read in this process's zone
    # and move with the machine.
    some_moment_the_provider_recorded = datetime(2026, 9, 6, 17, 38, tzinfo=UTC)
    # The asctime format: the day padded to two places, and no zone named.
    in_asctime = (f"{some_moment_the_provider_recorded:%a %b} "
                  f"{some_moment_the_provider_recorded.day:2} "
                  f"{some_moment_the_provider_recorded:%H:%M:%S %Y}")
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False),
                   _accepting(dated=in_asctime)) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False).written_at) \
        .then(the_answer_was(some_moment_the_provider_recorded))


@pytest.mark.integration
@pytest.mark.parametrize("dated", [None, "the day before yesterday", A_DATE_PAST_ANY_MOMENT],
                         ids=["no date", "an unreadable date", "a year no moment holds"])
def test_a_write_the_provider_did_not_date_leaves_the_moment_absent(dated: str | None) -> None:
    # Absent rather than filled in from this process's clock, which would be
    # wrong by whatever the two clocks disagree by. An undo can say it could not
    # establish the state, which is one of its answers.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting(dated=dated)) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False).written_at) \
        .then(the_answer_was(None))


@pytest.mark.integration
@pytest.mark.parametrize(
    "answer",
    [_failing_with(httpx2.ConnectError(REFUSED)), _answering_status(400),
     _answering_status(503)],
    ids=["never sent", "rejected", "not handled"]
)
def test_a_write_the_provider_never_took_is_known_not_applied(answer: _Answer) -> None:
    # Nothing was sent, or what was sent was read and refused: the flag is as it
    # was, and the failure says so.
    provider = _Provider().answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), answer)

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(_it_failed_the_write(known_not_applied=True, left_behind=None))


@pytest.mark.integration
@pytest.mark.parametrize(
    "answer",
    [_failing_with(httpx2.ReadTimeout("timed out")), _answering_status(500)],
    ids=["timed out", "faulted"]
)
def test_a_write_whose_answer_was_lost_is_not_said_to_have_changed_nothing(
    answer: _Answer
) -> None:
    # The provider may have flipped it. A failure saying it left nothing would
    # have the record say the flag is as it was.
    provider = _Provider().answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), answer)

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(_it_failed_the_write(known_not_applied=False, left_behind=None))


@pytest.mark.integration
def test_a_write_that_never_left_says_what_it_was_and_where() -> None:
    provider = _Provider().answering(
        POST, _the_toggle_of(SOME_FLAG, enabled=False), _failing_with(httpx2.ConnectError(REFUSED))
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(_it_said(
            f"could not set flag [{SOME_FLAG}] {flag_state_name(enabled=False)} at "
            f"[{DONT_CARE_BASE_URL}{_the_toggle_of(SOME_FLAG, enabled=False)}]: {REFUSED}"
        ))


@pytest.mark.integration
def test_a_write_accepted_and_never_seen_in_effect_carries_what_puts_it_back() -> None:
    # The provider took the change, so the flag is flipped whatever evaluation
    # says yet - and recorded nowhere else, it is a flag no withdrawal would put
    # back.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating(SOME_FLAG))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(all_of(
            _it_failed_the_write(known_not_applied=False, left_behind=FlagUndo(
                flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True,
                environment=SOME_ENVIRONMENT, written_at=None
            )),
            _it_said(f"flag [{SOME_FLAG}] was accepted as {flag_state_name(enabled=False)} "
                     f"but still evaluates {flag_state_name(enabled=True)}")
        ))


@pytest.mark.integration
def test_a_write_accepted_and_then_unconfirmable_carries_what_puts_it_back() -> None:
    # The same change taken, and the evaluation read gone with it.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _failing_with(httpx2.ConnectError(REFUSED)))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(all_of(
            _it_failed_the_write(known_not_applied=False, left_behind=FlagUndo(
                flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True,
                environment=SOME_ENVIRONMENT, written_at=None
            )),
            _it_began(f"could not confirm flag [{SOME_FLAG}] is {flag_state_name(enabled=False)}: ")
        ))


@pytest.mark.integration
@pytest.mark.parametrize("lost", [
    pytest.param(_failing_with(httpx2.ConnectError(REFUSED)), id="no-answer"),
    pytest.param(_answering_status(503), id="an-error-status"),
    pytest.param(_answering_text("<html>login</html>"), id="not-json")
])
def test_a_look_at_the_evaluation_that_failed_is_followed_by_the_next(lost: _Answer) -> None:
    # The provider took the write, and one lost answer says nothing of whether it is
    # seen. Given up on there, a flag that is off is reported as one that may not be.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, lost, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(lambda _: _evaluation_was_read(provider, times=2))


@pytest.mark.integration
def test_looks_at_the_evaluation_that_fail_one_after_another_are_logged_once(
    caplog: pytest.LogCaptureFixture
) -> None:
    lost = _failing_with(httpx2.ConnectError(REFUSED))
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, lost, lost, lost, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(one_record_was_logged(caplog, "flag_provider.unleash", logging.WARNING,
                                    "whether the flag is evaluating could not be read",
                                    values={"flag": SOME_FLAG}))


@pytest.mark.integration
@pytest.mark.parametrize(("answer", "failed_as"), [
    pytest.param(_evaluating_toggles(_without(_a_toggle(SOME_FLAG), "name")),
                 f"{KeyError.__name__}: 'name'", id="a toggle with no name"),
    pytest.param(_answering_json({}), f"{KeyError.__name__}: 'toggles'",
                 id="no list of toggles"),
    pytest.param(_answering_json({"toggles": ["dont-care"]}), f"{AttributeError.__name__}: ",
                 id="a toggle that is no object"),
    pytest.param(_answering_text("<html>login</html>"), f"{json.JSONDecodeError.__name__}: ",
                 id="not json")
])
def test_a_write_confirmed_by_an_answer_this_cannot_read_carries_what_puts_it_back(
    answer: _Answer, failed_as: str
) -> None:
    # The same change taken, and the evaluation answered in a shape this cannot
    # read - said with the type of what failed, since the key alone says
    # nothing of what went wrong. An answer with no list says nothing of any
    # flag, so it is no proof that this one is off.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, answer)

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(all_of(
            _it_failed_the_write(known_not_applied=False, left_behind=FlagUndo(
                flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True,
                environment=SOME_ENVIRONMENT, written_at=None
            )),
            _it_began(
                f"could not confirm flag [{SOME_FLAG}] is {flag_state_name(enabled=False)}: "
                f"an answer in a shape this cannot read: {failed_as}"
            )
        ))


@pytest.mark.integration
def test_a_write_the_provider_did_not_date_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The undo this leaves can only answer that it could not establish the
    # state, and whoever reads that answer later needs to know why.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(one_record_was_logged(caplog, "flag_provider.unleash", logging.WARNING,
                                    "provider gave no write time",
                                    values={"flag": SOME_FLAG}))


@pytest.mark.integration
def test_a_write_the_provider_dated_unreadably_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The same undo, for a different reason - and the header it could not read
    # is the one thing that says which.
    some_unreadable_date = "the day before yesterday"
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False),
                   _accepting(dated=some_unreadable_date)) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False)) \
        .then(one_record_was_logged(caplog, "flag_provider.unleash", logging.WARNING,
                                    "provider gave no write time",
                                    values={"flag": SOME_FLAG, "date": some_unreadable_date}))


@pytest.mark.integration
def test_a_flag_that_never_evaluates_as_set_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Not the failure of a provider that refused: the write was taken, and
    # should the provider catch up later, production ends up in a state Argus
    # reported it had not reached.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _evaluating(SOME_FLAG))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(one_record_was_logged(caplog, "flag_provider.unleash", logging.WARNING,
                                    "flag accepted but not evaluating",
                                    values={"flag": SOME_FLAG, "enabled": False}))


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_a_change_is_read_as_the_provider_recorded_it() -> None:
    # Every field at once: the flag, the state it was changed *to*, when, by
    # whom, and whether that was Argus. A reader that found the right flag and
    # read its direction backwards is the failure this exists to prevent.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, created_by=SOME_HUMAN)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([FlagChange(
            flag=SOME_FLAG,
            enabled=True,
            occurred_at=INSIDE_THE_WINDOW,
            actor=SOME_HUMAN,
            made_by_argus=False
        )]))


@pytest.mark.integration
def test_a_flag_that_was_switched_off_is_reported_as_disabled() -> None:
    # The case current state cannot answer. A flag switched off into an incident
    # is off now, and so is every flag that has been off for a year - only the
    # history tells the two apart, and only it carries the direction.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _a_disabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([(SOME_FLAG, False)]))


@pytest.mark.integration
def test_changes_before_the_window_are_not_reported() -> None:
    # The window is applied here rather than by the provider, which is asked
    # for no `from`: it cuts one at a day in its database session's zone.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _an_enabling_of(SOME_FLAG, at=BEFORE_THE_WINDOW)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
def test_a_change_at_the_very_moment_asked_from_is_reported() -> None:
    # At or after: the history is asked from a plan's own read and from the
    # moment a put-back's change was written, and a change recorded that same
    # instant - Argus's own, or somebody's - is one the question is about.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _an_enabling_of(SOME_FLAG, at=SINCE)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([(SOME_FLAG, True)]))


@pytest.mark.integration
def test_changes_in_another_environment_are_not_reported() -> None:
    # One Target Service maps to one environment. A flag toggled in staging did
    # not cause the incident in production, and reverting it would change an
    # environment nobody was looking at.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, environment=SOME_OTHER_ENVIRONMENT)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider, environment=SOME_ENVIRONMENT)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
def test_events_that_change_nothing_a_service_evaluates_are_not_reported() -> None:
    # The log records everything the provider does to itself - features created, a
    # flag described anew, tokens issued. None of them changed what the service
    # evaluates.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _an_event("feature-created", SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=13),
        _an_event("feature-metadata-updated", SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=12),
        _an_event("api-token-created", None, at=INSIDE_THE_WINDOW, event_id=11)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
def test_changes_are_reported_oldest_first() -> None:
    # The provider answers newest first. Callers ask which change was *latest*,
    # and every other windowed read in Argus runs in time order.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _a_disabling_of(SOME_FLAG, at=LATER_IN_THE_WINDOW, event_id=12),
        _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=11)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([(SOME_FLAG, True), (SOME_FLAG, False)]))


@pytest.mark.integration
def test_two_changes_within_the_same_second_keep_the_order_they_happened_in() -> None:
    # Timestamps tie within a second, and a flag switched on and straight back
    # off does exactly that. A stable sort on the time keeps the provider's
    # newest-first order, so "the latest change" becomes the earliest and the
    # flag is reverted the wrong way. The provider's event ids do not tie.
    the_same_second = INSIDE_THE_WINDOW
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _a_disabling_of(SOME_FLAG, at=the_same_second, event_id=13),
        _an_enabling_of(SOME_FLAG, at=the_same_second, event_id=12)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([(SOME_FLAG, True), (SOME_FLAG, False)]))


@pytest.mark.integration
def test_the_history_is_searched_for_the_configured_environment_s_changes_from_the_newest(
) -> None:
    # Filters that can only narrow the answer to what the adapter keeps, which
    # it still checks itself. No `from`: the provider cuts one at a day in its
    # database session's zone, and a cut the adapter cannot undo could drop a
    # change. The first page, as large as the provider serves one.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording())

    Scenario() \
        .given(unleash := _unleash_over(provider, environment=SOME_ENVIRONMENT)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(lambda _: _the_history_was_asked(provider, [{
            "type": WHAT_CHANGES_A_FLAG,
            "environment": f"IS:{SOME_ENVIRONMENT}",
            "offset": "0",
            "limit": THE_LARGEST_PAGE
        }]))


@pytest.mark.integration
def test_where_projects_are_declared_the_history_is_searched_for_the_service_s_alone() -> None:
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording())

    Scenario() \
        .given(unleash := _unleash_with_a_project_each(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(lambda _: _the_history_was_asked(provider, [{
            "type": WHAT_CHANGES_A_FLAG,
            "environment": f"IS:{SOME_ENVIRONMENT}",
            "project": f"IS:{SOME_SERVICE_S_PROJECT}",
            "offset": "0",
            "limit": THE_LARGEST_PAGE
        }]))


@pytest.mark.integration
def test_a_change_in_another_project_is_left_out_though_the_search_answered_with_it() -> None:
    # The filter is asked for and not relied on, as the environment's is.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _in_project(SOME_OTHER_SERVICE_S_PROJECT,
                    _an_enabling_of(SOME_OTHER_FLAG, at=LATER_IN_THE_WINDOW, event_id=12)),
        _in_project(SOME_SERVICE_S_PROJECT,
                    _a_disabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=11))
    ))

    Scenario() \
        .given(unleash := _unleash_with_a_project_each(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([(SOME_FLAG, False)]))


@pytest.mark.integration
def test_a_service_with_no_project_is_refused_before_the_provider_is_asked() -> None:
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording())

    Scenario() \
        .given(unleash := _unleash_with_a_project_each(provider)) \
        .when(attempting(lambda: unleash.changes_since(A_SERVICE_LEFT_OUT, SINCE))) \
        .then(all_of(
            an_error_was_raised(FlagProviderUnavailable),
            the_error_mentioned("UNLEASH_PROJECTS"),
            the_error_mentioned(f"[{A_SERVICE_LEFT_OUT}]"),
            lambda _: _nothing_was_asked(provider)
        ))


@pytest.mark.integration
def test_a_page_short_of_the_total_is_followed_by_the_next_from_where_it_ended() -> None:
    # Never stopped at a short page: a page asked larger than the provider
    # serves comes back shorter, and nothing in it says so.
    provider = _Provider().answering(
        GET, THE_EVENT_SEARCH,
        _a_page(_a_disabling_of(SOME_FLAG, at=LATER_IN_THE_WINDOW, event_id=12),
                _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=11),
                total=3),
        _a_page(_a_disabling_of(SOME_FLAG, at=SINCE, event_id=10), total=3)
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            the_answer_was([(SOME_FLAG, False), (SOME_FLAG, True), (SOME_FLAG, False)]),
            lambda _: _the_history_was_asked_from(provider, [0, 2])
        ))


@pytest.mark.integration
def test_the_history_is_read_no_further_than_its_first_change_before_the_moment_asked_from(
) -> None:
    # Newest first, so everything after it is older still. The page staged
    # after it would be read only by an adapter that read on.
    provider = _Provider().answering(
        GET, THE_EVENT_SEARCH,
        _a_page(_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=12),
                _a_disabling_of(SOME_FLAG, at=BEFORE_THE_WINDOW, event_id=11),
                total=4),
        _a_page(_an_enabling_of(SOME_OTHER_FLAG, at=LATER_IN_THE_WINDOW, event_id=10),
                total=4)
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            the_answer_was([(SOME_FLAG, True)]),
            lambda _: _the_history_was_asked_from(provider, [0])
        ))


@pytest.mark.integration
def test_an_empty_page_ends_the_history_whatever_the_total_said() -> None:
    # Events dropped from the log between two pages leave a total the pages
    # never reach, which would otherwise be asked after for ever. The page
    # staged after the empty one would be read only by an adapter that read on.
    provider = _Provider().answering(
        GET, THE_EVENT_SEARCH,
        _a_page(_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=12), total=3),
        _a_page(total=3),
        _a_page(_an_enabling_of(SOME_OTHER_FLAG, at=INSIDE_THE_WINDOW, event_id=11), total=3)
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            the_answer_was([(SOME_FLAG, True)]),
            lambda _: _the_history_was_asked_from(provider, [0, 1])
        ))


@pytest.mark.integration
def test_a_change_pushed_onto_the_next_page_by_a_newer_one_is_read_once() -> None:
    # A change recorded between two pages moves every older one a place down,
    # so the first page's last is the second page's first. Read twice, it would
    # be a change made twice - and the second time, made in the wrong order.
    pushed = _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=11)
    provider = _Provider().answering(
        GET, THE_EVENT_SEARCH,
        _a_page(_a_disabling_of(SOME_FLAG, at=LATER_IN_THE_WINDOW, event_id=12), pushed,
                total=3),
        _a_page(pushed, _a_disabling_of(SOME_FLAG, at=SINCE, event_id=10), total=4)
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            the_answer_was([(SOME_FLAG, False), (SOME_FLAG, True), (SOME_FLAG, False)]),
            lambda _: _the_history_was_asked_from(provider, [0, 2])
        ))


@pytest.mark.integration
@pytest.mark.parametrize(
    "answer",
    [_failing_with(httpx2.ConnectError(REFUSED)), _answering_status(403),
     _answering_text("<html>login</html>"),
     _answering_json({"version": 1,
                      "events": [_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW)],
                      "totalEvents": 1}),
     _answering_json({"total": 1}),
     _answering_json({"events": None, "total": 1}),
     _answering_json_past_any_float({"events": [], "total": math.inf}),
     _answering_json_past_any_float({
         "events": [{**_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW), "id": math.inf}],
         "total": 1
     })],
    ids=["unreachable", "refused the credential", "not json", "the old route's answer",
         "no events", "events that are no list", "a total no whole number holds",
         "an event id no whole number holds"]
)
def test_a_history_that_could_not_be_read_is_unavailable_rather_than_empty(
    answer: _Answer
) -> None:
    # "Nothing changed" is a conclusion Mitigation acts on - it escalates. An
    # outage read as an empty history would look like an environment with
    # nothing to revert, which is a different incident entirely.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, answer)

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(an_error_was_raised(FlagProviderUnavailable))


@pytest.mark.integration
@pytest.mark.parametrize(
    "event",
    [
        _without(_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW), "createdAt"),
        {**_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW),
         "createdAt": "the day before yesterday"},
        _without(_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW), "id"),
        "dont-care"
    ],
    ids=["no moment", "a moment that is no moment", "no id", "no object"]
)
def test_a_history_holding_an_event_this_cannot_read_is_unavailable(event: Any) -> None:
    # Never a raw error: every caller of the history catches this failure
    # alone, and has an answer for a history nobody could read - a put-back
    # refused saying what it left. Anything else gets past every one of them.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(event))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(an_error_was_raised(FlagProviderUnavailable))


@pytest.mark.integration
def test_an_event_this_cannot_read_is_said_with_the_type_of_what_failed() -> None:
    # A `KeyError`'s own words are only the key it missed, and the key alone
    # says nothing of what went wrong.
    missing = "createdAt"
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _without(_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW), missing)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(_it_said(
            f"could not read flag history at [{DONT_CARE_BASE_URL}{THE_EVENT_SEARCH}]: "
            f"an answer in a shape this cannot read: {KeyError.__name__}: {missing!r}"
        ))


@pytest.mark.integration
def test_an_unreadable_history_says_where_it_was_asked() -> None:
    provider = _Provider().answering(
        GET, THE_EVENT_SEARCH, _failing_with(httpx2.ConnectError(REFUSED))
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(_it_said(
            f"could not read flag history at [{DONT_CARE_BASE_URL}{THE_EVENT_SEARCH}]: {REFUSED}"
        ))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("recorded", "expected"),
    [
        ([], []),
        ([_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, created_by=SOME_HUMAN)],
         [(SOME_FLAG, True)])
    ],
    ids=["nothing changed", "somebody changed it"]
)
def test_the_history_is_read_where_no_actor_is_configured(
    recorded: list[dict[str, Any]], expected: list[tuple[str, bool]]
) -> None:
    # Whose a change was is a question about each change, not about the read.
    # The write tier makes a change over this one read, and a flag nobody moved
    # since the plan is writable whoever Argus writes as: a history refused
    # before it was read, where Argus and its operators share a credential,
    # would hold back every write in that deployment.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(*recorded))

    Scenario() \
        .given(unleash := _unleash_over(provider, actor=NO_ACTOR)) \
        .when(lambda: _what_changed(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            the_answer_was(expected),
            lambda _: _it_was_asked_once(provider, GET, THE_EVENT_SEARCH)
        ))


# ---------------------------------------------------------------------------
# Whose change it was
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(
    ("created_by", "expected"),
    [
        (SOME_ARGUS_ACTOR, True),
        (SOME_ARGUS_ACTOR.upper(), True),
        (SOME_HUMAN, False),
        (None, False)
    ],
    ids=["argus", "argus in another case", "somebody else", "nobody recorded"]
)
def test_whether_argus_made_a_change_is_read_off_who_the_provider_says_made_it(
    created_by: str | None, *, expected: bool
) -> None:
    # Argus writes under a name of its own, so the author is what tells its own
    # revert from a human's. The case is ignored because the name is seeded in
    # one repository and compared in this one, and drift between the two would
    # switch the recognition off quietly. A change nobody is recorded for is not
    # Argus's: "the provider did not say" is not "Argus did it".
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, created_by=created_by)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider, actor=SOME_ARGUS_ACTOR)) \
        .when(lambda: _whether_argus_made_each(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([expected]))


@pytest.mark.integration
def test_no_change_is_said_to_be_argus_own_or_not_where_no_actor_is_configured() -> None:
    # Argus and its operators sharing one credential is a real deployment, and
    # there the provider cannot tell their changes apart. `None` on every change,
    # a change under the very name Argus would have used included.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        _a_disabling_of(SOME_FLAG, at=LATER_IN_THE_WINDOW, created_by=SOME_ARGUS_ACTOR,
                        event_id=13),
        _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, created_by=SOME_HUMAN,
                        event_id=12)
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider, actor=NO_ACTOR)) \
        .when(lambda: _whether_argus_made_each(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([None, None]))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("recorded", "expected"),
    [
        ([_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, created_by=SOME_HUMAN)], True),
        ([_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, created_by=None)], True),
        ([_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, created_by=SOME_ARGUS_ACTOR)],
         False),
        ([_an_enabling_of(SOME_OTHER_FLAG, at=INSIDE_THE_WINDOW, created_by=SOME_HUMAN)],
         False),
        ([_an_enabling_of(SOME_FLAG, at=BEFORE_THE_WINDOW, created_by=SOME_HUMAN)], False),
        ([], False)
    ],
    ids=["somebody else changed it", "nobody recorded changed it", "only argus changed it",
         "somebody else changed another flag", "somebody changed it before the moment asked",
         "nothing changed"]
)
def test_whether_anybody_else_changed_a_flag_since_a_moment(recorded: list[dict[str, Any]],
                                                            *, expected: bool) -> None:
    # What an undo consults before it writes: a change made after Argus's own is
    # somebody's deliberate decision, and putting the flag back would overwrite
    # it. A change nobody is recorded for counts as somebody else's - a flag left
    # as found can be put back by hand, and an overwritten decision cannot.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(*recorded))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.others_changed_since(SOME_SERVICE, SOME_FLAG, SINCE)) \
        .then(_it_answered(expected=expected))


@pytest.mark.integration
@pytest.mark.parametrize(
    "recorded",
    [[], [_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, created_by=SOME_HUMAN)]],
    ids=["nothing changed", "somebody changed it"]
)
def test_whether_anybody_else_changed_a_flag_is_not_answered_where_no_actor_is_configured(
    recorded: list[dict[str, Any]]
) -> None:
    # Nobody can say, and that includes a log with nothing in it. Told either
    # answer, an undo would act on a guess about whose write it was looking at.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(*recorded))

    Scenario() \
        .given(unleash := _unleash_over(provider, actor=NO_ACTOR)) \
        .when(lambda: unleash.others_changed_since(SOME_SERVICE, SOME_FLAG, SINCE)) \
        .then(_it_answered(expected=None))


@pytest.mark.integration
def test_whether_anybody_else_changed_a_flag_is_not_answered_where_the_history_could_not_be_read(
) -> None:
    # Not raised: "could not ask" is an answer the undo has a move for, and not
    # `False`, which is the difference between putting a change back and
    # overwriting a person.
    provider = _Provider().answering(
        GET, THE_EVENT_SEARCH, _failing_with(httpx2.ConnectError(REFUSED))
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.others_changed_since(SOME_SERVICE, SOME_FLAG, SINCE)) \
        .then(_it_answered(expected=None))


@pytest.mark.integration
def test_a_history_that_could_not_be_read_for_whether_anybody_else_changed_a_flag_is_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Answered as nobody-can-say, which is right, and which loses the reason -
    # so the reason is logged here, where the failure still is.
    provider = _Provider().answering(
        GET, THE_EVENT_SEARCH, _failing_with(httpx2.ConnectError(REFUSED))
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.others_changed_since(SOME_SERVICE, SOME_FLAG, SINCE)) \
        .then(one_record_was_logged(caplog, "flag_provider.unleash", logging.WARNING,
                                    "flag history could not be read",
                                    values={"flag": SOME_FLAG},
                                    failure=FlagProviderUnavailable))


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_the_provider_is_configured_by_the_variables_a_deployment_sets(tmp_path: Path) -> None:
    # The names a deployment sets them by: one renamed, that deployment
    # silently falls back to its default, or does not start.
    some_base_url = "http://kuki.invalid:4242"
    some_frontend_token = "default:staging.kuki-frontend-token"
    some_admin_token = "*:*.kuki-admin-token"
    some_project = "buki-project"
    some_service, some_service_s_project = "kuki-search", "default"
    some_environment = "staging"
    some_actor = "Kuki Buki"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"UNLEASH_BASE_URL={some_base_url}\n"
                           f"UNLEASH_FRONTEND_TOKEN={some_frontend_token}\n"
                           f"UNLEASH_ADMIN_TOKEN={some_admin_token}\n"
                           f"UNLEASH_PROJECT={some_project}\n"
                           f'UNLEASH_PROJECTS=[{{"service": "{some_service}", '
                           f'"project": "{some_service_s_project}"}}]\n'
                           f"UNLEASH_ENVIRONMENT={some_environment}\n"
                           f"UNLEASH_ACTOR={some_actor}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).model_dump()) \
        .then(the_answer_was(
            as_handed(UnleashSettings)(base_url=some_base_url,
                                       frontend_token=some_frontend_token,
                                       admin_token=some_admin_token,
                                       project=some_project,
                                       projects=(ServiceProject(
                                           service=some_service, project=some_service_s_project
                                       ),),
                                       environment=some_environment,
                                       actor=some_actor).model_dump()
        ))


@pytest.mark.unit
def test_the_one_project_is_said_to_tell_no_services_apart() -> None:
    # A change is reported with its flag and never with a service, so a second service's
    # flag would be read as one of the first's. Named by the variable, which is what
    # whoever is refused a start looks for.
    Scenario() \
        .given(settings := as_handed(UnleashSettings)(
            base_url=DONT_CARE_BASE_URL, frontend_token=SOME_FRONTEND_TOKEN
        )) \
        .when(lambda: settings.why_it_tells_no_services_apart((SOME_SERVICE,))) \
        .then(_it_says("UNLEASH_PROJECT"))


@pytest.mark.unit
def test_a_project_for_each_service_is_said_to_tell_them_apart() -> None:
    Scenario() \
        .given(settings := _settings(projects=A_PROJECT_EACH,
                                     frontend_token=A_TOKEN_OF_EVERY_PROJECT)) \
        .when(lambda: (
            settings.why_it_tells_no_services_apart((SOME_SERVICE, SOME_OTHER_SERVICE)),
            settings.why_it_leaves_a_service_out((SOME_SERVICE, SOME_OTHER_SERVICE))
        )) \
        .then(the_answer_was((None, None)))


@pytest.mark.unit
def test_a_service_left_out_of_the_projects_is_said_by_name_and_by_the_setting() -> None:
    # Declared for some of the services, the flags are not told apart for the rest, and
    # a deployment of the one service left out is as wrong as one of several.
    Scenario() \
        .given(settings := _settings(projects=A_PROJECT_EACH,
                                     frontend_token=A_TOKEN_OF_EVERY_PROJECT)) \
        .when(lambda: (
            settings.why_it_tells_no_services_apart((SOME_SERVICE, A_SERVICE_LEFT_OUT)),
            settings.why_it_leaves_a_service_out((A_SERVICE_LEFT_OUT,))
        )) \
        .then(all_of(
            lambda said: _it_says("UNLEASH_PROJECTS")(said[0]),
            lambda said: _it_says(f"[{A_SERVICE_LEFT_OUT}]")(said[0]),
            lambda said: _it_says(f"[{A_SERVICE_LEFT_OUT}]")(said[1])
        ))


@pytest.mark.unit
def test_no_projects_declared_leaves_no_service_out() -> None:
    # Every service's flags are then in the one project, which is what a deployment of
    # one service says.
    Scenario() \
        .given(settings := _settings()) \
        .when(lambda: settings.why_it_leaves_a_service_out((SOME_SERVICE,))) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize(("projects", "said"), [
    pytest.param(((SOME_SERVICE, SOME_SERVICE_S_PROJECT),
                  (SOME_SERVICE, SOME_OTHER_SERVICE_S_PROJECT)),
                 (f"[{SOME_SERVICE}]", "twice"), id="one-service-twice"),
    pytest.param(((SOME_SERVICE, SOME_SERVICE_S_PROJECT),
                  (SOME_OTHER_SERVICE, SOME_SERVICE_S_PROJECT)),
                 (f"[{SOME_SERVICE}]", f"[{SOME_OTHER_SERVICE}]", f"[{SOME_SERVICE_S_PROJECT}]"),
                 id="one-project-for-two-services")
])
def test_projects_that_tell_no_flag_s_service_are_refused(
    projects: tuple[tuple[str, str], ...], said: tuple[str, ...]
) -> None:
    Scenario() \
        .given(entries := tuple(ServiceProject(service=service, project=project)
                                for service, project in projects)) \
        .when(attempting(lambda: _settings(projects=entries,
                                           frontend_token=A_TOKEN_OF_EVERY_PROJECT))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            *(the_error_mentioned(part) for part in said)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("of_one", [SOME_SERVICE_S_PROJECT, SOME_PROJECT],
                         ids=["one-of-the-two", "neither"])
def test_an_evaluation_token_of_one_project_is_refused_where_another_is_declared(
    of_one: str
) -> None:
    # A flag of a project the token is not of is absent from what it is answered, as one
    # that is off is: switched off, it would be confirmed at the first look.
    some_secret = "kuki-secret"

    Scenario() \
        .given(token := f"{of_one}:{SOME_ENVIRONMENT}.{some_secret}") \
        .when(attempting(lambda: _settings(projects=A_PROJECT_EACH, frontend_token=token))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("UNLEASH_FRONTEND_TOKEN"),
            the_error_mentioned(f"[{of_one}]"),
            the_error_mentioned(SOME_OTHER_SERVICE_S_PROJECT),
            _it_never_said(some_secret)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("projects", "token"), [
    pytest.param(A_PROJECT_EACH, A_TOKEN_OF_EVERY_PROJECT, id="of-every-project"),
    # Which projects it lists is the server's to know, so it is taken at its word.
    pytest.param(A_PROJECT_EACH, A_TOKEN_OF_A_LIST_OF_PROJECTS, id="of-a-list"),
    pytest.param(A_PROJECT_EACH[:1], f"{SOME_SERVICE_S_PROJECT}:production.dont-care-secret",
                 id="of-the-one-declared"),
    pytest.param((), SOME_FRONTEND_TOKEN, id="nothing-declared")
])
def test_an_evaluation_token_that_may_see_every_project_declared_is_taken(
    projects: tuple[ServiceProject, ...], token: str
) -> None:
    Scenario() \
        .given(projects, token) \
        .when(lambda: _settings(projects=projects, frontend_token=token).projects) \
        .then(the_answer_was(projects))


@pytest.mark.unit
@pytest.mark.parametrize(("handed", "not_said"), [
    pytest.param({"frontend_token": SOME_FRONTEND_TOKEN}, "base_url", id="no-address"),
    pytest.param({"base_url": "", "frontend_token": SOME_FRONTEND_TOKEN}, "base_url",
                 id="an-empty-address"),
    pytest.param({"base_url": DONT_CARE_BASE_URL}, "frontend_token", id="no-token"),
    pytest.param({"base_url": DONT_CARE_BASE_URL, "frontend_token": ""}, "frontend_token",
                 id="an-empty-token")
])
def test_a_provider_nobody_said_how_to_reach_is_refused(
    handed: dict[str, str], not_said: str
) -> None:
    # Taken for the demo's, the process would start, and the first incident would
    # be what found out.
    Scenario() \
        .given(handed) \
        .when(attempting(lambda: as_handed(UnleashSettings).model_validate(handed))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("UnleashSettings"),
            the_error_mentioned(not_said)
        ))


@pytest.mark.unit
def test_a_provider_said_only_how_to_reach_has_the_rest_as_the_demo_seeds_it() -> None:
    # Spelled out, because defaults derived from the declarations would agree
    # with them whatever they said. The admin token is empty so a misconfigured
    # write server fails loudly rather than authenticating as nobody; the actor is
    # the name the Target Environment seeds.
    Scenario() \
        .when(lambda: as_handed(UnleashSettings)(
            base_url=DONT_CARE_BASE_URL, frontend_token=SOME_FRONTEND_TOKEN
        ).model_dump()) \
        .then(the_answer_was({
            "base_url": DONT_CARE_BASE_URL,
            "frontend_token": SOME_FRONTEND_TOKEN,
            "admin_token": "",
            "project": "default",
            "projects": (),
            "environment": "production",
            "actor": "Argus"
        }))


# ---------------------------------------------------------------------------
# Who gets a flag that is on
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_a_share_changed_on_a_flag_that_is_on_is_read_with_who_got_it_and_who_does() -> None:
    before = _a_strategy(SOME_STRATEGY, share="5")
    after = _a_strategy(SOME_STRATEGY)
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(_a_strategy_changed(
            SOME_FLAG, before=before, after=after, at=INSIDE_THE_WINDOW, created_by=SOME_HUMAN
        ))) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(after))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([AudienceChange(
            flag=SOME_FLAG, before="5% of users", after="everybody",
            occurred_at=INSIDE_THE_WINDOW, actor=SOME_HUMAN, made_by_argus=False
        )]))


# Whether the flag was on is what the next switch moved it from, else what the one before
# moved it to, and the provider is asked only where the window holds neither.
@pytest.mark.integration
@pytest.mark.parametrize(("switched", "on_now", "told"), [
    pytest.param([], True, True, id="on-now"),
    pytest.param([], False, False, id="off-now"),
    pytest.param([(ENABLED_EVENT, 10)], True, True, id="on-since-before-it"),
    pytest.param([(DISABLED_EVENT, 10)], False, False, id="off-since-before-it"),
    pytest.param([(DISABLED_EVENT, 12)], False, True, id="switched-off-after-it"),
    pytest.param([(ENABLED_EVENT, 12)], True, False, id="switched-on-after-it")
])
def test_who_gets_a_flag_changes_only_while_it_is_on(
    switched: list[tuple[str, int]], *, on_now: bool, told: bool
) -> None:
    before, after = _a_strategy(SOME_STRATEGY, share="5"), _a_strategy(SOME_STRATEGY, share="60")
    rows = [_an_event(kind, SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=event_id)
            for kind, event_id in switched]
    rows.append(_a_strategy_changed(SOME_FLAG, before=before, after=after, event_id=11))
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH,
                   _recording(*sorted(rows, key=lambda row: int(row["id"]), reverse=True))) \
        .answering(GET, _the_feature(SOME_FLAG),
                   _holding(SOME_FLAG, {SOME_ENVIRONMENT: on_now}, strategies=(after,)))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _who_got_what(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([(SOME_FLAG, "5% of users", "60% of users")] if told else []))


@pytest.mark.integration
@pytest.mark.parametrize(("changed", "now", "told"), [
    pytest.param({"after": _a_strategy(ANOTHER_STRATEGY, share="50")},
                 (_a_strategy(SOME_STRATEGY, share="5"), _a_strategy(ANOTHER_STRATEGY, share="50")),
                 ("no such rule", "50% of users"), id="added-beside-another"),
    pytest.param({"before": _a_strategy(ANOTHER_STRATEGY, share="50")},
                 (_a_strategy(SOME_STRATEGY, share="5"),),
                 ("50% of users", "no such rule"), id="one-of-two-removed"),
    # A flag that is on with no strategy is given to everybody.
    pytest.param({"after": _a_strategy(SOME_STRATEGY, share="5")},
                 (_a_strategy(SOME_STRATEGY, share="5"),),
                 ("everybody", "5% of users"), id="the-first-of-a-flag-that-is-on")
])
def test_a_strategy_added_or_removed_is_read_as_who_it_let_through(
    changed: dict[str, Any], now: tuple[dict[str, Any], ...], told: tuple[str, str]
) -> None:
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(_a_strategy_changed(SOME_FLAG, **changed))) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(*now))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _who_got_what(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([(SOME_FLAG, *told)]))


# A flag is given to whoever any of its strategies lets through, so what one of them lets
# through is nothing to anybody beside one that lets everybody through.
@pytest.mark.integration
@pytest.mark.parametrize(("changed", "now"), [
    # What the shop does to its flag that is seeded on, each time it starts.
    pytest.param({"after": _a_strategy(SOME_STRATEGY)}, (_a_strategy(SOME_STRATEGY),),
                 id="the-first-serves-everybody-still"),
    pytest.param({"before": _a_strategy(SOME_STRATEGY, share="5"),
                  "after": _a_strategy(SOME_STRATEGY, share="60")},
                 (_a_strategy(SOME_STRATEGY, share="60"), _a_strategy(ANOTHER_STRATEGY)),
                 id="updated-beside-one-to-everybody"),
    pytest.param({"after": _a_strategy(SOME_STRATEGY, share="5")},
                 (_a_strategy(SOME_STRATEGY, share="5"), _a_strategy(ANOTHER_STRATEGY)),
                 id="added-beside-one-to-everybody"),
    pytest.param({"before": _a_strategy(SOME_STRATEGY, share="5")},
                 (_a_strategy(ANOTHER_STRATEGY),), id="removed-beside-one-to-everybody"),
    pytest.param({"after": _a_strategy(SOME_STRATEGY, disabled=True)},
                 (_a_strategy(SOME_STRATEGY, disabled=True),
                  _a_strategy(ANOTHER_STRATEGY, share="5")), id="added-disabled"),
    pytest.param({"before": _a_strategy(SOME_STRATEGY, share="5", title="some title"),
                  "after": _a_strategy(SOME_STRATEGY, share="5", title="another title")},
                 (_a_strategy(SOME_STRATEGY, share="5"),), id="a-title-alone")
])
def test_a_change_that_moves_nobody_is_not_reported(
    changed: dict[str, Any], now: tuple[dict[str, Any], ...]
) -> None:
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(_a_strategy_changed(SOME_FLAG, **changed))) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(*now))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
def test_what_a_flag_had_beside_a_strategy_is_what_it_had_then_and_not_what_it_has() -> None:
    # The one to everybody was there at the first change, and gone by the second.
    everybody_s = _a_strategy(ANOTHER_STRATEGY)
    shares = [_a_strategy(SOME_STRATEGY, share=share) for share in ("5", "20", "60")]
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(
            _a_strategy_changed(SOME_FLAG, before=shares[1], after=shares[2], event_id=13),
            _a_strategy_changed(SOME_FLAG, before=everybody_s, event_id=12),
            _a_strategy_changed(SOME_FLAG, before=shares[0], after=shares[1], event_id=11)
        )) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(shares[2]))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _who_got_what(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            the_answer_was([(SOME_FLAG, "everybody", "no such rule"),
                            (SOME_FLAG, "20% of users", "60% of users")]),
            lambda _: _it_was_asked_once(provider, GET, _the_feature(SOME_FLAG))
        ))


# Unleash gives a flag a strategy as it is switched on, and switches one off with its last:
# one act, and one change.
@pytest.mark.integration
@pytest.mark.parametrize(("rows", "switched"), [
    pytest.param([_a_disabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=11),
                  _a_strategy_changed(SOME_FLAG, before=_a_strategy(SOME_STRATEGY), event_id=12)],
                 False, id="the-last-one-removed"),
    pytest.param([_a_strategy_changed(SOME_FLAG, before=_a_strategy(SOME_STRATEGY),
                                      after=_a_strategy(SOME_STRATEGY, disabled=True),
                                      event_id=11),
                  _a_disabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=12)],
                 False, id="the-only-one-disabled"),
    pytest.param([_a_strategy_changed(SOME_FLAG, after=_a_strategy(SOME_STRATEGY), event_id=11),
                  _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW, event_id=12)],
                 True, id="switched-on-for-the-first-time")
])
def test_a_strategy_changed_by_a_switch_is_the_switch_alone(rows: list[dict[str, Any]], *,
                                                            switched: bool) -> None:
    one_act = [_in_one_act_with("some-act", row) for row in rows]
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(*reversed(one_act)))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(all_of(
            _there_was_one_change(),
            lambda changes: the_answer_was([(SOME_FLAG, switched)])(_what_changed(changes))
        ))


@pytest.mark.integration
def test_a_strategy_changed_on_its_own_beside_a_switch_is_reported_after_it() -> None:
    given, widened = _a_strategy(SOME_STRATEGY, share="5"), _a_strategy(SOME_STRATEGY)
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(
            _a_strategy_changed(SOME_FLAG, before=given, after=widened, event_id=12),
            _in_one_act_with("the-switch", _an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW))
        )) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(widened))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: [type(change) for change in unleash.changes_since(SOME_SERVICE, SINCE)]) \
        .then(the_answer_was([FlagChange, AudienceChange]))


@pytest.mark.integration
def test_a_strategy_the_provider_kept_no_record_of_is_said_not_recorded() -> None:
    after = _a_strategy(SOME_STRATEGY, share="60")
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(
            {**_a_strategy_changed(SOME_FLAG, before=after, after=after), "preData": None}
        )) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(after))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _who_got_what(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was([(SOME_FLAG, "not recorded", "60% of users")]))


@pytest.mark.integration
def test_a_flag_that_is_gone_is_left_out_and_said_and_takes_no_other_with_it(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Nobody gets it, and there is nothing to put back.
    before, after = _a_strategy(SOME_STRATEGY, share="5"), _a_strategy(SOME_STRATEGY)
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(
            _a_strategy_changed(SOME_FLAG, before=before, after=after, event_id=12),
            _a_strategy_changed(SOME_OTHER_FLAG, before=before, after=after, event_id=11)
        )) \
        .answering(GET, _the_feature(SOME_FLAG), _answering_status(404)) \
        .answering(GET, _the_feature(SOME_OTHER_FLAG), _on_with(after))
    caplog.set_level(logging.INFO)

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _who_got_what(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            the_answer_was([(SOME_OTHER_FLAG, "5% of users", "everybody")]),
            one_record_was_logged(caplog, "flag_provider.unleash", logging.INFO,
                                  "flag is gone, so who it was given to is left out",
                                  values={"flag": SOME_FLAG})
        ))


@pytest.mark.integration
def test_a_flag_nobody_could_read_leaves_the_history_unread_rather_than_short() -> None:
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(_a_strategy_changed(
            SOME_FLAG, before=_a_strategy(SOME_STRATEGY, share="5"),
            after=_a_strategy(SOME_STRATEGY)
        ))) \
        .answering(GET, _the_feature(SOME_FLAG), _answering_status(503))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            an_error_was_raised(FlagProviderUnavailable),
            the_error_mentioned(f"could not read flag [{SOME_FLAG}]")
        ))


@pytest.mark.integration
def test_a_rule_that_says_no_share_leaves_the_switch_beside_it_read() -> None:
    # The provider keeps such a rule, and one on any flag of the service would otherwise
    # hide the switch the incident began with.
    says_no_share = _a_strategy(ANOTHER_STRATEGY, name="gradualRolloutUserId", parameters={})
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(
            _an_enabling_of(SOME_OTHER_FLAG, LATER_IN_THE_WINDOW, event_id=12),
            _a_strategy_changed(SOME_FLAG, after=says_no_share, event_id=11)
        )) \
        .answering(GET, _the_feature(SOME_FLAG),
                   _on_with(_a_strategy(SOME_STRATEGY, share="5"), says_no_share))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: [change.flag for change in unleash.changes_since(SOME_SERVICE, SINCE)]) \
        .then(the_answer_was([SOME_OTHER_FLAG]))


@pytest.mark.integration
def test_who_gets_a_flag_changed_in_another_environment_is_not_reported() -> None:
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(_a_strategy_changed(
        SOME_FLAG, before=_a_strategy(SOME_STRATEGY, share="5"), after=_a_strategy(SOME_STRATEGY),
        environment=SOME_OTHER_ENVIRONMENT
    )))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
def test_somebody_changing_who_gets_a_flag_is_somebody_else_changing_it() -> None:
    before, after = _a_strategy(SOME_STRATEGY, share="5"), _a_strategy(SOME_STRATEGY)
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording(_a_strategy_changed(
            SOME_FLAG, before=before, after=after, created_by=SOME_HUMAN
        ))) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(after))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.others_changed_since(SOME_SERVICE, SOME_FLAG, SINCE)) \
        .then(_it_answered(expected=True))


# ---------------------------------------------------------------------------
# Who is in a segment a flag is held to
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_the_segments_changed_are_searched_for_by_nothing_but_that_they_changed() -> None:
    # A segment's row names no flag, no project and no environment, so a search under
    # any of them never finds it.
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording())

    Scenario() \
        .given(unleash := _unleash_with_a_project_each(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(lambda _: the_answer_was([{
            "type": f"IS:{SEGMENT_UPDATED}", "offset": "0", "limit": THE_LARGEST_PAGE
        }])([dict(request.url.params)
             for request in provider.requests_to(GET, THE_SEGMENT_SEARCH)]))


@pytest.mark.integration
def test_a_segment_changed_is_a_change_of_each_flag_that_is_on_and_held_to_it() -> None:
    held_to_it = _a_strategy(SOME_STRATEGY, share="5", segments=(SOME_SEGMENT,))
    an_off_flag = "a-flag-that-is-off"
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording()) \
        .answering(GET, THE_SEGMENT_SEARCH, _recording(_a_segment_changed(
            SOME_SEGMENT, before=("some-user",), after=("some-user", "another-user"),
            created_by=SOME_HUMAN
        ))) \
        .answering(GET, _the_users_of_segment(SOME_SEGMENT), _used_by(
            (SOME_FLAG, SOME_PROJECT, SOME_ENVIRONMENT),
            (SOME_OTHER_FLAG, SOME_PROJECT, SOME_ENVIRONMENT),
            (an_off_flag, SOME_PROJECT, SOME_ENVIRONMENT),
            ("a-flag-elsewhere", SOME_PROJECT, SOME_OTHER_ENVIRONMENT)
        )) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(held_to_it)) \
        .answering(GET, _the_feature(SOME_OTHER_FLAG), _on_with(held_to_it)) \
        .answering(GET, _the_feature(an_off_flag),
                   _holding(an_off_flag, {SOME_ENVIRONMENT: False}, strategies=(held_to_it,)))
    said = {"before": "5% of users in segment 3 (1 value)",
            "after": "5% of users in segment 3 (2 values)",
            "occurred_at": INSIDE_THE_WINDOW, "actor": SOME_HUMAN, "made_by_argus": False}

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([AudienceChange.model_validate({"flag": flag, **said})
                              for flag in sorted((SOME_FLAG, SOME_OTHER_FLAG))]))


@pytest.mark.integration
@pytest.mark.parametrize(("before", "after", "told"), [
    pytest.param(("some-user",), ("another-user",),
                 [(SOME_FLAG, "everybody in segment 3 (1 value)",
                   "everybody in segment 3 (1 value) with other values")], id="other-users"),
    pytest.param(("some-user",), ("some-user",), [], id="its-name-alone")
])
def test_a_segment_holding_as_many_is_a_change_where_they_are_others(
    before: tuple[str, ...], after: tuple[str, ...], told: list[tuple[str, str, str]]
) -> None:
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording()) \
        .answering(GET, THE_SEGMENT_SEARCH,
                   _recording(_a_segment_changed(SOME_SEGMENT, before=before, after=after))) \
        .answering(GET, _the_users_of_segment(SOME_SEGMENT),
                   _used_by((SOME_FLAG, SOME_PROJECT, SOME_ENVIRONMENT))) \
        .answering(GET, _the_feature(SOME_FLAG),
                   _on_with(_a_strategy(SOME_STRATEGY, segments=(SOME_SEGMENT,))))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _who_got_what(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was(told))


# Who uses a segment is asked as it stands, and a strategy may have let it go since or taken
# it up since. A segment that is gone is used by nobody now, however that is answered.
@pytest.mark.integration
@pytest.mark.parametrize("used_now", [
    pytest.param(_used_by(), id="nobody"),
    pytest.param(_answering_status(404), id="gone")
])
@pytest.mark.parametrize(("changed_since", "told"), [
    pytest.param({"before": _a_strategy(SOME_STRATEGY, segments=(SOME_SEGMENT,)),
                  "after": _a_strategy(SOME_STRATEGY)},
                 [(SOME_FLAG, "everybody in segment 3 (1 value)",
                   "everybody in segment 3 (2 values)"),
                  (SOME_FLAG, "everybody in segment 3", "everybody")], id="let-go-since"),
    pytest.param({"before": _a_strategy(SOME_STRATEGY, share="5"),
                  "after": _a_strategy(SOME_STRATEGY, segments=(SOME_SEGMENT,))},
                 [(SOME_FLAG, "5% of users", "everybody in segment 3")], id="taken-up-since")
])
def test_a_flag_was_held_to_a_segment_by_what_it_was_then(
    used_now: _Answer, changed_since: dict[str, Any], told: list[tuple[str, str, str]]
) -> None:
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH,
                   _recording(_a_strategy_changed(SOME_FLAG, event_id=12, **changed_since))) \
        .answering(GET, THE_SEGMENT_SEARCH, _recording(_a_segment_changed(
            SOME_SEGMENT, before=("some-user",), after=("some-user", "another-user"), event_id=11
        ))) \
        .answering(GET, _the_users_of_segment(SOME_SEGMENT), used_now) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(changed_since["after"]))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: _who_got_what(unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(the_answer_was(told))


@pytest.mark.integration
def test_a_segment_is_nothing_to_a_flag_everybody_gets_by_another_strategy() -> None:
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording()) \
        .answering(GET, THE_SEGMENT_SEARCH, _recording(_a_segment_changed(
            SOME_SEGMENT, before=("some-user",), after=("another-user",)
        ))) \
        .answering(GET, _the_users_of_segment(SOME_SEGMENT),
                   _used_by((SOME_FLAG, SOME_PROJECT, SOME_ENVIRONMENT))) \
        .answering(GET, _the_feature(SOME_FLAG),
                   _on_with(_a_strategy(SOME_STRATEGY, segments=(SOME_SEGMENT,)),
                            _a_strategy(ANOTHER_STRATEGY)))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
def test_a_flag_of_another_service_held_to_a_segment_is_not_reported() -> None:
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording()) \
        .answering(GET, THE_SEGMENT_SEARCH, _recording(_a_segment_changed(
            SOME_SEGMENT, before=("some-user",), after=("another-user",)
        ))) \
        .answering(GET, _the_users_of_segment(SOME_SEGMENT),
                   _used_by((SOME_OTHER_FLAG, SOME_OTHER_SERVICE_S_PROJECT, SOME_ENVIRONMENT)))

    Scenario() \
        .given(unleash := _unleash_with_a_project_each(provider)) \
        .when(lambda: unleash.changes_since(SOME_SERVICE, SINCE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
@pytest.mark.parametrize("answer", [
    pytest.param(_answering_status(403), id="refused"),
    pytest.param(_failing_with(httpx2.ConnectError(REFUSED)), id="unreachable"),
    pytest.param(_answering_json({"kuki": []}), id="in-another-shape")
])
def test_a_segment_whose_users_nobody_could_read_leaves_the_history_unread(
    answer: _Answer
) -> None:
    provider = _Provider() \
        .answering(GET, THE_EVENT_SEARCH, _recording()) \
        .answering(GET, THE_SEGMENT_SEARCH, _recording(_a_segment_changed(
            SOME_SEGMENT, before=("some-user",), after=("another-user",)
        ))) \
        .answering(GET, _the_users_of_segment(SOME_SEGMENT), answer)

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            an_error_was_raised(FlagProviderUnavailable),
            the_error_mentioned(f"could not read what uses segment [{SOME_SEGMENT}]")
        ))


# ---------------------------------------------------------------------------
# A switch of a flag only some users get
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("held_to", [
    pytest.param(_a_strategy(SOME_STRATEGY, share="5"), id="a-share"),
    pytest.param(_a_strategy(SOME_STRATEGY, segments=(SOME_SEGMENT,)), id="a-segment"),
    pytest.param(_a_strategy(SOME_STRATEGY, name="userWithId",
                             parameters={"userIds": "some-user"}), id="named-users")
])
def test_a_flag_only_some_users_get_is_confirmed_by_what_the_provider_holds(
    held_to: dict[str, Any]
) -> None:
    # Evaluation is asked with no user, and says such a flag is off whether it is or not.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=True), _accepting()) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(held_to)) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=True).flag) \
        .then(all_of(
            the_answer_was(SOME_FLAG),
            lambda _: _evaluation_was_read(provider, times=0)
        ))


@pytest.mark.integration
def test_a_flag_only_some_users_get_is_waited_for_until_the_provider_holds_it_so() -> None:
    held_to = _a_strategy(SOME_STRATEGY, share="5")
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, _the_feature(SOME_FLAG),
                   _on_with(held_to), _on_with(held_to),
                   _holding(SOME_FLAG, {SOME_ENVIRONMENT: False}, strategies=(held_to,)))
    waits: list[float] = []

    Scenario() \
        .given(unleash := _unleash_over(provider, sleep=waits.append)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False).flag) \
        .then(all_of(
            the_answer_was(SOME_FLAG),
            lambda _: the_answer_was(3)(len(provider.requests_to(GET, _the_feature(SOME_FLAG))))
        ))


@pytest.mark.integration
def test_a_flag_only_some_users_get_that_never_changes_carries_what_puts_it_back() -> None:
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(_a_strategy(SOME_STRATEGY, share="5")))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(all_of(
            _it_said(f"flag [{SOME_FLAG}] was accepted as OFF but the provider still holds it ON"),
            _it_failed_the_write(known_not_applied=False, left_behind=FlagUndo(
                flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True,
                environment=SOME_ENVIRONMENT, written_at=None
            ))
        ))


@pytest.mark.integration
def test_a_flag_whose_rule_cannot_be_read_and_never_changes_carries_what_puts_it_back() -> None:
    # The provider took the write. Whom the flag is given to is one question about it, and
    # a rule in a shape nobody expected does not make what was done unknown.
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=True), _accepting()) \
        .answering(GET, _the_feature(SOME_FLAG), _on_with(A_RULE_NOBODY_CAN_READ)) \
        .answering(GET, THE_EVALUATION, _evaluating())

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=True))) \
        .then(all_of(
            _it_said(f"flag [{SOME_FLAG}] was accepted as ON but still evaluates OFF"),
            _it_failed_the_write(known_not_applied=False, left_behind=FlagUndo(
                flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=False,
                environment=SOME_ENVIRONMENT, written_at=None
            ))
        ))


@pytest.mark.integration
@pytest.mark.parametrize("held", [
    pytest.param(_on_with(), id="no-strategy"),
    pytest.param(_on_with(_a_strategy(SOME_STRATEGY, share="5"), _a_strategy(ANOTHER_STRATEGY)),
                 id="everybody-by-one-of-two"),
    # What the flag is held to is then not known, and evaluation is asked as ever.
    pytest.param(_answering_status(503), id="nobody-could-say"),
    pytest.param(_on_with(A_RULE_NOBODY_CAN_READ), id="a-rule-nobody-can-read")
])
def test_any_other_flag_is_confirmed_by_evaluation(held: _Answer) -> None:
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=True), _accepting()) \
        .answering(GET, _the_feature(SOME_FLAG), held) \
        .answering(GET, THE_EVALUATION, _evaluating(), _evaluating(SOME_FLAG))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=True).flag) \
        .then(all_of(
            the_answer_was(SOME_FLAG),
            lambda _: _evaluation_was_read(provider, times=2)
        ))


# ---------------------------------------------------------------------------
# What a failure is said as
# ---------------------------------------------------------------------------


# The two reads, each by the route it asks and the words its failure begins
# with.
THE_READS = [
    pytest.param(_the_feature(SOME_FLAG), lambda unleash: unleash.state_of(SOME_SERVICE, SOME_FLAG),
                 f"could not read flag [{SOME_FLAG}] at "
                 f"[{DONT_CARE_BASE_URL}{_the_feature(SOME_FLAG)}]",
                 id="a-flags-state"),
    pytest.param(THE_EVENT_SEARCH, lambda unleash: unleash.changes_since(SOME_SERVICE, SINCE),
                 f"could not read flag history at [{DONT_CARE_BASE_URL}{THE_EVENT_SEARCH}]",
                 id="the-history")
]


@pytest.mark.integration
@pytest.mark.parametrize(("route", "read", "unreadable"), THE_READS)
def test_an_answer_that_is_not_json_is_said_to_be_in_a_shape_this_cannot_read(
        route: str, read: Callable[[Unleash], object], unreadable: str) -> None:
    # A login page answered 200: the provider was reached, and what came back is
    # no answer of its. The parser's words alone read as an outage.
    provider = _Provider().answering(GET, route, _answering_text("<html>login</html>"))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: read(unleash))) \
        .then(all_of(
            an_error_was_raised(FlagProviderUnavailable),
            _it_began(f"{unreadable}: an answer in a shape this cannot read: "
                      f"{json.JSONDecodeError.__name__}: ")
        ))


@pytest.mark.integration
@pytest.mark.parametrize(("route", "read", "unreadable"), THE_READS)
def test_an_error_status_is_said_as_unleash_answered_it(
        route: str, read: Callable[[Unleash], object], unreadable: str) -> None:
    # The HTTP library's own sentence says the address a second time and sends a
    # reader to a page about status codes.
    provider = _Provider().answering(GET, route, _answering_status(500))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: read(unleash))) \
        .then(_it_said(f"{unreadable}: Unleash answered 500 Internal Server Error"))


@pytest.mark.integration
def test_a_write_answered_an_error_status_is_said_as_unleash_answered_it() -> None:
    provider = _Provider().answering(
        POST, _the_toggle_of(SOME_FLAG, enabled=False), _answering_status(500)
    )

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(_it_said(
            f"could not set flag [{SOME_FLAG}] {flag_state_name(enabled=False)} at "
            f"[{DONT_CARE_BASE_URL}{_the_toggle_of(SOME_FLAG, enabled=False)}]: "
            f"Unleash answered 500 Internal Server Error"
        ))


@pytest.mark.integration
def test_a_write_whose_confirming_was_answered_an_error_status_is_said_as_unleash_answered_it(
) -> None:
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _answering_status(500))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(_it_said(
            f"could not confirm flag [{SOME_FLAG}] is {flag_state_name(enabled=False)}: "
            f"Unleash answered 500 Internal Server Error"
        ))


@pytest.mark.integration
def test_a_write_whose_confirming_failed_with_no_words_is_said_by_its_type() -> None:
    provider = _Provider() \
        .answering(POST, _the_toggle_of(SOME_FLAG, enabled=False), _accepting()) \
        .answering(GET, THE_EVALUATION, _failing_with(httpx2.PoolTimeout("")))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.set(SOME_SERVICE, SOME_FLAG, enabled=False))) \
        .then(_it_said(
            f"could not confirm flag [{SOME_FLAG}] is {flag_state_name(enabled=False)}: "
            f"{httpx2.PoolTimeout.__name__}"
        ))


@pytest.mark.integration
@pytest.mark.parametrize(("route", "read", "unreadable"), THE_READS)
def test_a_request_that_failed_with_no_words_is_said_by_its_type(
        route: str, read: Callable[[Unleash], object], unreadable: str) -> None:
    # What the shared client raises where no connection came free in time. In its
    # own words alone, the failure would stop at its own colon.
    provider = _Provider().answering(GET, route, _failing_with(httpx2.PoolTimeout("")))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: read(unleash))) \
        .then(_it_said(f"{unreadable}: {httpx2.PoolTimeout.__name__}"))


@pytest.mark.integration
@pytest.mark.parametrize("missing", ["featureName", "createdBy"], ids=["the-flag", "the-actor"])
def test_a_change_holding_something_that_is_not_text_is_said_by_the_providers_field_alone(
        missing: str) -> None:
    # By the provider's own name, and without what was held: a failure is logged
    # with everything that caused it.
    held = "some-held-value"
    provider = _Provider().answering(GET, THE_EVENT_SEARCH, _recording(
        {**_an_enabling_of(SOME_FLAG, at=INSIDE_THE_WINDOW), missing: [held]}
    ))

    Scenario() \
        .given(unleash := _unleash_over(provider)) \
        .when(attempting(lambda: unleash.changes_since(SOME_SERVICE, SINCE))) \
        .then(all_of(
            _it_said(
                f"could not read flag history at [{DONT_CARE_BASE_URL}{THE_EVENT_SEARCH}]: "
                f"an answer in a shape this cannot read: TypeError: [{missing}] is list, not text"
            ),
            _its_logged_chain_left_out(held)
        ))


def _there_was_one_change() -> Assertion[list[RecordedFlagChange]]:
    def assertion(changes: list[RecordedFlagChange]) -> bool:
        if len(changes) != 1:
            raise AssertionError(f"Expected one change, got {changes}.")

        return True

    return assertion


def _its_logged_chain_left_out(held: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        logged = "".join(traceback.format_exception(error)) if error is not None else ""

        if held in logged:
            raise AssertionError(f"Expected the logged failure to leave out [{held}], got {logged}")

        return True

    return assertion


def _what_changed(changes: list[RecordedFlagChange]) -> list[tuple[str, bool]]:
    """Which flags were switched, and which way each went - the pair rather than
    either half, since the right flag read backwards is the failure that
    matters."""
    return [(change.flag, change.enabled) for change in the_switches_among(changes)]


def _who_got_what(changes: list[RecordedFlagChange]) -> list[tuple[str, str, str]]:
    """Each change of who gets a flag: the flag, who did and who does."""
    return [(change.flag, change.before, change.after) for change in changes
            if isinstance(change, AudienceChange)]


def _whether_argus_made_each(changes: list[RecordedFlagChange]) -> list[bool | None]:
    return [change.made_by_argus for change in changes]


def _every_request_to_carried(provider: _Provider,
                              method: str,
                              path: str,
                              credential: str) -> bool:
    """That the route was asked, and asked under this credential every time.

    Read off the requests rather than inferred from the answer, because the
    stand-in answers whatever it is asked under - it is not the provider and
    does not refuse a credential.
    """
    asked = provider.requests_to(method, path)

    if not asked:
        raise AssertionError(
            f"Expected a {method} to [{path}], and the provider was asked "
            f"{[(request.method, request.url.path) for request in provider.asked]}."
        )

    carried = [request.headers.get(AUTHORIZATION_HEADER) for request in asked]

    if any(each != credential for each in carried):
        raise AssertionError(
            f"Expected every {method} to [{path}] to carry [{credential}], and they "
            f"carried {carried}"
        )

    return True


def _it_was_asked_once(provider: _Provider, method: str, path: str) -> bool:
    asked = provider.requests_to(method, path)

    if len(asked) != 1:
        raise AssertionError(
            f"Expected one {method} to [{path}], and the provider was asked "
            f"{[(request.method, request.url.path) for request in provider.asked]}."
        )

    return True


def _nothing_was_asked(provider: _Provider) -> bool:
    if provider.asked:
        raise AssertionError(
            f"Expected the provider asked nothing, and it was asked "
            f"{[(request.method, request.url.path) for request in provider.asked]}."
        )

    return True


def _the_history_was_asked(provider: _Provider, queries: list[dict[str, str]]) -> bool:
    """Every query the event search was asked, in order - whole, so a filter or
    a bound nobody meant to send is caught as surely as one missing."""
    asked = [dict(request.url.params) for request in provider.requests_to(GET, THE_EVENT_SEARCH)]

    if asked != queries:
        raise AssertionError(f"Expected the event search asked {queries}, got {asked}.")

    return True


def _the_history_was_asked_from(provider: _Provider, offsets: list[int]) -> bool:
    """Where each page of the event search was asked from, in order, each as
    large as the provider serves one."""
    asked = [
        (request.url.params.get("offset"), request.url.params.get("limit"))
        for request in provider.requests_to(GET, THE_EVENT_SEARCH)
    ]
    expected = [(str(offset), THE_LARGEST_PAGE) for offset in offsets]

    if asked != expected:
        raise AssertionError(
            f"Expected the event search asked from (offset, limit) {expected}, got {asked}."
        )

    return True


def _evaluation_was_read(provider: _Provider, times: int) -> bool:
    """Counted rather than "more than once", because the provider lags by a known
    number of reads: fewer means it returned early, more that it kept asking
    after the provider had caught up."""
    read = len(provider.requests_to(GET, THE_EVALUATION))

    if read != times:
        raise AssertionError(f"Expected evaluation read [{times}] times, got [{read}].")

    return True


def _it_waited_between_looks_alone(provider: _Provider, waits: list[float]) -> bool:
    looks = len(provider.requests_to(GET, THE_EVALUATION))

    if looks < 2 or len(waits) != looks - 1 or any(wait <= 0 for wait in waits):
        raise AssertionError(
            f"Expected a wait between each of several looks at evaluation and the next, "
            f"and none after the last: it looked [{looks}] times and waited {waits} seconds."
        )

    return True


def _it_answered(*, expected: bool | None) -> Assertion[bool | None]:
    """`is` rather than `==`: `None` and `False` are the whole distinction here."""
    def assertion(answer: object) -> bool:
        if answer is not expected:
            raise AssertionError(f"Expected the answer [{expected}], got [{answer}].")

        return True

    return assertion


def _it_said(expected: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if str(error) != expected:
            raise AssertionError(f"Expected the failure to say [{expected}], got [{error}].")

        return True

    return assertion


def _it_began(expected: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if not str(error).startswith(expected):
            raise AssertionError(
                f"Expected the failure to begin [{expected}], got [{error}]."
            )

        return True

    return assertion


def _it_failed_the_write(*, known_not_applied: bool,
                         left_behind: FlagUndo | None) -> Assertion[Exception | None]:
    """The write's failure, and both things it says of the flag: whether the
    write is known not to have landed, and what puts it back if it did.

    Every wrong field reported together, since a failure saying it left nothing
    while carrying an undo is two mistakes and the second is the costly one.
    """
    def assertion(error: Exception | None) -> bool:
        if not isinstance(error, FlagWriteFailed):
            raise AssertionError(
                f"Expected the write to fail as FlagWriteFailed, and what was raised "
                f"was {error!r}."
            )

        wanted: dict[str, object] = {
            "known_not_applied": known_not_applied, "left_behind": left_behind
        }
        wrong = {
            name: (expected, getattr(error, name))
            for name, expected in wanted.items()
            if getattr(error, name) != expected
        }

        if wrong:
            raise AssertionError(
                f"Expected the failure to say {wanted}, and {wrong} differed "
                f"(expected, got): [{error}]."
            )

        return True

    return assertion


def _settings_read_from(env_file: Path) -> UnleashSettings:
    """The provider's settings as read from `env_file` alone - everything else
    inherited, and nothing from the environment the suite runs in."""
    class ReadFromThatFile(UnleashSettings):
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


def _it_never_said(secret: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if secret in str(error):
            raise AssertionError(f"Expected the refusal to keep [{secret}] to itself, got "
                                 f"[{error}].")

        return True

    return assertion


def _it_says(expected: str) -> Assertion[str | None]:
    def assertion(said: str | None) -> bool:
        if said is None or expected not in said:
            raise AssertionError(f"Expected [{expected}] said, got [{said}].")

        return True

    return assertion
