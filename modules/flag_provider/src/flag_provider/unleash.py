"""The feature-flag provider, as an Unleash server answers for it.

The only place in Argus that knows Unleash's wire shape: its routes, which of its
two credentials each one is asked under, where in each answer the fact asked about
lives, and the names its event log records a change under - all but what one strategy
says, which is `flag_provider.audience`'s to read. Everything above the port asks for
what it wants and gets Argus's own values back.

Two credentials, and they are not interchangeable. The evaluation (frontend)
token can say which flags are on and cannot change one; the admin token changes a
flag and is the only one the provider serves its event log to. The adapter holds
both and is the write tier's: the first is what a write is confirmed under, as the
service sees it. The read tier is handed neither, since it answers nothing about
flags.

Four surfaces, failing differently. Evaluation says which flags are on now, and
an outage there must never read as the flag being off. The admin read of one flag says
what the provider itself holds for it, dated by the provider's own clock - which
is what a change is planned over, since evaluation is a cache and says nothing of
when. The event log says what changed, in which direction and by whom - which
current state cannot, since a flag switched off into an incident evaluates exactly
like one off for a year. And the admin toggle changes a flag, and is not done
until evaluation agrees: Unleash accepts the write before the change reaches
evaluation, and a caller trusting the write would judge a service nothing had yet
been done to.

A flag that is on is given to whoever its strategies let through, so a strategy changed
is a change of what a service evaluates though no switch moved, and so is a change of
the users in a segment one is held to. The log says each strategy as it was and as it
is, and not whether it moved anybody: that turns on whether the flag was on, and on what
other strategies it had, which are worked out from the rows beside it and one admin read
of the flag.

A flag is addressed by the project it is in, so a service's flags are the flags of
the project declared for it. Where none is declared for any, every service's are in
the one project `UNLEASH_PROJECT` names.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from functools import cached_property, partial
from http import HTTPMethod, HTTPStatus
from itertools import takewhile
from typing import Any, Final, NamedTuple, Self

import httpx2
from core import (
    AUTHORIZATION_HEADER,
    UNREADABLE,
    AdapterSettings,
    PasswordlessAddressStr,
    Sleep,
    WrittenStr,
    parse_iso,
    said_in_its_words,
    said_with_its_type,
    services_left_out,
    text_under,
)
from evidence_contract import (
    AudienceChange,
    FlagChange,
    RecordedFlagChange,
    flag_state_name,
)
from http_applying import (
    DATE_HEADER,
    known_not_applied,
    open_client,
    raise_for_status,
    the_date_on,
    the_status_said,
)
from mitigation_contract import FlagState, FlagUndo
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import SettingsConfigDict

from flag_provider.audience import (
    CONSTRAINTS,
    EVERYBODY,
    NO_SUCH_RULE,
    NOBODY,
    NOT_RECORDED,
    Segment,
    Who,
    in_words,
    is_held_to,
    let_through_by,
    moves_nobody,
)
from flag_provider.failures import FlagProviderUnavailable, FlagWriteFailed

logger = logging.getLogger(__name__)

# The routes, as Unleash spells them. Evaluation is the frontend API, answered to
# the evaluation credential; the event log is searched through the admin API's.
EVALUATION_PATH: Final = "/api/frontend"
EVENTS_PATH: Final = "/api/admin/search/events"
SEGMENTS_PATH: Final = "/api/admin/segments"

# The event search's query: its filters, each an operator and its values, and the
# page asked for.
SEARCH_TYPE: Final = "type"
SEARCH_PROJECT: Final = "project"
SEARCH_ENVIRONMENT: Final = "environment"
SEARCH_OFFSET: Final = "offset"
SEARCH_LIMIT: Final = "limit"
ANY_OF_OPERATOR: Final = "IS_ANY_OF:"
EQUALS_OPERATOR: Final = "IS:"
# The largest page the event search serves. Asked for a larger one, it serves 50
# and says nothing of it - which is why a short page never ends a read.
EVENTS_PAGE_SIZE: Final = 1000

# The admin read of one flag: its `featureSchema`, listing each environment the
# flag can be used in, whether it is on there and the strategies it has there.
FEATURE_ENVIRONMENTS: Final = "environments"
ENVIRONMENT_NAME: Final = "name"
ENVIRONMENT_ENABLED: Final = "enabled"
ENVIRONMENT_STRATEGIES: Final = "strategies"
STRATEGY_ID: Final = "id"

# The strategies held to one segment, each with the flag it is of and where.
USING_IT: Final = "strategies"
USED_BY_FLAG: Final = "featureName"
USED_IN_PROJECT: Final = "projectId"
USED_IN_ENVIRONMENT: Final = "environment"
SEGMENT_ID: Final = "id"

# Evaluation's answer: the toggles that evaluate true, each by name. A flag that
# is off is absent rather than present and false - but `enabled` is honoured
# where it appears.
TOGGLES: Final = "toggles"
TOGGLE_NAME: Final = "name"
TOGGLE_ENABLED: Final = "enabled"

# The event search's answer - a page of rows, and how many rows its filters
# matched in all - and the fields of one of its rows.
EVENTS: Final = "events"
EVENTS_TOTAL: Final = "total"
EVENT_ID: Final = "id"
EVENT_TYPE: Final = "type"
EVENT_FLAG: Final = "featureName"
EVENT_PROJECT: Final = "project"
EVENT_ENVIRONMENT: Final = "environment"
EVENT_CREATED_AT: Final = "createdAt"
EVENT_CREATED_BY: Final = "createdBy"
# What one request did is recorded under one group, however many rows it left.
EVENT_GROUP: Final = "groupId"
# What was changed, as it was before and as it is.
EVENT_BEFORE: Final = "preData"
EVENT_AFTER: Final = "data"

# The provider's own names for the events that change what a service evaluates: a flag
# switched, one of its strategies changed, and a segment changed. Everything else in its
# log - features created, tokens issued - left evaluation where it was.
ENABLED_EVENT: Final = "feature-environment-enabled"
DISABLED_EVENT: Final = "feature-environment-disabled"
STRATEGY_ADDED_EVENT: Final = "feature-strategy-add"
STRATEGY_UPDATED_EVENT: Final = "feature-strategy-update"
STRATEGY_REMOVED_EVENT: Final = "feature-strategy-remove"
SEGMENT_UPDATED_EVENT: Final = "segment-updated"
_THE_SWITCHES: Final = (ENABLED_EVENT, DISABLED_EVENT)
_OF_A_STRATEGY: Final = (STRATEGY_ADDED_EVENT, STRATEGY_UPDATED_EVENT, STRATEGY_REMOVED_EVENT)

_NOT_FOUND: Final = HTTPStatus.NOT_FOUND

# What a token begins with, up to the first of these: the project it is of, or one of
# two that name no single project - every one there is, and a list the server keeps.
TOKEN_PROJECT_END: Final = ":"
EVERY_PROJECT: Final = "*"
SEVERAL_PROJECTS: Final = "[]"

# The method the admin write is made with, as the classification of its
# failure is asked about it.
_THE_WRITE: Final = HTTPMethod.POST

REQUEST_TIMEOUT_SECONDS: Final = 10.0

# How long to keep asking whether a change became visible. Propagation is
# sub-second in practice; this is the bound on "it never did", not the expected
# wait. With `REQUEST_TIMEOUT_SECONDS` spent on every look, it stays well inside the
# time a change may take (`mitigation_contract.A_CHANGE_TAKES_AT_MOST`).
_EVALUATION_ATTEMPTS: Final = 25
_SECONDS_BETWEEN_ATTEMPTS: Final = 0.2


class ServiceProject(BaseModel):
    """The project one service's flags are in.

    No other key is accepted. One misspelled would be ignored, and what it said lost.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # The service, by the name its alerts call it.
    service: WrittenStr
    project: WrittenStr


