"""Whether the double still answers as the Unleash it stands in for.

Every suite that switches or reads a flag asks `unleash_double` and believes
what it says back. That belief is what is checked here, the one way it can be:
the same request made of both, after the same things were done to both, and
every field the double answers with required to be one Unleash answers with,
saying the same. Fields Unleash sends and the double does not are not looked
at: the double answers the part of Unleash that Argus reads.

What a field can only say for the party that answered - an event's id, the
moment it was recorded - is compared as a shape. What a request for something
that is not there is answered with is compared by its status alone: the words
are Unleash's own, and nothing reads them.

The real half is the Target Service's own provider, brought up by the contract
session from the shop's compose file, and reached with the two tokens that file
seeds it with. Each case makes a flag of its own there and archives it at
the end. The provider's event log is an audit log, kept whatever happens to the
flag, so the cases read the newest rows of it only, and only after writing
them: they run one at a time, so those are the case's own.

Two cases need a second project there, which the open-source Unleash has no
route to make. It answers for one written to its database as for its own, so
that is where the row is put.

Left out, because the double leaves them out: which token may ask what, a token
of a list of projects, an error's body, the strategy Unleash adds to a flag
switched on with none, and how long evaluation takes to follow a write. Where a
case needs evaluation to have followed, it waits for the real one as Argus's
adapter does - a few looks, a fifth of a second apart - and that wait is
Unleash's own clock, which no test can inject.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from uuid import uuid4

import httpx2
import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from fastapi.testclient import TestClient
from unleash_double import HeldByUnleash, serving
from unleash_double.provider import ANOTHER_ENVIRONMENT, DISABLED_EVENT, ENABLED_EVENT

# The Target Service's provider, as the shop's compose file publishes it, and
# the two tokens that file has it create on its first start
# (`INIT_ADMIN_API_TOKENS`, `INIT_FRONTEND_API_TOKENS`). The frontend token is
# bound to `production`, so that is the environment every case switches in.
THE_REAL_ONE: Final = "http://localhost:4242"
THE_ADMIN_TOKEN: Final = "*:*.argus-demo-admin-token"
THE_FRONTEND_TOKEN: Final = "default:production.argus-demo-frontend-token"
THE_PROJECT: Final = "default"
THE_ENVIRONMENT: Final = "production"

# That provider's own database, as the same file publishes it, and the project
# written there for the cases about more than one.
THE_REAL_ONE_S_DATABASE: Final = "postgresql://unleash:unleash@localhost:5433/unleash"
ANOTHER_PROJECT: Final = "contract-another-project"
EVERY_PROJECT: Final = "*"

# Where the double is asked. Nothing listens there: the transport answers.
THE_DOUBLE_S_ADDRESS: Final = "http://unleash.invalid"

# Unleash's routes, as Argus's adapter asks them.
EVALUATION: Final = "/api/frontend"
EVENT_SEARCH: Final = "/api/admin/search/events"
EVENT_LOG: Final = "/api/admin/events"
FEATURES: Final = f"/api/admin/projects/{THE_PROJECT}/features"
API_TOKENS: Final = "/api/admin/api-tokens"
PROJECT_ENVIRONMENTS: Final = f"/api/admin/projects/{THE_PROJECT}/environments"

# The search the adapter makes for the history of this environment's switches.
THE_ADAPTER_S_SEARCH: Final = {
    "type": f"IS_ANY_OF:{ENABLED_EVENT},{DISABLED_EVENT}",
    "environment": f"IS:{THE_ENVIRONMENT}"
}
# Both kinds of switch, in any environment.
EVERY_SWITCH: Final = {"type": f"IS_ANY_OF:{ENABLED_EVENT},{DISABLED_EVENT}"}

# How an event's moment is written: milliseconds, and `Z` for UTC.
AN_EVENT_S_MOMENT: Final = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")

# Past both page sizes the search and the older log cut at - 50 by default and
# 100 for the log - so a page cut at either shows.
MORE_THAN_EVERY_PAGE: Final = 101

# The adapter's own bound on waiting for evaluation to follow a write.
EVALUATION_LOOKS: Final = 25
SECONDS_BETWEEN_LOOKS: Final = 0.2

REQUEST_TIMEOUT_SECONDS: Final = 10.0

NO_SUCH_FLAG: Final = "no-such-flag"
NO_SUCH_PROJECT: Final = "no-such-project"
NO_SUCH_ENVIRONMENT: Final = "no-such-environment"
NO_SUCH_STATE: Final = "sideways"


@dataclass(frozen=True)
class _Party:
    """One of the two: where it is asked, and how a flag is put into a state
    there before a case asks it anything."""

    name: str
    admin: httpx2.Client
    frontend: httpx2.Client

    def read(self, flag: str) -> httpx2.Response:
        return self.admin.get(f"{FEATURES}/{flag}")

    def switch_on_in(self, project: str, flag: str) -> None:
        self.admin.post(
            f"{_the_features_of(project)}/{flag}/environments/{THE_ENVIRONMENT}/on"
        ).raise_for_status()

    def switch(self,
               flag: str,
               *,
               enabled: bool,
               environment: str = THE_ENVIRONMENT) -> httpx2.Response:
        return self.admin.post(
            f"{FEATURES}/{flag}/environments/{environment}/{'on' if enabled else 'off'}"
        )

    def search(self, **query: str) -> dict[str, Any]:
        found: dict[str, Any] = self.admin.get(EVENT_SEARCH, params=query).raise_for_status().json()

        return found

    def evaluating(self, token: str = THE_FRONTEND_TOKEN) -> list[dict[str, Any]]:
        toggles: list[dict[str, Any]] = (
            self.frontend.get(EVALUATION, headers={"Authorization": token})
            .raise_for_status().json()["toggles"]
        )

        return toggles


@dataclass(frozen=True)
class _InAnotherProject:
    """A flag of the case's own in a second project, and an evaluation token of each
    project and of every one, by the project it is of."""

    flag: str
    tokens: dict[str, str]


@dataclass(frozen=True)
class _Both:
    unleash: _Party
    double: _Party
    held: HeldByUnleash
    flag: str

    def staged(self, *, enabled: bool) -> None:
        """The flag in `enabled` in this environment and the other state in the
        other, at both: as the double holds every flag it is staged with. At the
        real one by switching it, which the double is not told of - so those
        rows are older than anything a case writes."""
        self.held.hold(self.flag, enabled=enabled)
        self.unleash.switch(self.flag, enabled=not enabled,
                            environment=ANOTHER_ENVIRONMENT).raise_for_status()

        if enabled:
            self.unleash.switch(self.flag, enabled=True).raise_for_status()

    def each(self, ask: Callable[[_Party], Any]) -> tuple[Any, Any]:
        """What each answers `ask` with: Unleash's first."""
        return ask(self.unleash), ask(self.double)


