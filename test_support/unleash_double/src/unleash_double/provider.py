"""What one Unleash server holds, and what Unleash does to it.

Two kinds of method. `toggle`, `evaluating`, `strategies_of`, `used_by` and `search`
are what Unleash does when it is asked over its API. `hold`, `record`,
`somebody_switched`, `somebody_changed_a_strategy`, `somebody_changed_a_segment` and
`set_the_clock` are what a case stages: the flags there are and whom each is given to,
what happened to them before or beside Argus, and what time the server has.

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
- A flag switched on where it has no strategy is given one first, that serves everybody
  (`unprotectedUpdateEnabled` again), and the log holds a row of that before the
  switch's own.
- A strategy added, updated or removed is a row of the flag's with the strategy as it was
  (`preData`) and as it is (`data`), one of them null for one added or removed. A segment
  updated is a row that names no flag, no project and no environment.
- What one request did to a flag is recorded under one `groupId`, and nothing else is. A
  segment's row has none.

Evaluation lags a write, as Unleash's does: the frontend API answers from a
cache (src/lib/features/frontend-api/global-frontend-api-cache.ts) refreshed on
a new revision, which is looked for once a second
(src/lib/features/scheduler/schedule-services.ts). Held here as the first look after a write still
seeing the old state and the second seeing the new, so that a caller's wait is
exercised. `evaluation_lags=False` is for a caller whose wait is real time no
test may spend, and `evaluation_follows=False` for a write never evaluated.

Left out on purpose: who a strategy lets through. A flag that is on evaluates so whatever
its strategies say, as it does for a caller all of them let through. And a strategy whose
change switches its flag off - the last one removed, or disabled - which a case may not
stage: Unleash records the switch in the same act.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

# The names Unleash's log records a flag switched on or off under.
ENABLED_EVENT: Final = "feature-environment-enabled"
DISABLED_EVENT: Final = "feature-environment-disabled"

# The names it records a change of who gets a flag under.
STRATEGY_ADDED_EVENT: Final = "feature-strategy-add"
STRATEGY_UPDATED_EVENT: Final = "feature-strategy-update"
STRATEGY_REMOVED_EVENT: Final = "feature-strategy-remove"
SEGMENT_UPDATED_EVENT: Final = "segment-updated"

# A strategy, or a segment, as Unleash's API and its log spell one.
type AsUnleashSaysIt = Mapping[str, Any]

# The project every Unleash starts with.
DEFAULT_PROJECT: Final = "default"

# An environment every flag is in beside the one held, staged in the opposite
# state - so a caller reading or switching the wrong one shows.
ANOTHER_ENVIRONMENT: Final = "development"

_MICROSECONDS_IN_A_MILLISECOND: Final = 1000


@dataclass(frozen=True)
class RecordedEvent:
    """One row of the event log, `created_at` to the millisecond it is kept to. A segment's
    names no flag, project or environment, and a switch's says nothing before or after."""

    id: int
    type: str
    flag: str | None
    project: str | None
    environment: str | None
    created_at: datetime
    created_by: str
    group: str | None
    before: AsUnleashSaysIt | None = None
    after: AsUnleashSaysIt | None = None