class UnleashSettings(AdapterSettings):
    """What the write tier is allowed to know, which is both credentials and
    where a change is addressed.

    Read from the variables a deployment sets under the provider's own prefix, on
    the base every vendor's settings share (`.env`, the rest ignored, frozen).

    The admin token changes a flag and reads the event log; the evaluation token
    confirms a change became visible. The provider's address and the evaluation token
    have to be said. The admin token is empty by default, so a
    misconfigured write server fails loudly rather than silently authenticating
    as nobody.

    `project` and `environment` are where the admin API addresses a flag, and
    the environment is also the one whose changes the history reports: one
    Target Service maps to one environment, and a flag toggled in another did
    not cause its incident.

    `projects` is which project each service's flags are in, for a deployment that
    watches several. Empty, `project` is where every flag is. Not empty, `project`
    is only where the flag of a change recorded with no service is, and a service
    left out has no flags Argus can ask for. Refused as it is read: a service
    declared twice, two services in one project, whose flags nothing would tell
    apart, and an evaluation token of one project where another is declared too. A
    flag of that other one is absent from what the token is answered, exactly as one
    that is off is, so setting it on would be reported failed when it was made, and
    setting it off confirmed before anything saw it.

    `actor` is the name the provider attributes Argus's own writes to - the admin
    token's name, which Unleash records as a change's `createdBy`, seeded by the
    Target Environment's compose file. It is what tells a change Argus made from
    one a human made. Empty is the honest setting where Argus and its operators
    share one credential, and then no change is said to be Argus's own or not.
    """

    model_config = SettingsConfigDict(env_prefix="UNLEASH_")

    base_url: PasswordlessAddressStr = Field(default=..., min_length=1)
    # Scoped to one environment by the provider, so the environment is the
    # token's rather than a parameter: evaluation cannot be asked about one it was
    # not given access to.
    frontend_token: str = Field(default=..., min_length=1)
    admin_token: str = Field(default="")
    project: str = Field(default="default")
    projects: tuple[ServiceProject, ...] = ()
    environment: str = Field(default="production")
    actor: str = Field(default="Argus")

    @model_validator(mode="after")
    def _each_service_has_a_project_of_its_own(self) -> Self:
        project_of: dict[str, str] = {}
        whose: dict[str, str] = {}

        for entry in self.projects:
            if entry.service in project_of:
                raise ValueError(f"[{entry.service}] is declared twice, and a service's flags "
                                 f"are in one project")

            if entry.project in whose:
                raise ValueError(f"[{entry.project}] is the project of [{whose[entry.project]}] "
                                 f"and [{entry.service}], and nothing would say whose a flag "
                                 f"in it is")

            project_of[entry.service] = entry.project
            whose[entry.project] = entry.service

        return self

    @model_validator(mode="after")
    def _the_evaluation_token_is_of_every_project_declared(self) -> Self:
        # A token written any other way names no project, and is not read back here.
        of, names_one, _ = self.frontend_token.partition(TOKEN_PROJECT_END)
        out_of_reach = [entry.project for entry in self.projects if entry.project != of]

        if names_one and of not in (EVERY_PROJECT, SEVERAL_PROJECTS) and out_of_reach:
            raise ValueError(
                f"UNLEASH_FRONTEND_TOKEN is of project [{of}] alone, and UNLEASH_PROJECTS "
                f"declares [{', '.join(out_of_reach)}] too, where it would see no flag "
                "switched"
            )

        return self

    def why_it_tells_no_services_apart(self, services: Sequence[str]) -> str | None:
        """Why this source takes several of `services` for one, as whoever is refused
        a start by it is told, or `None` where each has a project of its own. A
        change is reported with its flag and its project, and never with a
        service."""
        if not self.projects:
            return "the flags in UNLEASH_PROJECT are not said to be any one service's"

        return self.why_it_leaves_a_service_out(services)

    def why_it_leaves_a_service_out(self, services: Sequence[str]) -> str | None:
        """Which of `services` have no flags Argus can ask for, as whoever is refused
        a start by it is told: the ones left out of a list that names others. `None`
        where none is, and where there is no list."""
        left_out = services_left_out(services, [entry.service for entry in self.projects])

        return f"UNLEASH_PROJECTS declares no project for {left_out}" if left_out else None