@pytest.fixture(scope="module")
def as_unleash_ships() -> Iterator[None]:
    """The real one's project in both the environments Unleash ships with, as
    the double's is, for as long as these cases run.

    The shop takes `development` out of the project as it starts, so that its
    flag has one toggle and not two - and the contract session starts the shop.
    The double keeps both, so that a caller reading or switching the wrong one
    shows. Put back here, and taken out again after, so the shop is left as it
    left itself.
    """
    with httpx2.Client(base_url=THE_REAL_ONE, timeout=REQUEST_TIMEOUT_SECONDS,
                       headers={"Authorization": THE_ADMIN_TOKEN}) as admin:
        put_back = admin.post(PROJECT_ENVIRONMENTS, json={"environment": ANOTHER_ENVIRONMENT})

        if put_back.status_code != httpx2.codes.CONFLICT:
            put_back.raise_for_status()

        try:
            yield
        finally:
            if put_back.status_code != httpx2.codes.CONFLICT:
                admin.delete(f"{PROJECT_ENVIRONMENTS}/{ANOTHER_ENVIRONMENT}").raise_for_status()


@pytest.fixture
def both(as_unleash_ships: None) -> Iterator[_Both]:
    """A flag of the case's own, made at the real one and staged at a double of
    its own, and the real one's flag archived at the end."""
    flag = f"contract-{uuid4().hex[:12]}"

    with httpx2.Client(base_url=THE_REAL_ONE, timeout=REQUEST_TIMEOUT_SECONDS,
                       headers={"Authorization": THE_ADMIN_TOKEN}) as admin, \
            httpx2.Client(base_url=THE_REAL_ONE, timeout=REQUEST_TIMEOUT_SECONDS) as frontend:
        admin.post(FEATURES, json={"name": flag}).raise_for_status()
        held = HeldByUnleash(environment=THE_ENVIRONMENT, project=THE_PROJECT,
                             signed_in_as=_the_name_of(admin, THE_ADMIN_TOKEN),
                             now=datetime.now(UTC), evaluation_lags=False)
        transport = _answered_by(held)

        try:
            yield _Both(
                unleash=_Party("Unleash", admin, frontend),
                double=_Party(
                    "the double",
                    httpx2.Client(base_url=THE_DOUBLE_S_ADDRESS, transport=transport),
                    httpx2.Client(base_url=THE_DOUBLE_S_ADDRESS, transport=transport)
                ),
                held=held,
                flag=flag
            )
        finally:
            # Archived and left there. Deleted straight after, Unleash 8.1.0
            # dies: archiving tells a listener that records the flag's
            # lifecycle, whose row then names a flag already gone, and the
            # foreign key's refusal is thrown where nothing catches it.
            admin.delete(f"{FEATURES}/{flag}").raise_for_status()


