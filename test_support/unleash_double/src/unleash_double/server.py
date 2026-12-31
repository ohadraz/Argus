"""The app that answers for one `HeldByUnleash`, in Unleash's own routes and shapes.

How its answers are shaped, where Unleash's source says so, read at 8.1.0, the
version the Target Service runs:
- A flag the server does not hold is refused, read or toggled, with a 404; so is
  a project or an environment the flag is not in, and what uses a segment there is
  not. A toggle that is taken is answered 200 with no body
  (`toggleFeatureEnvironmentOn`,
  src/lib/features/feature-toggle/feature-toggle-controller.ts).
- An event search's filter is an operator and its values, `IS:<value>` or
  `IS_ANY_OF:<value>,<value>`. One written any other way is a 400, from the
  pattern the route declares (src/lib/openapi/spec/event-search-query-parameters.ts),
  and one naming no value filters nothing (`parseSearchOperatorValue`,
  src/lib/features/feature-search/search-utils.ts). An `offset`
  that is not above 0 is 0, and a `limit` outside 1 to 1000 is 50
  (`normalizeQueryParams`, src/lib/features/feature-search/search-utils.ts).
- The older event route answers the 100 newest events and no more (`getEvents`,
  src/lib/features/events/event-store.ts, `.limit(100)`), so a caller that fell
  back to it would lose a change behind 100 newer ones.

Evaluation answers for the projects of the token it is asked under, and says
nothing of a flag in any other. A token is `<project>:<environment>.<secret>`, and
one whose project is `*` is of every project. A token written any other way is a
401 there - one whose project is `[]` among them, being of a list of projects the
server keeps, which nothing here stages.

Left out on purpose: the rest of a credential. Neither a token's environment nor its
secret is looked at, and no token at all on an admin route, where Unleash
answers a 401 to none or an unknown one and a 403 to the evaluation token.
Which token goes where is `flag_provider_test/test_unleash.py`'s.

Left out on purpose too: an error's body, which is `{}` here where Unleash's says what
was wrong. Nothing of Argus's reads one.

Every answer its routes give is dated by the server's own clock. Served through uvicorn, the app
needs `date_header=False`, or uvicorn adds a second `Date` read off the wall.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from unleash_double.provider import ANOTHER_ENVIRONMENT, HeldByUnleash, RecordedEvent

# The routes, as Unleash spells them.
_EVALUATION: Final = "/api/frontend"
_EVENT_LOG: Final = "/api/admin/events"
_EVENT_SEARCH: Final = "/api/admin/search/events"
_FEATURE: Final = "/api/admin/projects/{project}/features/{flag}"
_TOGGLE: Final = _FEATURE + "/environments/{environment}/{state}"
_USED_BY: Final = "/api/admin/segments/{segment}/strategies"

# The states a toggle's path ends in, and what each sets.
_STATES: Final = {"on": True, "off": False}

# The event search's query.
_TYPE: Final = "type"
_PROJECT: Final = "project"
_ENVIRONMENT: Final = "environment"
_OFFSET: Final = "offset"
_LIMIT: Final = "limit"
_FILTER: Final = re.compile(r"^(?:IS|IS_ANY_OF):(?P<values>.*)$")
_LIMIT_DEFAULT: Final = 50
_LIMIT_MOST: Final = 1000

# How a token is written, as far as it is read here, and the project of one that is
# of every project.
_TOKEN: Final = re.compile(r"^(?P<project>\*|[^:.\[\]]+):[^:.]+\..+$")
_EVERY_PROJECT: Final = "*"

# How many of the newest events the older event route answers with.
_THE_NEWEST_THE_LOG_ANSWERS: Final = 100

_OK: Final = 200
_BAD_REQUEST: Final = 400
_UNAUTHORIZED: Final = 401
_NOT_FOUND: Final = 404


class _UnreadableFilter(Exception):
    """A filter not written as the route declares one."""


def serving(held: HeldByUnleash) -> FastAPI:
    """The app answering for `held`, and for nothing else: no state of its own,
    so two apps share only what they are both handed."""
    app = FastAPI()

    def dated() -> dict[str, str]:
        now = held.now.astimezone(UTC).replace(microsecond=0)

        return {"Date": format_datetime(now, usegmt=True)}

    def answer(body: Any, status: int = _OK) -> JSONResponse:
        return JSONResponse(body, status_code=status, headers=dated())

    @app.get(_EVALUATION)
    async def evaluate(request: Request) -> JSONResponse:
        token = _TOKEN.match(request.headers.get("Authorization", ""))

        if token is None:
            return answer({}, _UNAUTHORIZED)

        project = None if token["project"] == _EVERY_PROJECT else token["project"]

        return answer({"toggles": [
            {"name": flag, "enabled": True, "variant": {"name": "disabled", "enabled": False}}
            for flag in held.evaluating(project)
        ]})

    @app.get(_EVENT_LOG)
    async def the_event_log() -> JSONResponse:
        events = held.search()

        return answer({
            "version": 1,
            "events": [_as_a_row(event) for event in events[:_THE_NEWEST_THE_LOG_ANSWERS]],
            "totalEvents": len(events)
        })

    @app.get(_EVENT_SEARCH)
    async def search_the_events(request: Request) -> JSONResponse:
        query = request.query_params

        try:
            matched = held.search(types=_the_values_asked(query.get(_TYPE)),
                                  projects=_the_values_asked(query.get(_PROJECT)),
                                  environments=_the_values_asked(query.get(_ENVIRONMENT)))
        except _UnreadableFilter:
            return answer({}, _BAD_REQUEST)

        offset = _a_number(query.get(_OFFSET))
        limit = _a_number(query.get(_LIMIT))
        first = int(offset) if offset is not None and offset > 0 else 0
        most = int(limit) if limit is not None and 0 < limit <= _LIMIT_MOST else _LIMIT_DEFAULT

        return answer({
            "events": [_as_a_row(event) for event in matched[first:first + most]],
            "total": len(matched)
        })

    @app.get(_FEATURE)
    async def read_a_flag(project: str, flag: str) -> JSONResponse:
        enabled = held.state_of(flag)

        if project != held.project_of(flag) or enabled is None:
            return answer({}, _NOT_FOUND)

        return answer({
            "name": flag,
            "project": project,
            "type": "release",
            "stale": False,
            "environments": [
                # Listed first, so a caller taking the first one reads the wrong one.
                {"name": ANOTHER_ENVIRONMENT,
                 "enabled": held.state_of(flag, environment=ANOTHER_ENVIRONMENT),
                 "strategies": held.strategies_of(flag, environment=ANOTHER_ENVIRONMENT)},
                {"name": held.environment, "enabled": enabled,
                 "strategies": held.strategies_of(flag, environment=held.environment)}
            ]
        })

    @app.get(_USED_BY)
    async def what_uses_a_segment(segment: int) -> JSONResponse:
        used_by = held.used_by(segment)

        if used_by is None:
            return answer({}, _NOT_FOUND)

        return answer({"strategies": [
            {"id": using.strategy["id"], "featureName": using.flag, "projectId": using.project,
             "environment": using.environment, "strategyName": using.strategy["name"]}
            for using in used_by
        ]})

    @app.post(_TOGGLE)
    async def toggle_a_flag(project: str,
                            flag: str,
                            environment: str,
                            state: str) -> Response:
        if (project != held.project_of(flag) or state not in _STATES
                or held.state_of(flag, environment=environment) is None):
            return answer({}, _NOT_FOUND)

        held.toggle(flag, environment=environment, enabled=_STATES[state])

        return Response(status_code=_OK, headers=dated())

    return app


def _the_values_asked(asked: str | None) -> Collection[str] | None:
    """The values a search's filter lets through, or `None` where it names none."""
    if asked is None:
        return None

    read = _FILTER.match(asked)

    if read is None:
        raise _UnreadableFilter(asked)

    if not read["values"]:
        return None

    return [value.strip() for value in read["values"].split(",")]


def _as_a_row(event: RecordedEvent) -> dict[str, Any]:
    return {
        "id": event.id,
        "type": event.type,
        "createdAt": _as_the_log_dates(event.created_at),
        "createdBy": event.created_by,
        "featureName": event.flag,
        "project": event.project,
        "environment": event.environment,
        "groupId": event.group,
        "preData": event.before,
        "data": event.after
    }


def _a_number(text: str | None) -> float | None:
    """`text` read as JavaScript's `Number` reads a query value, `None` where it
    reads none."""
    if text is None:
        return None

    try:
        return float(text)
    except ValueError:
        return None


def _as_the_log_dates(moment: datetime) -> str:
    """A moment as the event log spells it: milliseconds, and `Z` for UTC."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