class _LookFailed(Exception):
    """Whether a flag is as it was set could not be read, by one look."""


class _Held(NamedTuple):
    """One flag in the configured environment, as the admin API holds it now."""

    enabled: bool
    strategies: Sequence[dict[str, Any]]

    @property
    def is_given_to_everybody(self) -> bool:
        """Whether nobody is left out of it: by a strategy that leaves nobody out, or by
        having none."""
        return not self.strategies or any(let_through_by(strategy) == EVERYBODY
                                          for strategy in self.strategies)


class _FlagsRows:
    """What the log holds of one flag over the stretch read, and what it says of any moment
    in it: whether the flag was on, and which strategies it had.

    The flag as it is now is read at most once, and only where the rows leave something
    open.
    """

    def __init__(self,
                 flag: str,
                 rows: Sequence[dict[str, Any]],
                 read: Callable[[], _Held | None]) -> None:
        self.flag = flag
        self._read = read
        self._switches = [row for row in rows if row[EVENT_TYPE] in _THE_SWITCHES]
        self._of_strategies = [row for row in rows if row[EVENT_TYPE] in _OF_A_STRATEGY]

    @cached_property
    def now(self) -> _Held | None:
        """The flag as it is now, or `None` where it is gone."""
        held = self._read()

        if held is None:
            logger.info("flag is gone, so who it was given to is left out",
                        extra={"flag": self.flag})

        return held

    @cached_property
    def changed_by_themselves(self) -> list[dict[str, Any]]:
        """The rows of its strategies that are no switch's own.

        Unleash gives a flag a strategy as it is switched on, and switches one off with
        its last: each is one act, and the switch says it."""
        switched = {row.get(EVENT_GROUP) for row in self._switches} - {None}

        return [row for row in self._of_strategies if row.get(EVENT_GROUP) not in switched]

    def was_on_at(self, order: int) -> bool:
        """Whether the flag was on when the row of that `order` was recorded: what the next
        switch moved it from, else what the one before it moved it to, else what it is."""
        after = next((row for row in self._switches if _recorded_order(row) > order), None)

        if after is not None:
            return bool(after[EVENT_TYPE] == DISABLED_EVENT)

        before = [row for row in self._switches if _recorded_order(row) < order]

        if before:
            return bool(before[-1][EVENT_TYPE] == ENABLED_EVENT)

        return self.now is not None and self.now.enabled

    def had_before(self, order: int) -> dict[str, dict[str, Any] | None]:
        """The strategies the flag had just before the row of that `order`, by their ids:
        the ones it has, with every change since taken back. `None` for one that was there
        and is not recorded."""
        had: dict[str, dict[str, Any] | None] = {
            str(strategy[STRATEGY_ID]): strategy
            for strategy in (self.now.strategies if self.now is not None else ())
        }

        for row in reversed(self._of_strategies):
            if _recorded_order(row) < order:
                break

            changed = _the_strategy_of(row)

            if row[EVENT_TYPE] == STRATEGY_ADDED_EVENT:
                had.pop(changed, None)
            else:
                had[changed] = row.get(EVENT_BEFORE)

        return had

    def told_of(self, segment: int, *, since: int) -> bool:
        """Whether a row from the order `since` on has a strategy held to the segment, as it
        was or as it became."""
        return any(is_held_to(strategy, segment)
                   for row in self._of_strategies if _recorded_order(row) >= since
                   for strategy in (row.get(EVENT_BEFORE), row.get(EVENT_AFTER))
                   if strategy)