@pytest.fixture
def in_another_project(both: _Both) -> Iterator[_InAnotherProject]:
    """A second flag, off, in a second project at each, and the tokens to evaluate
    under. The flag is archived and the tokens deleted at the end; the project
    stays, since the archived flag is still in it."""
    flag = f"contract-{uuid4().hex[:12]}"
    features = _the_features_of(ANOTHER_PROJECT)
    admin = both.unleash.admin

    with psycopg.connect(THE_REAL_ONE_S_DATABASE) as database:
        database.execute("INSERT INTO projects (id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                         (ANOTHER_PROJECT, ANOTHER_PROJECT))
        database.execute("INSERT INTO project_environments (project_id, environment_name) "
                         "VALUES (%s, %s) ON CONFLICT DO NOTHING",
                         (ANOTHER_PROJECT, THE_ENVIRONMENT))

    admin.post(features, json={"name": flag}).raise_for_status()
    both.held.hold(flag, enabled=False, project=ANOTHER_PROJECT)
    tokens = {project: _a_token_of(admin, project)
              for project in (THE_PROJECT, ANOTHER_PROJECT, EVERY_PROJECT)}

    try:
        yield _InAnotherProject(flag, tokens)
    finally:
        for token in tokens.values():
            admin.delete(f"{API_TOKENS}/{token}").raise_for_status()

        admin.delete(f"{features}/{flag}").raise_for_status()


@pytest.mark.contract
@pytest.mark.parametrize("enabled", [True, False], ids=["on", "off"])
def test_a_flag_is_read_from_the_double_as_from_unleash(both: _Both, *, enabled: bool) -> None:
    Scenario() \
        .given(calling(lambda: both.staged(enabled=enabled))) \
        .when(lambda: both.each(lambda party: _as_read(party.read(both.flag)))) \
        .then(_it_says_everything_the_double_does())


@pytest.mark.contract
def test_a_switch_is_answered_by_the_double_as_by_unleash(both: _Both) -> None:
    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(
            lambda party: _as_answered(party.switch(both.flag, enabled=True))
        )) \
        .then(_it_says_everything_the_double_does())


@pytest.mark.contract
def test_a_switch_leaves_the_other_environment_as_it_was_at_both(both: _Both) -> None:
    def switched_and_read(party: _Party) -> Any:
        party.switch(both.flag, enabled=True).raise_for_status()

        return party.read(both.flag).raise_for_status().json()

    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(switched_and_read)) \
        .then(_it_says_everything_the_double_does())