@dataclass(frozen=True)
class UsingASegment:
    """One strategy held to a segment, with where the flag it is of is."""

    flag: str
    project: str
    environment: str
    strategy: AsUnleashSaysIt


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
        self._strategies: dict[tuple[str, str], list[AsUnleashSaysIt]] = {}
        self._segments: set[int] = set()
        self._acts = 0
        self._stale_looks = 0
        self._events: list[RecordedEvent] = []

    @property
    def now(self) -> datetime:
        return self._now

    def set_the_clock(self, now: datetime) -> None:
        """The server's time from here on: what its answers are dated by, and
        what a write is recorded at."""
        self._now = now

    def hold(self,
             flag: str,
             *,
             enabled: bool,
             project: str | None = None,
             strategies: Sequence[AsUnleashSaysIt] = (),
             strategies_elsewhere: Sequence[AsUnleashSaysIt] = ()) -> None:
        """`flag` in the state given, and evaluating so, with nothing in the log
        to say how it came to be. In `project`, or the server's own where none is
        named. Given to whoever `strategies` let through - to everybody, where it is on
        and has none, as one written on into Unleash's database is."""
        self._projects[flag] = project or self.project
        self._flags[flag] = enabled
        self._flags_elsewhere[flag] = not enabled
        self._evaluated[flag] = enabled
        self._strategies[self.environment, flag] = list(strategies)
        self._strategies[ANOTHER_ENVIRONMENT, flag] = list(strategies_elsewhere)
        self._segments.update(segment for strategy in (*strategies, *strategies_elsewhere)
                              for segment in _the_segments_of(strategy))

    def record(self, flag: str, *, enabled: bool, at: datetime, by: str) -> None:
        """A row of the log alone, leaving the flag as it is: for a history
        whose flags are staged apart from it. Under the project the flag is held
        in, or the server's own for a flag it does not hold."""
        self._log(ENABLED_EVENT if enabled else DISABLED_EVENT, flag,
                  environment=self.environment, at=at, by=by, group=self._an_act())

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

    def somebody_changed_a_strategy(self,
                                    flag: str,
                                    *,
                                    was: AsUnleashSaysIt | None,
                                    now: AsUnleashSaysIt | None,
                                    at: datetime,
                                    by: str) -> None:
        """One of `flag`'s strategies changed by somebody at `at`, in an act of its own: its
        state and the log agreeing. Added where it `was` nothing, and removed where it is
        nothing `now`.

        Refused where the server could not have recorded it so: a flag it does not hold, a
        strategy the flag does not have, or one whose going would leave a flag that is on
        with none, which Unleash switches off in the same act.
        """
        held = self._strategies.get((self.environment, flag))

        if held is None or (was is None and now is None) or (was is not None and was not in held):
            raise AssertionError(
                f"Expected [{flag}] held with [{was}] among its strategies for somebody to "
                f"change that to [{now}], got [{held}]."
            )

        left = [each for each in held if each != was] + ([now] if now is not None else [])

        if self._flags[flag] and all(each.get("disabled") for each in left):
            raise AssertionError(
                f"Expected [{flag}], which is on, left with a strategy: Unleash switches it off "
                f"with its last, which is not staged here."
            )

        self._strategies[self.environment, flag] = left
        self._segments.update(_the_segments_of(now) if now is not None else ())
        self._log(STRATEGY_ADDED_EVENT if was is None
                  else STRATEGY_REMOVED_EVENT if now is None else STRATEGY_UPDATED_EVENT,
                  flag, environment=self.environment, at=at, by=by, group=self._an_act(),
                  before=was, after=now)

    def somebody_changed_a_segment(self,
                                   *,
                                   was: AsUnleashSaysIt,
                                   now: AsUnleashSaysIt,
                                   at: datetime,
                                   by: str) -> None:
        """The users in a segment changed by somebody at `at`: a row of the log, of no
        flag's. Which flags it is of is what their strategies say."""
        self._segments.add(now["id"])
        self._log(SEGMENT_UPDATED_EVENT, None, environment=None, at=at, by=by,
                  group=None, before=was, after=now)

    def state_of(self, flag: str, *, environment: str | None = None) -> bool | None:
        """Whether `flag` is on in `environment`, the one held where none is
        named, or `None` where the server has no such flag there."""
        return self._flags_in(environment or self.environment).get(flag)

    def strategies_of(self, flag: str, *, environment: str) -> list[AsUnleashSaysIt]:
        """The strategies `flag` has in `environment`."""
        return list(self._strategies.get((environment, flag), ()))

    def used_by(self, segment: int) -> list[UsingASegment] | None:
        """Every strategy held to `segment`, in either environment, or `None` where the
        server has no such segment: one no strategy and no change here has named."""
        if segment not in self._segments:
            return None

        return [UsingASegment(flag=flag, project=self._projects[flag], environment=environment,
                              strategy=strategy)
                for (environment, flag), strategies in self._strategies.items()
                for strategy in strategies if segment in _the_segments_of(strategy)]

    def project_of(self, flag: str) -> str | None:
        """The project `flag` is in, or `None` where the server has no such flag."""
        return self._projects.get(flag)

    def switched_on(self) -> list[str]:
        """The flags the server holds as on, in the order it lists them -
        whether or not evaluation has followed."""
        return [flag for flag, on in self._flags.items() if on]

    def toggle(self, flag: str, *, environment: str, enabled: bool) -> None:
        """A flag the server holds in `environment`, switched there through its
        API at its own time - and given a strategy that serves everybody, where it is
        switched on with none."""
        flags = self._flags_in(environment)

        if flags[flag] == enabled:
            return

        flags[flag] = enabled
        act = self._an_act()

        if enabled and not self._strategies[environment, flag]:
            given = _a_strategy_for_everybody(flag, act)
            self._strategies[environment, flag] = [given]
            self._log(STRATEGY_ADDED_EVENT, flag, environment=environment, at=self._now,
                      by=self._signed_in_as, group=act, after=given)

        self._log(ENABLED_EVENT if enabled else DISABLED_EVENT, flag, environment=environment,
                  at=self._now, by=self._signed_in_as, group=act)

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

    def _an_act(self) -> str:
        """The group of what one request does."""
        self._acts += 1

        return f"act-{self._acts}"

    def _log(self,
             kind: str,
             flag: str | None,
             *,
             environment: str | None,
             at: datetime,
             by: str,
             group: str | None,
             before: AsUnleashSaysIt | None = None,
             after: AsUnleashSaysIt | None = None) -> None:
        self._events.append(RecordedEvent(
            id=len(self._events) + 1,
            type=kind,
            flag=flag,
            project=self._projects.get(flag, self.project) if flag is not None else None,
            environment=environment,
            created_at=_to_the_millisecond(at),
            created_by=by,
            group=group,
            before=before,
            after=after
        ))


def _the_segments_of(strategy: AsUnleashSaysIt) -> list[int]:
    return list(strategy.get("segments", ()))


def _a_strategy_for_everybody(flag: str, act: str) -> AsUnleashSaysIt:
    """The strategy Unleash gives a flag switched on with none (`getDefaultStrategy`,
    src/lib/features/playground/feature-evaluator/helpers.ts)."""
    return {
        "id": f"strategy-of-{act}",
        "name": "flexibleRollout",
        "constraints": [],
        "parameters": {"rollout": "100", "stickiness": "default", "groupId": flag},
        "segments": [],
        "disabled": False
    }


def _to_the_millisecond(moment: datetime) -> datetime:
    return moment.replace(
        microsecond=moment.microsecond - moment.microsecond % _MICROSECONDS_IN_A_MILLISECOND
    )