class Unleash:
    """The flag port, answered by one Unleash server.

    Holds the admin credential, for the write, the admin read and the event log,
    and the evaluation credential, for confirming a write as the service sees it
    - the evaluation the Target Service reads is answered to that credential.

    A class because every request under one credential shares one configured
    client. `transport` is where a test puts the provider; left out, requests go
    over the network.
    """

    def __init__(self,
                 settings: UnleashSettings,
                 transport: httpx2.BaseTransport | None = None,
                 sleep: Sleep = time.sleep) -> None:
        self._settings = settings
        # The provider's address, as a failure says it.
        self._at = settings.base_url
        self._frontend = _a_client(settings.base_url, settings.frontend_token, transport)
        self._admin = _a_client(settings.base_url, settings.admin_token, transport)
        self._sleep = sleep

    def close(self) -> None:
        """Closes both clients."""
        self._frontend.close()
        self._admin.close()

    def state_of(self, service: str | None, flag: str, /) -> FlagState:
        """Whether `service`'s `flag` is on in the configured environment, as the
        admin API holds it, dated by the answer's own `Date`.

        Never read from evaluation, which is a cache and says neither what the
        provider holds nor when. The configured environment alone: the answer
        lists every environment the flag can be used in, and the one listed first
        is not the one asked about.

        Any failure to get a dated state - no project declared for the service,
        unreachable host, error status (a flag that does not exist among them),
        unreadable body, a flag not in the configured environment, a missing or
        unreadable `Date` - becomes
        `FlagProviderUnavailable`. Not dated by this process instead: the date is
        what the change is later made over, and a read with no time of the
        provider's own cannot be compared with its history.
        """
        path = self._feature_path(self._project_of(service), flag)
        the_flag_unreadable = self._the_flag_unreadable(flag, path)
        response = self._asked(path, the_flag_unreadable)

        with _in_a_shape_this_reads(the_flag_unreadable):
            held = self._held_here_in(response.json())
            read_at = the_date_on(response)

        if held is None:
            raise FlagProviderUnavailable(
                f"{the_flag_unreadable}: the flag is not in environment "
                f"[{self._settings.environment}]"
            )

        if read_at is None:
            raise FlagProviderUnavailable(
                f"{the_flag_unreadable}: the provider gave no date for the read"
            )

        return FlagState(enabled=held.enabled, read_at=read_at)

    def set(self, service: str | None, flag: str, /, *, enabled: bool) -> FlagUndo:
        """Sets `service`'s `flag` on or off in the configured environment and waits
        until it is.

        Returns the undo descriptor: the state that existed before, which is what
        restores it, and the service the flag was found by. `was_enabled` is the
        opposite of what is being set rather than a fresh reading of the flag - this
        is only ever called to move a flag from one state to the other, and
        re-reading it here would open a window in which the answer changed between
        the two calls without making the record any truer.

        Raises `FlagWriteFailed` unless the provider accepted the change *and*
        the change came into force (`_wait_until_in_force`), saying what it left behind. A
        write the provider never took left nothing; one whose answer was lost may
        have flipped the flag, and says nothing either way. One the provider took
        and nobody saw in force has flipped it, so the failure carries what puts
        it back.
        """
        try:
            project = self._project_of(service)
        except FlagProviderUnavailable as error:
            raise FlagWriteFailed(
                f"could not set flag [{flag}] {flag_state_name(enabled=enabled)}: {error}",
                known_not_applied=True,
                left_behind=None
            ) from error

        path = self._toggle_path(project, flag, enabled=enabled)

        try:
            response = self._admin.post(path)
            raise_for_status(response)
        except Exception as error:
            raise FlagWriteFailed(
                f"could not set flag [{flag}] {flag_state_name(enabled=enabled)} at "
                f"[{self._at}{path}]: {_said_of(error)}",
                known_not_applied=known_not_applied(_THE_WRITE, error),
                left_behind=None
            ) from error

        undo = FlagUndo(
            flag=flag,
            service=service,
            was_enabled=not enabled,
            environment=self._settings.environment,
            written_at=_when_the_provider_recorded(flag, response)
        )

        self._wait_until_in_force(project, flag, enabled=enabled, undo=undo)

        return undo

    def changes_since(self,
                      service: str | None,
                      since: datetime, /) -> list[RecordedFlagChange]:
        """The changes of `service`'s flags recorded in the configured environment at
        or after `since`, oldest first: every switch, and every change of who gets a
        flag that was on (`_who_gets_it_changed`).

        Ordered oldest-first although the provider answers newest-first, matching
        every other windowed read in Argus. Callers ask which change was *latest*,
        and having one direction decided here rather than at each call site is
        what stops two of them disagreeing about which end of the list that is.

        The search is asked for this environment's changes alone, and where projects
        are declared for this project's, which can only narrow its answer to what is
        kept here, and what is kept is checked here all the same. The segments changed
        are a second search, with no filter but that: a segment's row names no flag, no
        project and no environment, and one asked for under any of them is not found.

        A flag or a segment's users that could not be read leave the whole history
        unread, never short: what they would have said is a change nobody is told of.
        """
        project = self._project_of(service)
        changes = {SEARCH_TYPE: f"{ANY_OF_OPERATOR}{','.join((*_THE_SWITCHES, *_OF_A_STRATEGY))}",
                   SEARCH_ENVIRONMENT: f"{EQUALS_OPERATOR}{self._settings.environment}"}

        if self._settings.projects:
            changes[SEARCH_PROJECT] = f"{EQUALS_OPERATOR}{project}"

        with _in_a_shape_this_reads(self._the_history_unreadable()):
            here = [row for row in self._recorded_since(since, changes)
                    if self._is_of_a_flag_here(project, row)]
            segments = [
                row for row in self._recorded_since(
                    since, {SEARCH_TYPE: f"{EQUALS_OPERATOR}{SEGMENT_UPDATED_EVENT}"}
                ) if row.get(EVENT_TYPE) == SEGMENT_UPDATED_EVENT
            ]
            found: list[tuple[int, RecordedFlagChange]] = [
                (_recorded_order(row), self._as_flag_change(row))
                for row in here if row[EVENT_TYPE] in _THE_SWITCHES
            ]
            found += self._who_gets_it_changed(project, here, segments)

            return [change for _, change in
                    sorted(found, key=lambda each: (each[0], each[1].flag))]

    def _recorded_since(self, since: datetime, asked: Mapping[str, str]) -> list[dict[str, Any]]:
        """The rows the event search finds for `asked`, recorded at or after `since`, in the
        order they were recorded in.

        The search answers newest first, a page at a time, and is read until the first
        event older than `since`, until the pages have held as many events as it says it
        matched, or until a page comes back empty. Never because a page came back short - a
        page asked larger than the provider serves comes back short, and says nothing of it.
        An event read twice, pushed onto the next page by one recorded between the two, is
        kept once, by its id.

        It is asked for no `from`: the provider cuts one at a day in its database session's
        zone, and a cut made there could drop a change the moment asked from keeps - so the
        moment is applied here.
        """
        kept: dict[int, dict[str, Any]] = {}
        read = 0

        while True:
            page, total = self._a_page_of_the_history(asked, read)
            read += len(page)
            within = list(takewhile(
                lambda event: parse_iso(event[EVENT_CREATED_AT]) >= since, page
            ))
            kept.update((_recorded_order(event), event) for event in within)

            if not page or len(within) < len(page) or read >= total:
                break

        return [kept[order] for order in sorted(kept)]

    def _who_gets_it_changed(self,
                             project: str,
                             here: Sequence[dict[str, Any]],
                             segments: Sequence[dict[str, Any]]
                             ) -> Iterator[tuple[int, AudienceChange]]:
        """Each change of who gets a flag that was on, with the place its row was recorded in:
        by a strategy of the flag's in a row of `here`, or by one of `segments` it was held
        to.

        One that moved nobody is none: the flag was given to everybody by another strategy
        then, or what the strategy lets through is what it did. A strategy a switch
        changed is the switch's. A flag that is gone is given to nobody, and nothing of it
        can be put back.
        """
        flags: dict[str, _FlagsRows] = {}

        def of(flag: str, its_project: str) -> _FlagsRows:
            if flag not in flags:
                flags[flag] = _FlagsRows(flag, [row for row in here if row[EVENT_FLAG] == flag],
                                         partial(self._held_now, its_project, flag))

            return flags[flag]

        for row in here:
            of(text_under(row, EVENT_FLAG), row.get(EVENT_PROJECT) or project)

        for flag in list(flags.values()):
            yield from self._by_its_strategies(flag)

        users: dict[int, list[tuple[str, str]]] = {}

        for row in segments:
            segment = int(row[EVENT_AFTER][SEGMENT_ID])

            if segment not in users:
                users[segment] = self._what_uses(segment, project)

            using = {of(name, its_project).flag for name, its_project in users[segment]}

            for flag in flags.values():
                if flag.flag in using or flag.told_of(segment, since=_recorded_order(row)):
                    yield from self._by_a_segment(flag, segment, row)

    def _by_its_strategies(self, flag: _FlagsRows) -> Iterator[tuple[int, AudienceChange]]:
        """Each change of who gets `flag` that one of its own strategies made."""
        for row in flag.changed_by_themselves:
            order = _recorded_order(row)

            if not flag.was_on_at(order) or flag.now is None:
                continue

            others = flag.had_before(order)
            others.pop(_the_strategy_of(row), None)

            yield from self._told(row, flag.flag, others.values(),
                                  _as_it_was(row, EVENT_BEFORE, STRATEGY_ADDED_EVENT, others),
                                  _as_it_was(row, EVENT_AFTER, STRATEGY_REMOVED_EVENT, others))

    def _by_a_segment(self,
                      flag: _FlagsRows,
                      segment: int,
                      row: Mapping[str, Any]) -> Iterator[tuple[int, AudienceChange]]:
        """The change of who gets `flag` that `row`, a change of the segment, made: nothing
        where no strategy that let anybody through was held to it then. Of several that
        were, the first says it."""
        order = _recorded_order(row)

        if not flag.was_on_at(order) or flag.now is None:
            return

        had = flag.had_before(order)

        for key, strategy in had.items():
            if (strategy and is_held_to(strategy, segment)
                    and let_through_by(strategy) != NOBODY):
                yield from self._told(
                    row, flag.flag, [other for its, other in had.items() if its != key],
                    _held_to_as_it_was(row, EVENT_BEFORE, segment, strategy),
                    _held_to_as_it_was(row, EVENT_AFTER, segment, strategy)
                )

                return

    def _told(self,
              row: Mapping[str, Any],
              flag: str,
              others: Iterable[Mapping[str, Any] | None],
              before: Who,
              after: Who) -> Iterator[tuple[int, AudienceChange]]:
        """`row` as the change of who gets `flag` that it was, or nothing where it moved
        nobody: `others` are the strategies the flag had beside the one it changed."""
        if moves_nobody(before, after) or any(other and let_through_by(other) == EVERYBODY
                                              for other in others):
            return

        was, became = in_words(before, after)
        actor = _who_made(row)

        yield _recorded_order(row), AudienceChange(
            flag=flag,
            before=was,
            after=became,
            occurred_at=parse_iso(row[EVENT_CREATED_AT]),
            actor=actor,
            made_by_argus=self._was_argus(actor)
        )

    def _what_uses(self, segment: int, project: str) -> list[tuple[str, str]]:
        """The flags with a strategy held to `segment` now, in the configured environment
        and, where projects are declared, in `project`: each with the project it is in.

        None where the segment is gone, as where nothing uses it: which flags were held to
        it before is then in their own rows. Raises `FlagProviderUnavailable` where nobody
        could say.
        """
        path = f"{SEGMENTS_PATH}/{segment}/strategies"
        unreadable = f"could not read what uses segment [{segment}] at [{self._at}{path}]"
        response = self._asked_for_what_may_be_gone(path, unreadable)

        if response is None:
            return []

        with _in_a_shape_this_reads(unreadable):
            return [(strategy[USED_BY_FLAG], strategy[USED_IN_PROJECT])
                    for strategy in response.json()[USING_IT]
                    if strategy[USED_IN_ENVIRONMENT] == self._settings.environment
                    and (not self._settings.projects or strategy[USED_IN_PROJECT] == project)]

    def _held_now(self, project: str, flag: str) -> _Held | None:
        """`flag` as the admin API holds it now in the configured environment, or `None`
        where it is gone from there. Raises `FlagProviderUnavailable` where nobody could
        say."""
        path = self._feature_path(project, flag)
        unreadable = self._the_flag_unreadable(flag, path)
        response = self._asked_for_what_may_be_gone(path, unreadable)

        if response is None:
            return None

        with _in_a_shape_this_reads(unreadable):
            return self._held_here_in(response.json())

    def _held_for_some_alone(self, project: str, flag: str) -> _Held | None:
        """`flag` as `_held_now` has it where somebody is left out of it, or `None` where
        nobody is, or it is gone. Raises `FlagProviderUnavailable` where nobody could say, a
        strategy in a shape this cannot read among the reasons."""
        held = self._held_now(project, flag)
        unreadable = self._the_flag_unreadable(flag, self._feature_path(project, flag))

        with _in_a_shape_this_reads(unreadable):
            return None if held is None or held.is_given_to_everybody else held

    def _asked(self, path: str, unreadable: str) -> httpx2.Response:
        """What the admin API answers at `path`, or `FlagProviderUnavailable`, said after
        `unreadable`."""
        try:
            return raise_for_status(self._admin.get(path))
        except Exception as error:
            raise FlagProviderUnavailable(f"{unreadable}: {_said_of(error)}") from error

    def _asked_for_what_may_be_gone(self, path: str, unreadable: str) -> httpx2.Response | None:
        """As `_asked`, with `None` where the provider says there is no such thing."""
        try:
            response = self._admin.get(path)

            return (None if response.status_code == _NOT_FOUND
                    else raise_for_status(response))
        except Exception as error:
            raise FlagProviderUnavailable(f"{unreadable}: {_said_of(error)}") from error

    def _the_flag_unreadable(self, flag: str, path: str) -> str:
        return f"could not read flag [{flag}] at [{self._at}{path}]"

    def others_changed_since(self,
                             service: str | None,
                             flag: str,
                             since: datetime, /) -> bool | None:
        """Whether anybody but Argus changed `service`'s `flag` at or after `since`.

        What an undo consults before it writes: a change made after Argus's own
        is somebody's deliberate decision, and putting the flag back would
        overwrite it. A change nobody is recorded for counts as somebody else's -
        a flag left as found can be put back by hand, and an overwritten decision
        cannot.

        `None` where nobody can say: no actor is configured, so the provider
        cannot tell Argus's changes from anybody's, or the history could not be
        read - the difference between putting a change back and overwriting a
        person.
        """
        changes = self._changes_to_attribute(service, flag, since)

        if changes is None:
            return None

        return any(change.made_by_argus is False for change in changes)

    def _changes_to_attribute(self,
                              service: str | None,
                              flag: str,
                              since: datetime) -> list[RecordedFlagChange] | None:
        """`flag`'s changes since `since`, or `None` where nobody can say whose
        any of them was.

        Not raised where the history could not be read: "could not ask" is an
        answer the question's callers have a move for. The reason is logged
        here, where the failure still is, since the answer loses it.
        """
        if not self._settings.actor:
            return None

        try:
            changes = self.changes_since(service, since)
        except FlagProviderUnavailable:
            logger.warning("flag history could not be read", exc_info=True, extra={"flag": flag})

            return None

        return [change for change in changes if change.flag == flag]

    def _project_of(self, service: str | None) -> str:
        """The project `service`'s flags are in: its own where projects are declared,
        and the one there is where none is, or where no service was recorded.

        Raises `FlagProviderUnavailable` for a service left out of the ones declared:
        asked about in any project, it would be told that nothing of it changed."""
        if service is None or not self._settings.projects:
            return self._settings.project

        for entry in self._settings.projects:
            if entry.service == service:
                return entry.project

        raise FlagProviderUnavailable(
            f"UNLEASH_PROJECTS declares no project for [{service}], so its flags cannot be found"
        )

    def _a_page_of_the_history(self,
                               asked: Mapping[str, str],
                               offset: int) -> tuple[list[dict[str, Any]], int]:
        """The page of the event search for `asked` starting `offset` events from the
        newest, and how many events the search matched in all.

        An answer missing either is unreadable rather than an empty page: an
        empty page ends the read, and a history cut short there reads as nothing
        having changed."""
        query: dict[str, str | int] = {
            **asked, SEARCH_OFFSET: offset, SEARCH_LIMIT: EVENTS_PAGE_SIZE
        }

        try:
            response = self._admin.get(EVENTS_PATH, params=query)
            raise_for_status(response)
        except Exception as error:
            raise FlagProviderUnavailable(
                f"{self._the_history_unreadable()}: {_said_of(error)}"
            ) from error

        with _in_a_shape_this_reads(self._the_history_unreadable()):
            body: dict[str, Any] = response.json()
            page: list[dict[str, Any]] = body[EVENTS]

            return page, int(body[EVENTS_TOTAL])

    def _the_history_unreadable(self) -> str:
        """How a history this could not read begins saying so: where it was asked."""
        return f"could not read flag history at [{self._at}{EVENTS_PATH}]"

    def _wait_until_in_force(self,
                             project: str,
                             flag: str,
                             *,
                             enabled: bool,
                             undo: FlagUndo) -> None:
        """Returns once `flag` is as it was set, or raises `FlagWriteFailed` carrying `undo`.

        Evaluation says so, as the service will see it - of a flag nobody is left out of. It
        is asked with no user, so of one given to some users alone it says off whichever
        way it is, or at a share either: there the provider's own state says so. Where nobody
        could read whom the flag is given to, evaluation is asked, and its failure says its
        own words.
        """
        try:
            held = self._held_for_some_alone(project, flag)
        except FlagProviderUnavailable:
            logger.warning("whom the flag is given to could not be read", exc_info=True,
                           extra={"flag": flag})
            held = None

        if held is None:
            self._wait_until(self._is_evaluating, "still evaluates",
                             flag, enabled=enabled, undo=undo)
        elif held.enabled != enabled:
            self._sleep(_SECONDS_BETWEEN_ATTEMPTS)
            self._wait_until(partial(self._is_held_on, project), "the provider still holds it",
                             flag, enabled=enabled, undo=undo)

    def _wait_until(self,
                    look: Callable[[str, str], bool],
                    seen_as: str,
                    flag: str,
                    *,
                    enabled: bool,
                    undo: FlagUndo) -> None:
        """Returns once `look` finds `flag` as it was set, within `_EVALUATION_ATTEMPTS`
        looks, or raises `FlagWriteFailed` carrying `undo`, and saying after `seen_as` how
        it was still found.

        A look nobody could answer, or in a shape this cannot read, costs that look
        alone: the provider took the write, and one lost answer says nothing of whether
        it is seen. Where the last look was one, its failure is what is raised.
        """
        unconfirmed = f"could not confirm flag [{flag}] is {flag_state_name(enabled=enabled)}"
        unseen: _LookFailed | None = None

        for attempt in range(_EVALUATION_ATTEMPTS):
            found: bool | None = None

            try:
                found, unseen = look(flag, unconfirmed), None
            except _LookFailed as error:
                # Once however many looks in a row it costs.
                if unseen is None:
                    logger.warning("whether the flag is evaluating could not be read",
                                   exc_info=True, extra={"flag": flag})

                unseen = error

            if found == enabled:
                return

            if attempt + 1 < _EVALUATION_ATTEMPTS:
                self._sleep(_SECONDS_BETWEEN_ATTEMPTS)

        if unseen is not None:
            raise FlagWriteFailed(str(unseen), left_behind=undo) from unseen.__cause__

        logger.warning("flag accepted but not evaluating", extra={"flag": flag, "enabled": enabled})

        raise FlagWriteFailed(
            f"flag [{flag}] was accepted as {flag_state_name(enabled=enabled)} but {seen_as} "
            f"{flag_state_name(enabled=not enabled)}",
            left_behind=undo
        )

    def _is_held_on(self, project: str, flag: str, unconfirmed: str) -> bool:
        """Whether the provider holds `flag` on now, or `_LookFailed`, said after
        `unconfirmed`, where nobody can say."""
        try:
            held = self._held_now(project, flag)
        except FlagProviderUnavailable as error:
            raise _LookFailed(f"{unconfirmed}: {error}") from error

        return held is not None and held.enabled

    def _is_evaluating(self, flag: str, unconfirmed: str) -> bool:
        """Whether `flag` evaluates true now, or `_LookFailed`, said after
        `unconfirmed`, where nobody can say."""
        try:
            answered = raise_for_status(self._frontend.get(EVALUATION_PATH))
        except Exception as error:
            raise _LookFailed(f"{unconfirmed}: {_said_of(error)}") from error

        try:
            return flag in _the_enabled_in(answered.json())
        except UNREADABLE as error:
            raise _LookFailed(_said_unreadable(unconfirmed, error)) from error

    def _feature_path(self, project: str, flag: str) -> str:
        return f"/api/admin/projects/{project}/features/{flag}"

    def _toggle_path(self, project: str, flag: str, *, enabled: bool) -> str:
        return (
            f"{self._feature_path(project, flag)}"
            f"/environments/{self._settings.environment}/{_state_name(enabled=enabled)}"
        )

    def _held_here_in(self, feature: dict[str, Any]) -> _Held | None:
        """What the admin read of a flag says of it in the configured environment, or
        `None` where the flag is not in it: a flag never read there is not off there."""
        for environment in feature.get(FEATURE_ENVIRONMENTS, []):
            if environment.get(ENVIRONMENT_NAME) == self._settings.environment:
                return _Held(enabled=bool(environment[ENVIRONMENT_ENABLED]),
                             strategies=environment.get(ENVIRONMENT_STRATEGIES) or ())

        return None

    def _is_of_a_flag_here(self, project: str, event: dict[str, Any]) -> bool:
        """Whether a log row is a flag switched, or a strategy of one changed, in the
        configured environment, and in `project` where projects are declared."""
        return (
            event.get(EVENT_TYPE) in (*_THE_SWITCHES, *_OF_A_STRATEGY)
            and event.get(EVENT_ENVIRONMENT) == self._settings.environment
            and event.get(EVENT_FLAG) is not None
            and (not self._settings.projects or event.get(EVENT_PROJECT) == project)
        )

    def _as_flag_change(self, event: dict[str, Any]) -> FlagChange:
        """A switch's log row in the provider's shape, as the vendor-neutral fact it
        records. Deterministic mapping, never a model: a hallucinated toggle is a
        write to the wrong flag."""
        actor = _who_made(event)

        return FlagChange(
            flag=text_under(event, EVENT_FLAG),
            enabled=event[EVENT_TYPE] == ENABLED_EVENT,
            occurred_at=parse_iso(event[EVENT_CREATED_AT]),
            actor=actor,
            made_by_argus=self._was_argus(actor)
        )

    def _was_argus(self, actor: str | None) -> bool | None:
        """Whether the provider's author for a change is the name Argus writes under.

        `None` where no name is configured: Argus and its operators then share a
        credential, and the provider cannot tell their changes apart. A change
        with no recorded author is not Argus's - "the provider did not say" is not
        "Argus did it". The comparison ignores case: the name is seeded in the
        Target Environment's repository and compared in this one, and drift
        between the two would switch the recognition off quietly.
        """
        if not self._settings.actor:
            return None

        return actor is not None and actor.casefold() == self._settings.actor.casefold()