@pytest.mark.contract
@pytest.mark.parametrize("enabled", [True, False], ids=["on", "off"])
def test_a_switch_is_recorded_at_the_double_as_at_unleash(both: _Both, *, enabled: bool) -> None:
    def switched_and_searched(party: _Party) -> Any:
        party.switch(both.flag, enabled=enabled).raise_for_status()

        return [_with_what_is_its_own_as_a_shape(row)
                for row in party.search(**THE_ADAPTER_S_SEARCH, limit="1")["events"]]

    Scenario() \
        .given(calling(lambda: both.staged(enabled=not enabled))) \
        .when(lambda: both.each(switched_and_searched)) \
        .then(_it_says_everything_the_double_does())


@pytest.mark.contract
def test_a_switch_that_moves_nothing_records_nothing_at_either(both: _Both) -> None:
    def switched_again(party: _Party) -> int:
        before = party.search(**THE_ADAPTER_S_SEARCH)["total"]
        party.switch(both.flag, enabled=True).raise_for_status()

        return int(party.search(**THE_ADAPTER_S_SEARCH)["total"]) - int(before)

    Scenario() \
        .given(calling(lambda: both.staged(enabled=True))) \
        .when(lambda: both.each(switched_again)) \
        .then(_it_was_at_both((0, 0), "events recorded by a switch to the state the flag was in"))


@pytest.mark.contract
def test_switches_are_answered_newest_first_by_the_double_as_by_unleash(both: _Both) -> None:
    switches = ((True, THE_ENVIRONMENT), (False, THE_ENVIRONMENT),
                (False, ANOTHER_ENVIRONMENT), (True, THE_ENVIRONMENT))
    # The adapter's search asked for as many as were made in its environment:
    # the real one holds older rows there, so one more would reach past them.
    in_this_environment = sum(environment == THE_ENVIRONMENT for _, environment in switches)

    def switched_and_searched(party: _Party) -> Any:
        for enabled, environment in switches:
            party.switch(both.flag, enabled=enabled, environment=environment).raise_for_status()

        return {
            asked: [_with_what_is_its_own_as_a_shape(row)
                    for row in party.search(**query, limit=str(limit))["events"]]
            for asked, query, limit in (
                ("every switch", EVERY_SWITCH, len(switches)),
                ("the adapter's search", THE_ADAPTER_S_SEARCH, in_this_environment)
            )
        }

    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(switched_and_searched)) \
        .then(_it_says_everything_the_double_does())


@pytest.mark.contract
def test_a_flag_switched_on_evaluates_at_the_double_as_at_unleash(both: _Both) -> None:
    def switched_and_evaluated(party: _Party) -> Any:
        party.switch(both.flag, enabled=True).raise_for_status()

        return _its_entry_once_evaluated(party, both.flag, enabled=True)

    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(switched_and_evaluated)) \
        .then(_it_says_everything_the_double_does())


@pytest.mark.contract
def test_a_flag_switched_off_is_absent_from_evaluation_at_both(both: _Both) -> None:
    def switched_and_evaluated(party: _Party) -> Any:
        party.switch(both.flag, enabled=False).raise_for_status()

        return _its_entry_once_evaluated(party, both.flag, enabled=False)

    Scenario() \
        .given(calling(lambda: both.staged(enabled=True))) \
        .when(lambda: both.each(switched_and_evaluated)) \
        .then(_it_was_at_both((None, None), "the switched-off flag's entry in evaluation"))


@pytest.mark.contract
def test_evaluation_names_no_flag_that_is_not_on_at_either(both: _Both) -> None:
    def switched_and_checked(party: _Party) -> list[str]:
        party.switch(both.flag, enabled=True).raise_for_status()
        _its_entry_once_evaluated(party, both.flag, enabled=True)

        return [
            toggle["name"] for toggle in party.evaluating()
            if not _it_is_on_here(party.read(toggle["name"]))
        ]

    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(switched_and_checked)) \
        .then(_it_was_at_both(([], []), "the flags evaluated that are not on"))


