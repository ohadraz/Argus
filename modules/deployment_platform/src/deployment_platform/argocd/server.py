"""What an Argo CD server is asked, as the adapter's own choreography asks it.

The port asks for intents - a rollback planned, made, still Argus's, put back -
and every one of them is several asks of the server, in an order its own rules
dictate: reconciliation is suspended before a rollback because the server refuses
one while it is on, and is kept suspended while a change of Argus's stands
because the server would otherwise re-apply git over it. Those asks, and the
values they answer with, are Argo CD's shape - a numbered history, a sync's
phases, a switch that reconciles an application on its own - and so are written
here, inside the adapter, rather than in the port.

`ArgoCdServer` is the one the choreography is written against and the one its
tests stand in for; `ArgoCdClient` answers it over the wire.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum, StrEnum, auto
from typing import Protocol

from deployment_platform.port import DeploymentPlatformReads, Mark


class MarkedObject(StrEnum):
    """Which of an application's objects a mark is read off (`mark_on`): the one
    whose sync switch a suspension writes, the Deployment a count or a card is
    written to, and the autoscaler whose floor a pin raises. Each carries the
    mark of whatever last wrote it.

    An enum rather than strings, so an adapter answering for every kind is
    checked to answer for every one, and a caller cannot name a kind there is
    none of.
    """

    APPLICATION = "application"
    DEPLOYMENT = "deployment"
    AUTOSCALER = "autoscaler"


@dataclass(frozen=True)
class Autoscaler:
    """Which autoscaler an application has, as the platform names it.

    Two fields rather than a pair of strings: they are one answer to one question,
    and a caller that could swap them would address a namespace by a resource's
    name.
    """

    name: str
    namespace: str


@dataclass(frozen=True)
class AutoscalerBounds:
    """The fewest replicas an autoscaler may fall to, and the most it may rise to."""

    floor: int
    ceiling: int


class SyncPhase(Enum):
    """Where a sync the platform ran stands.

    `TERMINATING` while it is being stopped, and `TERMINATED` once it has ended
    stopped - told apart from `FAILED` and `ERROR`, a run that failed of
    itself, because a stopped run was stopped by somebody, or by the platform
    itself where it stops runs on its own (a sync timeout), and the two may end
    in the same words. Who stopped it is not said here. How the server says a
    run ended stopped is the client's to read.
    """

    RUNNING = auto()
    SUCCEEDED = auto()
    FAILED = auto()
    ERROR = auto()
    TERMINATING = auto()
    TERMINATED = auto()


@dataclass(frozen=True)
class Applied:
    """What an entry or a sync applies, in the two parts the platform compares
    to tell whether one sync is already made: the revision, and the whole
    source (`alreadyAttemptedSync`, controller/appcontroller.go). Each in one
    spelling - an empty field as an absent one, since to the platform's own
    types the two are one value, and the source's keys sorted - so two compare
    equal exactly where the platform's test does. Apart, because a deployment
    can go back on either alone.

    One source, because an application with several is one this adapter cannot
    read the history of: the platform records its deployments with no single
    revision."""

    revision: str
    source: str


@dataclass(frozen=True)
class HistoryEntry:
    """One entry of an application's deployment history, as the choreography
    reads it: the number the platform gives it, the revision it applied, when
    it landed, who started it, and the whole of what it applied.

    `id` is what a rollback is addressed to, and the deployment's identity: the
    platform numbers every entry anew, so two entries are one deployment only
    where they are one entry.

    `applied` is what the entry applied, as the platform compares it: the
    revision and the whole source, never the revision alone. A source edited
    at one commit is a sync the platform runs and records, so two entries of
    one revision may be two different deployments, and only this tells them
    apart.

    `initiated_by` and `made_by_argus` as `DeploymentRecord` has them.
    """

    id: int
    revision: str
    deployed_at: str
    applied: Applied
    initiated_by: str | None
    made_by_argus: bool | None = None


@dataclass(frozen=True)
class RequestedSync:
    """A sync asked of the platform and not yet finished - a rollback among
    them, from the moment the request is answered: the revision it is to, and
    the account that asked, `None` where it names none (the platform's own).

    `made_by_argus` as `DeploymentRecord` has it. `applied` as `HistoryEntry`
    has it, and `None` where the sync names no source of its own - an ordinary
    sync, which applies whatever the application declares. A rollback always
    names one: the source of the entry it returns to."""

    revision: str | None
    initiated_by: str | None
    made_by_argus: bool | None = None
    applied: Applied | None = None


@dataclass(frozen=True)
class SyncRun:
    """The last sync the platform started running: the revision it is to, the
    account that asked, when it started, and where it stands.

    `made_by_argus` as `DeploymentRecord` has it, and `applied` as
    `RequestedSync` has it."""

    revision: str | None
    initiated_by: str | None
    started_at: datetime
    phase: SyncPhase
    made_by_argus: bool | None = None
    applied: Applied | None = None


@dataclass(frozen=True)
class SyncOperations:
    """What the platform says of an application's syncs: the one asked and not
    yet finished, and the last one it ran - either `None` where it says none.

    Both, because they are told apart in time. A request is recorded the moment
    it is answered and runs only later, and the history gains its entry only
    when the run finishes - so between the two a change already asked for shows
    nowhere else.
    """

    requested: RequestedSync | None
    last_run: SyncRun | None


@dataclass(frozen=True)
class MarkFound:
    """A `Mark` as it is read back off an object: the action it names, and the
    moment it says it was written - `None` where it says none, or says one that
    does not read as a time.

    Its own type rather than a `Mark`, because a mark written always knows when
    and one read back may not: whose the change is does not wait on when, and a
    moment nobody can read is said to be unknown rather than made up.
    """

    action_id: str
    written_at: datetime | None


class ArgoCdServer(DeploymentPlatformReads, Protocol):
    """What the choreography asks of an Argo CD server, beside every read.

    Every write that leaves an object changed carries Argus's `Mark` on it. A
    rollback does not: the platform records who rolled back itself, and its
    request has nowhere to put one.

    Failures raise a `DeploymentPlatformError`, as the port's do.
    """

    def now(self, application: str, /) -> datetime:
        """The platform's own clock, as it dates its answer about `application`.

        What a change is planned `since`, read before the state it dates: a
        change the platform records is then put either side of it on one clock.
        """
        ...

    def mark_on(self, application: str, kind: MarkedObject, /) -> MarkFound | None:
        """The mark the application's object `kind` carries - the action it
        names, by its row id, and when it says it was written - or `None` where
        it carries none, or where the application has no such object."""
        ...

    def history_of(self, application: str, /) -> list[HistoryEntry]:
        """Every entry of the application's deployment history, in the order the
        platform serves them - what `deployments_of` says of each to a reader,
        with what only the choreography asks of them."""
        ...

    def sync_operations_of(self, application: str, /) -> SyncOperations:
        """The application's sync asked and not yet finished, and the last one
        the platform ran."""
        ...

    def is_syncing_itself(self, application: str, /) -> bool:
        """Whether the platform reconciles the application on its own."""
        ...

    def suspend_sync(self, application: str, mark: Mark, /) -> None:
        """Stops the platform reconciling the application, keeping its policy."""
        ...

    def resume_sync(self, application: str, mark: Mark, /) -> None:
        """Lets the platform reconcile the application again."""
        ...

    def scale(self, application: str, replicas: int, mark: Mark, /) -> datetime | None:
        """Asks for `replicas` of the application's Deployment, and answers
        with when the platform answered, by its own clock - see `roll_back`."""
        ...

    def roll_back(self, application: str, to_entry: int, /) -> datetime | None:
        """Returns the application to the history entry numbered, and answers
        with when the platform answered, by its own clock.

        What the change's way back is dated by. `None` where the answer did not
        say when: the change landed, so it is not refused, and no other clock
        stands in for the platform's - a reader takes absent as unknown.
        """
        ...

    def autoscaler_of(self, application: str, /) -> Autoscaler | None:
        """The application's autoscaler, or `None` where it has none."""
        ...

    def autoscaler_bounds(self,
                          application: str,
                          autoscaler: Autoscaler,
                          /) -> AutoscalerBounds:
        """The bounds in force, read from the live resource."""
        ...

    def set_autoscaler_floor(self,
                             application: str,
                             autoscaler: Autoscaler,
                             floor: int,
                             mark: Mark,
                             /) -> datetime | None:
        """Raises or lowers the autoscaler's floor, and nothing else about it -
        answering with when the platform answered, as `roll_back` does."""
        ...

    def accelerator_pin_of(self, application: str, /) -> str | None:
        """The card the live Deployment's pods are held to, or `None` where they
        are held to none."""
        ...

    def set_accelerator_pin(self,
                            application: str,
                            accelerator: str | None,
                            mark: Mark,
                            /) -> datetime | None:
        """Holds the Deployment's pods to one card, or releases them where
        `accelerator` is `None` - and changes nothing else it selects on.
        Answers with when the platform answered, as `roll_back` does."""
        ...

    def images_running(self, application: str, /) -> dict[str, str]:
        """The image each of the live Deployment's containers starts, by
        container name - init containers among them."""
        ...

    def images_at(self, application: str, revision: str, /) -> dict[str, str]:
        """The image each container of the application's Deployment is started
        from as the platform renders `revision`, by container name - init
        containers among them.

        Beside `images_running`, it says whether what is running is what that
        revision ships: a change made to the Deployment outside the platform - an
        image set by hand - leaves no history entry, and shows only here.
        """
        ...