def _a_client(base_url: str,
              token: str,
              transport: httpx2.BaseTransport | None) -> httpx2.Client:
    """One client carrying what every request under one credential shares.

    Unleash takes the token bare, with no scheme in front of it."""
    return open_client(
        base_url=base_url,
        headers={AUTHORIZATION_HEADER: token},
        timeout=REQUEST_TIMEOUT_SECONDS,
        transport=transport
    )


@contextmanager
def _in_a_shape_this_reads(unreadable: str) -> Iterator[None]:
    """Reading an answer the provider gave, or `FlagProviderUnavailable` -
    beginning `unreadable` - where the answer is in a shape this cannot read.

    A provider that would not answer is said in its own words, never as a
    shape: where an asking happens inside this, as each page of the history
    is asked inside its read, its failure is already `FlagProviderUnavailable`
    and passes untouched.
    """
    try:
        yield
    except UNREADABLE as error:
        raise FlagProviderUnavailable(_said_unreadable(unreadable, error)) from error


def _said_of(error: BaseException) -> str:
    """A request that failed, as Unleash answered it - the status and the words for
    it - or in the failure's own words where there was no answer."""
    return the_status_said(error, "Unleash") or said_in_its_words(error)


def _said_unreadable(unreadable: str, error: BaseException) -> str:
    """An answer in a shape this cannot read, said after `unreadable` - with
    the type of what failed, since a `KeyError`'s own words are only the key it
    missed."""
    return f"{unreadable}: an answer in a shape this cannot read: {said_with_its_type(error)}"