@pytest.mark.contract
def test_a_token_evaluates_its_own_project_alone_at_both(
    both: _Both, in_another_project: _InAnotherProject
) -> None:
    def switched_and_evaluated(party: _Party) -> dict[str, list[str]]:
        party.switch_on_in(THE_PROJECT, both.flag)
        party.switch_on_in(ANOTHER_PROJECT, in_another_project.flag)
        everything = in_another_project.tokens[EVERY_PROJECT]

        for flag in (both.flag, in_another_project.flag):
            _its_entry_once_evaluated(party, flag, enabled=True, token=everything)

        return {
            project: [flag for flag in (both.flag, in_another_project.flag)
                      if flag in {toggle["name"] for toggle in party.evaluating(token)}]
            for project, token in in_another_project.tokens.items()
        }

    evaluated = {
        THE_PROJECT: [both.flag],
        ANOTHER_PROJECT: [in_another_project.flag],
        EVERY_PROJECT: [both.flag, in_another_project.flag]
    }

    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(switched_and_evaluated)) \
        .then(_it_was_at_both((evaluated, evaluated), "what each project's token evaluates"))


@pytest.mark.contract
def test_the_history_of_one_project_is_searched_for_at_the_double_as_at_unleash(
    both: _Both, in_another_project: _InAnotherProject
) -> None:
    def switched_and_searched(party: _Party) -> dict[str, Any]:
        party.switch_on_in(THE_PROJECT, both.flag)
        party.switch_on_in(ANOTHER_PROJECT, in_another_project.flag)

        return {
            project: [
                _with_what_is_its_own_as_a_shape(row)
                for row in party.search(**THE_ADAPTER_S_SEARCH, project=f"IS:{project}",
                                        limit="1")["events"]
            ]
            for project in (THE_PROJECT, ANOTHER_PROJECT, NO_SUCH_PROJECT)
        }

    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(switched_and_searched)) \
        .then(all_of(
            _it_says_everything_the_double_does(),
            _each_said(
                lambda answer: {project: [row["featureName"] for row in rows]
                                for project, rows in answer.items()},
                {THE_PROJECT: [both.flag], ANOTHER_PROJECT: [in_another_project.flag],
                 NO_SUCH_PROJECT: []},
                "the flag last switched in each project"
            )
        ))


@pytest.mark.contract
def test_a_page_of_events_is_cut_by_the_double_as_by_unleash(both: _Both) -> None:
    # Each answer as the count of its rows and the newest of them: how far a
    # page reaches, and where it starts. And how many switches were recorded,
    # so a page cut short is not a log that recorded fewer. Switches, not every
    # event: the first switch on has Unleash add a strategy and record that too,
    # which the double leaves out on purpose.
    def switched_and_paged(party: _Party) -> Any:
        before = int(party.search(**EVERY_SWITCH, limit="1")["total"])

        for switch in range(MORE_THAN_EVERY_PAGE):
            party.switch(both.flag, enabled=switch % 2 == 0).raise_for_status()

        return {
            "recorded": int(party.search(**EVERY_SWITCH, limit="1")["total"]) - before,
            **{
                asked: _its_reach(party.admin.get(route, params=query).raise_for_status().json())
                for asked, route, query in (
                    ("no limit", EVENT_SEARCH, {}),
                    ("a limit of none", EVENT_SEARCH, {"limit": "0"}),
                    ("a limit past the most", EVENT_SEARCH, {"limit": "1001"}),
                    ("a limit that is no number", EVENT_SEARCH, {"limit": "many"}),
                    ("an offset below none", EVENT_SEARCH, {"offset": "-1", "limit": "1"}),
                    ("an offset past the newest", EVENT_SEARCH, {"offset": "1", "limit": "1"}),
                    ("an offset that is no number", EVENT_SEARCH,
                     {"offset": "first", "limit": "1"}),
                    ("the older log", EVENT_LOG, {})
                )
            }
        }

    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(switched_and_paged)) \
        .then(all_of(
            _it_says_everything_the_double_does(),
            _each_said(lambda answer: answer["recorded"], MORE_THAN_EVERY_PAGE,
                       "the switches recorded")
        ))


