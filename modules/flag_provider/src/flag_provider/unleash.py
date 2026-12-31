"""The feature-flag provider, as an Unleash server answers for it.

The only place in Argus that knows Unleash's wire shape: its routes, which of its
two credentials each one is asked under, where in each answer the fact asked about
lives, and the names its event log records a toggle under. Everything above the
port asks for what it wants and gets Argus's own values back.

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

A flag is addressed by the project it is in, so a service's flags are the flags of
the project declared for it. Where none is declared for any, every service's are in
the one project `UNLEASH_PROJECT` names.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from itertools import takewhile
from typing import Any, Final, Self

import httpx2
from core import (
    AUTHORIZATION_HEADER,
    UNREADABLE,
    AdapterSettings,
    AddressStr,
    Sleep,
    WrittenStr,
    parse_iso,
    said_in_its_words,
    said_with_its_type,
    services_left_out,
    text_under,
    without_a_password,
)
from evidence_contract import FlagChange, flag_state_name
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

from flag_provider.failures import FlagProviderUnavailable, FlagWriteFailed

logger = logging.getLogger(__name__)

# The routes, as Unleash spells them. Evaluation is the frontend API, answered to
# the evaluation credential; the event log is searched through the admin API's.
EVALUATION_PATH: Final = "/api/frontend"
EVENTS_PATH: Final = "/api/admin/search/events"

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
# flag can be used in and whether it is on there.
FEATURE_ENVIRONMENTS: Final = "environments"
ENVIRONMENT_NAME: Final = "name"
ENVIRONMENT_ENABLED: Final = "enabled"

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

# The provider's own names for the two events that change what a service
# evaluates. Everything else in its log - features created, strategies added,
# tokens issued - left evaluation where it was, and so is not a change to undo.
ENABLED_EVENT: Final = "feature-environment-enabled"
DISABLED_EVENT: Final = "feature-environment-disabled"

# What a token begins with, up to the first of these: the project it is of, or one of
# two that name no single project - every one there is, and a list the server keeps.
TOKEN_PROJECT_END: Final = ":"
EVERY_PROJECT: Final = "*"
SEVERAL_PROJECTS: Final = "[]"

# The method the admin write is made with, as the classification of its
# failure is asked about it.
_THE_WRITE: Final = "POST"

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

    base_url: AddressStr = Field(default=..., min_length=1)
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
    """Whether a flag is evaluating could not be read, by one look."""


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
        self._at = without_a_password(settings.base_url, configured_in="UNLEASH_BASE_URL")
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
        the_flag_unreadable = f"could not read flag [{flag}] at [{self._at}{path}]"

        try:
            response = self._admin.get(path)
            raise_for_status(response)
        except Exception as error:
            raise FlagProviderUnavailable(
                f"{the_flag_unreadable}: {_said_of(error)}"
            ) from error

        with _in_a_shape_this_reads(the_flag_unreadable):
            enabled = self._enabled_here_in(response.json())
            read_at = the_date_on(response)

        if enabled is None:
            raise FlagProviderUnavailable(
                f"{the_flag_unreadable}: the flag is not in environment "
                f"[{self._settings.environment}]"
            )

        if read_at is None:
            raise FlagProviderUnavailable(
                f"{the_flag_unreadable}: the provider gave no date for the read"
            )

        return FlagState(enabled=enabled, read_at=read_at)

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
        the change became visible to evaluation, saying what it left behind. A
        write the provider never took left nothing; one whose answer was lost may
        have flipped the flag, and says nothing either way. One the provider took
        and nobody saw evaluating has flipped it, so the failure carries what puts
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

        self._wait_until_evaluating(flag, enabled=enabled, undo=undo)

        return undo

    def changes_since(self, service: str | None, since: datetime, /) -> list[FlagChange]:
        """The toggles of `service`'s flags recorded in the configured environment at
        or after `since`, oldest first.

        Ordered oldest-first although the provider answers newest-first, matching
        every other windowed read in Argus. Callers ask which change was *latest*,
        and having one direction decided here rather than at each call site is
        what stops two of them disagreeing about which end of the list that is.

        Read from the provider's event search, which answers newest first, a page
        at a time: until the first event older than `since`, until the pages have
        held as many events as the search says it matched, or until a page comes
        back empty. Never because a page came back short - a page asked larger
        than the provider serves comes back short, and says nothing of it. An
        event read twice, pushed onto the next page by one recorded between the
        two, is kept once, by its id.

        The search is asked for this environment's toggles alone, and where projects
        are declared for this project's, which can only narrow its answer to what is
        kept here, and what is kept is checked here all the same. It is asked for no
        `from`: the provider cuts one at a day in its database session's zone, and a
        cut made there could drop a change the moment asked from keeps - so the moment
        is applied here.
        """
        project = self._project_of(service)
        kept: dict[int, dict[str, Any]] = {}
        read = 0

        with _in_a_shape_this_reads(self._the_history_unreadable()):
            while True:
                page, total = self._a_page_of_the_history(project, read)
                read += len(page)
                within = list(takewhile(
                    lambda event: parse_iso(event[EVENT_CREATED_AT]) >= since, page
                ))
                kept.update((_recorded_order(event), event) for event in within)

                if not page or len(within) < len(page) or read >= total:
                    break

            toggles = [
                event for event in kept.values() if self._is_a_toggle_here(project, event)
            ]

            return [self._as_flag_change(event) for event in sorted(toggles, key=_recorded_order)]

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
                              since: datetime) -> list[FlagChange] | None:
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
                               project: str,
                               offset: int) -> tuple[list[dict[str, Any]], int]:
        """The page of the event search starting `offset` events from the newest,
        and how many events the search matched in all.

        An answer missing either is unreadable rather than an empty page: an
        empty page ends the read, and a history cut short there reads as nothing
        having changed."""
        query: dict[str, str | int] = {
            SEARCH_TYPE: f"{ANY_OF_OPERATOR}{ENABLED_EVENT},{DISABLED_EVENT}",
            SEARCH_ENVIRONMENT: f"{EQUALS_OPERATOR}{self._settings.environment}",
            SEARCH_OFFSET: offset,
            SEARCH_LIMIT: EVENTS_PAGE_SIZE
        }

        if self._settings.projects:
            query[SEARCH_PROJECT] = f"{EQUALS_OPERATOR}{project}"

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

    def _wait_until_evaluating(self, flag: str, *, enabled: bool, undo: FlagUndo) -> None:
        """Returns once `flag` evaluates as it was set, within `_EVALUATION_ATTEMPTS`
        looks, or raises `FlagWriteFailed` carrying `undo`.

        A look nobody could answer, or in a shape this cannot read, costs that look
        alone: the provider took the write, and one lost answer says nothing of whether
        it is seen. Where the last look was one, its failure is what is raised.
        """
        unconfirmed = f"could not confirm flag [{flag}] is {flag_state_name(enabled=enabled)}"
        unseen: _LookFailed | None = None

        for attempt in range(_EVALUATION_ATTEMPTS):
            evaluating: bool | None = None

            try:
                evaluating, unseen = self._is_evaluating(flag, unconfirmed), None
            except _LookFailed as error:
                # Once however many looks in a row it costs.
                if unseen is None:
                    logger.warning("whether the flag is evaluating could not be read",
                                   exc_info=True, extra={"flag": flag})

                unseen = error

            if evaluating == enabled:
                return

            if attempt + 1 < _EVALUATION_ATTEMPTS:
                self._sleep(_SECONDS_BETWEEN_ATTEMPTS)

        if unseen is not None:
            raise FlagWriteFailed(str(unseen), left_behind=undo) from unseen.__cause__

        logger.warning("flag accepted but not evaluating", extra={"flag": flag, "enabled": enabled})

        raise FlagWriteFailed(
            f"flag [{flag}] was accepted as {flag_state_name(enabled=enabled)} but still evaluates "
            f"{flag_state_name(enabled=not enabled)}",
            left_behind=undo
        )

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

    def _enabled_here_in(self, feature: dict[str, Any]) -> bool | None:
        """Whether the admin read of a flag says it is on in the configured
        environment, or `None` where the flag is not in it: a flag never read
        there is not off there."""
        for environment in feature.get(FEATURE_ENVIRONMENTS, []):
            if environment.get(ENVIRONMENT_NAME) == self._settings.environment:
                return bool(environment[ENVIRONMENT_ENABLED])

        return None

    def _is_a_toggle_here(self, project: str, event: dict[str, Any]) -> bool:
        """Whether a log row is a flag switched in the configured environment, and in
        `project` where projects are declared."""
        return (
            event.get(EVENT_TYPE) in (ENABLED_EVENT, DISABLED_EVENT)
            and event.get(EVENT_ENVIRONMENT) == self._settings.environment
            and event.get(EVENT_FLAG) is not None
            and (not self._settings.projects or event.get(EVENT_PROJECT) == project)
        )

    def _as_flag_change(self, event: dict[str, Any]) -> FlagChange:
        """One log row in the provider's shape, as the vendor-neutral fact it
        records. Deterministic mapping, never a model: a hallucinated toggle is a
        write to the wrong flag."""
        actor = (text_under(event, EVENT_CREATED_BY)
                 if event.get(EVENT_CREATED_BY) is not None else None)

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


def _recorded_order(event: dict[str, Any]) -> int:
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


def _state_name(*, enabled: bool) -> str:
    """The path segment that sets a state, in the provider's spelling. Not how
    a state is said: that is `flag_state_name`'s, in every sentence alike."""
    return "on" if enabled else "off"