def _the_enabled_in(evaluation: dict[str, Any]) -> list[str]:
    """The names of the flags an evaluation answer says are on, in its order.

    A flag that is off is *absent* from the provider's answer rather than
    present and false, so presence is the signal. The `enabled` field is still
    honoured where it appears - a provider that starts reporting disabled
    toggles explicitly would otherwise have every one of them read as on, which
    is the failure that turns a healthy environment into a flag Mitigation
    reverts.

    An answer with no list of toggles raises `KeyError`: it says nothing of any
    flag, and read as an empty one it would say every flag is off.
    """
    return [
        toggle[TOGGLE_NAME]
        for toggle in evaluation[TOGGLES]
        if toggle.get(TOGGLE_ENABLED, True)
    ]


def _when_the_provider_recorded(flag: str, response: httpx2.Response) -> datetime | None:
    """The provider's own time for this write, or `None` where it gave none.

    Read from the response rather than taken from this process's clock, because
    of what it is for: an undo asks the provider which changes came after this
    one, and the provider answers with its own timestamps. Two clocks compared
    against each other are wrong by however much they disagree, and the
    disagreement is invisible - it looks like nobody having touched the flag.

    Absent rather than substituted where the header is missing or unreadable. An
    undo has an answer for a moment it does not know - it says the state could
    not be established - and that is a better answer than a number this process
    made up.
    """
    try:
        written_at = the_date_on(response)
    except ValueError:
        logger.warning("provider gave no write time",
                       extra={"flag": flag, "date": response.headers.get(DATE_HEADER)})
        return None

    if written_at is None:
        logger.warning("provider gave no write time", extra={"flag": flag})

    return written_at