@pytest.mark.contract
def test_a_filter_naming_no_value_filters_nothing_at_either(both: _Both) -> None:
    def matched(party: _Party) -> bool:
        party.switch(both.flag, enabled=True).raise_for_status()

        return bool(party.search(type="IS:")["total"] == party.search()["total"])

    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(matched)) \
        .then(_it_was_at_both((True, True), "whether a filter naming no value matched everything"))


@pytest.mark.contract
@pytest.mark.parametrize(("method", "route", "query"), [
    pytest.param("GET", f"{FEATURES}/{NO_SUCH_FLAG}", {}, id="a read of no flag"),
    pytest.param("GET", f"/api/admin/projects/{NO_SUCH_PROJECT}/features/{{flag}}", {},
                 id="a read in no project"),
    pytest.param("POST", f"{FEATURES}/{NO_SUCH_FLAG}/environments/{THE_ENVIRONMENT}/on", {},
                 id="a switch of no flag"),
    pytest.param("POST",
                 f"/api/admin/projects/{NO_SUCH_PROJECT}/features/{{flag}}/environments/"
                 f"{THE_ENVIRONMENT}/on", {},
                 id="a switch in no project"),
    pytest.param("POST", f"{FEATURES}/{{flag}}/environments/{NO_SUCH_ENVIRONMENT}/on", {},
                 id="a switch in no environment"),
    pytest.param("POST", f"{FEATURES}/{{flag}}/environments/{THE_ENVIRONMENT}/{NO_SUCH_STATE}", {},
                 id="a switch to no state"),
    pytest.param("GET", EVENT_SEARCH, {"type": ENABLED_EVENT}, id="a filter with no operator")
])
def test_what_cannot_be_answered_is_refused_by_the_double_as_by_unleash(
    both: _Both, method: str, route: str, query: dict[str, str]
) -> None:
    Scenario() \
        .given(calling(lambda: both.staged(enabled=False))) \
        .when(lambda: both.each(lambda party: party.admin.request(
            method, route.format(flag=both.flag), params=query
        ).status_code)) \
        .then(_it_says_everything_the_double_does())


def _the_features_of(project: str) -> str:
    return f"/api/admin/projects/{project}/features"


def _a_token_of(admin: httpx2.Client, project: str) -> str:
    """A new evaluation token of `project` in this environment, as Unleash words it."""
    token: str = admin.post(API_TOKENS, json={
        "type": "frontend",
        "environment": THE_ENVIRONMENT,
        "projects": [project],
        "tokenName": f"contract-{uuid4().hex[:12]}"
    }).raise_for_status().json()["secret"]

    return token


def _the_name_of(admin: httpx2.Client, token: str) -> str:
    """The name Unleash gave `token`: what it records a write made with it under."""
    for listed in admin.get(API_TOKENS).raise_for_status().json()["tokens"]:
        if listed["secret"] == token:
            name: str = listed["tokenName"]

            return name

    raise AssertionError("Expected Unleash to list the token the case writes with, it does not.")


def _answered_by(held: HeldByUnleash) -> httpx2.MockTransport:
    """The transport to the double serving `held`, asked in-process."""
    app = TestClient(serving(held), base_url=THE_DOUBLE_S_ADDRESS)

    def answered(request: httpx2.Request) -> httpx2.Response:
        answer = app.request(request.method, str(request.url), headers=dict(request.headers),
                             content=request.content)

        return httpx2.Response(answer.status_code, content=answer.content,
                               headers=dict(answer.headers), request=request)

    return httpx2.MockTransport(answered)


def _as_read(response: httpx2.Response) -> dict[str, Any]:
    """A read's answer as its caller can read it: what it says, and whether it
    is dated."""
    return {
        "body": response.raise_for_status().json(),
        "dated": "date" in response.headers
    }


