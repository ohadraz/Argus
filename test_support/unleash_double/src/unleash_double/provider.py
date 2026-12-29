"""What one Unleash server holds, and what Unleash does to it.

Two kinds of method. `toggle`, `evaluating` and `search` are what Unleash does
when it is asked over its API. `hold`, `record`, `somebody_switched` and
`set_the_clock` are what a case stages: the flags there are, what happened to
them before or beside Argus, and what time the server has.

Unleash's own behaviours, and where its source says so, read at 8.1.0, the
version the Target Service runs:
- A flag is switched in any environment it is in, and the event recorded under
  that environment (`unprotectedUpdateEnabled`,
  src/lib/features/feature-toggle/feature-toggle-service.ts). The flag's state
  in every other one, and evaluation there, stay as they were.
- A toggle that moves nothing records nothing: the event is stored only
  `if (updatedEnvironmentStatus > 0)` (the same function).
- A toggle is recorded under the name of the token that made it: the event's
  `createdBy` is the audit user's name, which for an admin token is its
  `token_name`.
- Events are answered newest first - `created_at` and then `id`, both
  descending, whatever is asked - with the count of every event the filters
  match beside the page (`searchEvents`, src/lib/features/events/event-store.ts).
- A flag is in one project, and no other project has one of its name: the name is
  the `features` table's primary key.

Evaluation lags a write, as Unleash's does: the frontend API answers from a
cache (src/lib/features/frontend-api/global-frontend-api-cache.ts) refreshed on
a new revision, which is looked for once a second
(src/lib/features/scheduler/schedule-services.ts). Held here as the first look after a write still
seeing the old state and the second seeing the new, so that a caller's wait is
exercised. `evaluation_lags=False` is for a caller whose wait is real time no
test may spend, and `evaluation_follows=False` for a write never evaluated.

Left out on purpose: switching a flag on where it has no strategy in that
environment has Unleash add one first, and record a `feature-strategy-add`
before the toggle's own row. Nothing of Argus's reads it.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Final

# The names Unleash's log records a flag switched on or off under.
ENABLED_EVENT: Final = "feature-environment-enabled"
DISABLED_EVENT: Final = "feature-environment-disabled"

# The project every Unleash starts with.
DEFAULT_PROJECT: Final = "default"

# An environment every flag is in beside the one held, staged in the opposite
# state - so a caller reading or switching the wrong one shows.
ANOTHER_ENVIRONMENT: Final = "development"

_MICROSECONDS_IN_A_MILLISECOND: Final = 1000


@dataclass(frozen=True)
class RecordedEvent:
    """One row of the event log, `created_at` to the millisecond it is kept to."""

    id: int
    type: str
    flag: str
    project: str
    environment: str
    created_at: datetime
    created_by: str


class HeldByUnleash:
    """One server's flags, what evaluates, and its event log.

    Every flag is in two environments: `environment`, which is the one evaluated
    and the one a case stages, and `ANOTHER_ENVIRONMENT`. And in one project:
    `project`, unless the case held it in another.
    `signed_in_as` is the name of the token writes arrive under. `now` is the
    server's clock, which stands still until a case moves it.
    """

    def __init__(self,
                 *,
                 environment: str,
                 signed_in_as: str,
                 now: datetime,
                 project: str = DEFAULT_PROJECT,
                 evaluation_lags: bool = True,
                 evaluation_follows: bool = True) -> None:
        if environment == ANOTHER_ENVIRONMENT:
            raise AssertionError(
                f"Expected an environment other than [{ANOTHER_ENVIRONMENT}], which every "
                f"flag is in beside the one held."
            )

        self.environment: Final = environment
        self.project: Final = project
        self._signed_in_as = signed_in_as
        self._now = now
        self._evaluation_lags = evaluation_lags
        self._evaluation_follows = evaluation_follows
        self._projects: dict[str, str] = {}
        self._flags: dict[str, bool] = {}
        self._flags_elsewhere: dict[str, bool] = {}
        self._evaluated: dict[str, bool] = {}
        self._stale_looks = 0
        self._events: list[RecordedEvent] = []

    @property
    def now(self) -> datetime:
        return self._now

    def set_the_clock(self, now: datetime) -> None:
        """The server's time from here on: what its answers are dated by, and
        what a write is recorded at."""
        self._now = now

    def hold(self, flag: str, *, enabled: bool, project: str | None = None) -> None:
        """`flag` in the state given, and evaluating so, with nothing in the log
        to say how it came to be. In `project`, or the server's own where none is
        named."""
        self._projects[flag] = project or self.project
        self._flags[flag] = enabled
        self._flags_elsewhere[flag] = not enabled
        self._evaluated[flag] = enabled

    def record(self, flag: str, *, enabled: bool, at: datetime, by: str) -> None:
        """A row of the log alone, leaving the flag as it is: for a history
        whose flags are staged apart from it. Under the project the flag is held
        in, or the server's own for a flag it does not hold."""
        self._log(flag, environment=self.environment, enabled=enabled, at=at, by=by)

    def somebody_switched(self, flag: str, *, enabled: bool, at: datetime, by: str) -> None:
        """`flag` switched by somebody at `at`, and evaluating so since: its
        state and the log agreeing, as they do on a server nobody staged.

        Refused where the server could not have recorded it - a flag it does not
        hold, or one already in that state - since the case would then be about
        a server that cannot exist.
        """
        if self.state_of(flag) is not (not enabled):
            raise AssertionError(
                f"Expected [{flag}] held and not yet enabled=[{enabled}] for somebody to "
                f"switch it, got [{self.state_of(flag)}]."
            )

        self._flags[flag] = enabled
        self._evaluated[flag] = enabled
        self.record(flag, enabled=enabled, at=at, by=by)

    def state_of(self, flag: str, *, environment: str | None = None) -> bool | None:
        """Whether `flag` is on in `environment`, the one held where none is
        named, or `None` where the server has no such flag there."""
        return self._flags_in(environment or self.environment).get(flag)

    def project_of(self, flag: str) -> str | None:
        """The project `flag` is in, or `None` where the server has no such flag."""
        return self._projects.get(flag)

    def switched_on(self) -> list[str]:
        """The flags the server holds as on, in the order it lists them -
        whether or not evaluation has followed."""
        return [flag for flag, on in self._flags.items() if on]

    def toggle(self, flag: str, *, environment: str, enabled: bool) -> None:
        """A flag the server holds in `environment`, switched there through its
        API at its own time."""
        flags = self._flags_in(environment)

        if flags[flag] == enabled:
            return

        flags[flag] = enabled
        self._log(flag, environment=environment, enabled=enabled, at=self._now,
                  by=self._signed_in_as)

        if environment == self.environment:
            self._stale_looks = 1 if self._evaluation_lags else 0

    def evaluating(self, project: str | None = None) -> list[str]:
        """One look at evaluation: the flags on, in the order they were held - the
        first look after a write still seeing what was before it. An order
        Unleash may give and no rule of its own: its query asks for none.

        Only `project`'s where one is named, as a token of one project sees it: a
        flag in another is absent, exactly as one that is off is."""
        if self._stale_looks > 0:
            self._stale_looks -= 1
        elif self._evaluation_follows:
            self._evaluated = dict(self._flags)

        return [flag for flag, on in self._evaluated.items()
                if on and project in (None, self._projects[flag])]

    def search(self,
               *,
               types: Collection[str] | None = None,
               projects: Collection[str] | None = None,
               environments: Collection[str] | None = None) -> list[RecordedEvent]:
        """Every event the filters given match, newest first."""
        matched = [
            event for event in self._events
            if (types is None or event.type in types)
            and (projects is None or event.project in projects)
            and (environments is None or event.environment in environments)
        ]

        return sorted(matched, key=lambda event: (event.created_at, event.id), reverse=True)

    def _flags_in(self, environment: str) -> dict[str, bool]:
        if environment == self.environment:
            return self._flags

        return self._flags_elsewhere if environment == ANOTHER_ENVIRONMENT else {}

    def _log(self, flag: str, *, environment: str, enabled: bool, at: datetime, by: str) -> None:
        self._events.append(RecordedEvent(
            id=len(self._events) + 1,
            type=ENABLED_EVENT if enabled else DISABLED_EVENT,
            flag=flag,
            project=self._projects.get(flag, self.project),
            environment=environment,
            created_at=_to_the_millisecond(at),
            created_by=by
        ))


def _to_the_millisecond(moment: datetime) -> datetime:
    return moment.replace(
        microsecond=moment.microsecond - moment.microsecond % _MICROSECONDS_IN_A_MILLISECOND
    )