def _recorded_order(event: Mapping[str, Any]) -> int:
    """The provider's own insertion sequence for a log row.

    Ordering on the timestamp instead would leave two changes tied whenever they
    land in the same second, and a flag switched on and straight back off does
    exactly that. A stable sort then keeps the order the provider listed them in,
    which is newest first, so "the latest change" becomes the earliest one and
    the flag gets reverted the wrong way. The event id is the sequence actually
    recorded and it does not tie. It stays inside this adapter: `FlagChange` is
    vendor-neutral and carries no provider id.
    """
    return int(event[EVENT_ID])


def _who_made(event: Mapping[str, Any]) -> str | None:
    """Who a log row says made it, or `None` where it names nobody."""
    return text_under(event, EVENT_CREATED_BY) if event.get(EVENT_CREATED_BY) is not None else None


def _the_strategy_of(row: Mapping[str, Any]) -> str:
    """The id of the strategy a row tells of. One it kept no record of is told from every
    other by the row."""
    kept = row.get(EVENT_AFTER) or row.get(EVENT_BEFORE)

    return str(kept[STRATEGY_ID]) if kept else f"of row {_recorded_order(row)}"


def _as_it_was(row: Mapping[str, Any],
               side: str,
               there_was_none_of: str,
               others: Mapping[str, object]) -> Who:
    """Whom a strategy's row says it let through, on one `side` of the change.

    There was none before one was added, nor is after one was removed (`there_was_none_of`).
    Beside `others`, that is one rule fewer; and a flag that is on with none at all is given to
    everybody."""
    if row[EVENT_TYPE] == there_was_none_of:
        return NO_SUCH_RULE if others else EVERYBODY

    kept = row.get(side)

    return let_through_by(kept) if kept else NOT_RECORDED


def _held_to_as_it_was(row: Mapping[str, Any],
                       side: str,
                       segment: int,
                       strategy: Mapping[str, Any]) -> Who:
    """Whom `strategy` let through with the segment as its row says it was on one `side`."""
    kept = row.get(side)

    return (let_through_by(strategy, Segment(id=segment, constraints=kept.get(CONSTRAINTS) or ()))
            if kept else NOT_RECORDED)


def _state_name(*, enabled: bool) -> str:
    """The path segment that sets a state, in the provider's spelling. Not how
    a state is said: that is `flag_state_name`'s, in every sentence alike."""
    return "on" if enabled else "off"