def _as_answered(response: httpx2.Response) -> dict[str, Any]:
    """A write's answer as its caller can read it: its status, what it says,
    and whether it is dated."""
    return {
        "status": response.status_code,
        "body": response.text,
        "dated": "date" in response.headers
    }


def _its_entry_once_evaluated(party: _Party,
                              flag: str,
                              *,
                              enabled: bool,
                              token: str = THE_FRONTEND_TOKEN) -> Any:
    """The flag's entry in evaluation, once evaluation has followed the switch -
    `None` where it lists none - or what it last said, where it never did."""
    entry = None

    for _ in range(EVALUATION_LOOKS):
        entry = next((toggle for toggle in party.evaluating(token) if toggle["name"] == flag),
                     None)

        if (entry is not None and entry.get("enabled", True)) == enabled:
            break

        time.sleep(SECONDS_BETWEEN_LOOKS)

    return entry


def _it_is_on_here(read: httpx2.Response) -> bool:
    """Whether the admin read of a flag says it is on in this environment."""
    if read.status_code != httpx2.codes.OK:
        return False

    return any(environment["name"] == THE_ENVIRONMENT and environment["enabled"]
               for environment in read.json()["environments"])


def _its_reach(answer: dict[str, Any]) -> dict[str, Any]:
    events = answer["events"]

    return {
        "rows": len(events),
        "newest": _with_what_is_its_own_as_a_shape(events[0]) if events else None
    }


def _with_what_is_its_own_as_a_shape(row: dict[str, Any]) -> dict[str, Any]:
    """An event with what only the party that recorded it can say - its id and
    its moment - as the shape each has."""
    moment = row.get("createdAt")

    return {
        **row,
        "id": type(row.get("id")).__name__,
        "createdAt": "a moment to the millisecond" if isinstance(moment, str)
        and AN_EVENT_S_MOMENT.match(moment) else moment
    }


def _it_says_everything_the_double_does() -> Assertion[tuple[Any, Any]]:
    def assertion(answers: tuple[Any, Any]) -> bool:
        unleash, double = answers
        apart = _where_they_part(unleash, double, at="the answer")

        if apart:
            raise AssertionError(
                f"Expected everything the double says to be what Unleash says, and "
                f"{'; '.join(apart[:5])} ({len(apart)} in all)."
            )

        return True

    return assertion


def _it_was_at_both(expected: tuple[Any, Any], what: str) -> Assertion[tuple[Any, Any]]:
    def assertion(answers: tuple[Any, Any]) -> bool:
        if answers != expected:
            raise AssertionError(
                f"Expected {what} to be {expected[0]!r} at Unleash and {expected[1]!r} at the "
                f"double, it is {answers[0]!r} and {answers[1]!r}."
            )

        return True

    return assertion


def _each_said(read: Callable[[Any], Any], expected: Any, what: str) -> Assertion[tuple[Any, Any]]:
    """That `read` finds `expected` in each answer: where agreeing with Unleash
    is not enough, because both could be wrong the same way."""
    def assertion(answers: tuple[Any, Any]) -> bool:
        return _it_was_at_both((expected, expected), what)((read(answers[0]), read(answers[1])))

    return assertion


def _where_they_part(unleash: Any, double: Any, at: str) -> list[str]:
    """Every place the double says something Unleash does not, a field or an
    entry at a time, down to the values."""
    if isinstance(unleash, dict) and isinstance(double, dict):
        return [
            apart
            for name, said in double.items()
            for apart in (
                _where_they_part(unleash[name], said, f"{at}.{name}") if name in unleash
                else [f"{at}.{name} is no field of Unleash's"]
            )
        ]

    if isinstance(unleash, list) and isinstance(double, list):
        if len(unleash) != len(double):
            return [f"{at} holds [{len(unleash)}] entries at Unleash and [{len(double)}] at the "
                    f"double"]

        return [
            apart
            for index, (real, stood_in) in enumerate(zip(unleash, double, strict=True))
            for apart in _where_they_part(real, stood_in, f"{at}[{index}]")
        ]

    if unleash == double:
        return []

    return [f"{at} is [{unleash!r}] at Unleash and [{double!r}] at the double"]
