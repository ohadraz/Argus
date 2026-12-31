"""The queue between the process that accepts an alert and the process that
walks it: claiming a run, keeping it, settling it, and holding it while the
write tier makes a change for it.

On a unit of work its caller holds, and never anything else. The queue is driven
inside the caller's own transaction - a run settled with its claims settled
beside it, a change made only while the connection holding the run stays open -
so a queue that opened connections of its own would be one whose writes landed
apart from the decisions they belong to.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime, timedelta
from typing import Protocol

from core import Fence
from incident_events import JoinedAlertSettled
from postgres import UnitOfWork
from postgres.driver import driver_of

from incident_record import joined_alerts
from incident_record.joined_alerts import RuleAnswer
from incident_record.no_longer_open import NoLongerOpen
from incident_record.repository import incidents, runs, taken_actions
from incident_record.run import Run


class RunQueue(Protocol):
    """The incident runs, as the processes that walk them and change the world
    for them hold them."""

    def claim(self, claimed_by: str, lease: timedelta, /) -> Run | None:
        """The next run there is to walk, claimed for `claimed_by` for `lease`,
        or `None` where there is none."""
        ...

    def renew(self, held: Run, lease: timedelta, /) -> bool:
        """Whether the run is still the claim's, its lease renewed if so."""
        ...

    def finish(self, held: Run, /) -> bool:
        """Settles the run as walked to its end, where the claim still holds it."""
        ...

    def record_the_failure(self, held: Run, reason: str, /) -> bool:
        """Keeps why the run's walk failed, the run still being worked, where the
        claim still holds it - so that no later claim walks it."""
        ...

    def fail(self, held: Run, reason: str, /) -> bool:
        """Settles the run as failed, for `reason`, where the claim still holds it."""
        ...

    def try_again_later(self, held: Run, wait: timedelta, /, *,
                        though_withdrawn: bool) -> bool:
        """Puts the run back to be taken again after `wait`, where the claim
        still holds it - or at once where its incident is withdrawn, unless
        `though_withdrawn`."""
        ...

    def wait_before_settling(self, held: Run, wait: timedelta, /) -> bool:
        """Puts a run whose work is done back in line until `wait` is over, where the
        claim still holds it: neither one of its tries, nor a claim taken back. A failure
        kept on it stays."""
        ...

    def hand_back(self, held: Run, /) -> bool:
        """Puts the run back in line, to be taken at once, where the claim still
        holds it and no change is being made for it."""
        ...

    def hold_for_a_change(self, held: Fence, /) -> AbstractContextManager[bool]:
        """Holds the run while a change is made for it, saying whether the claim
        still holds it."""
        ...

    def escalate_unless_ended(self, incident_id: str, /, *, at: datetime) -> bool:
        """Moves an incident whose walk stopped without finishing to escalated,
        unless it already ended."""
        ...

    def settle_claims(self, incident_id: str, /) -> None:
        """Settles every claim the incident's walk left open."""
        ...

    def hold_intake_off(self, incident_id: str, /) -> None:
        """Keeps any alert on the incident's service from being taken in until this unit
        of work ends. Asked before anything of a settling is written."""
        ...

    def settle_joined_alerts(self,
                             incident_id: str,
                             answers: Sequence[RuleAnswer],
                             /,
                             *,
                             unasked_because: str | None,
                             a_newer_argus_may_come: bool) -> list[JoinedAlertSettled]:
        """Settles the alerts of other rules that joined the incident, by what their
        rules `answers`: what became of each is said on the account and answered, and one
        that goes on is taken up by an incident of its own or by another going on for the
        service. Raises `NewerShape` for one a newer Argus wrote, where
        `a_newer_argus_may_come` for the run (`incident_record.joined_alerts`)."""
        ...

    def no_longer_open(self, incident_id: str, at: datetime, /, *,
                       which: NoLongerOpen) -> None:
        """Closes on their subjects the incident's changes that `which` names."""
        ...


class _OnAConnection:
    """The queue, on a connection somebody else holds and commits."""

    def __init__(self, work: UnitOfWork) -> None:
        self._work = work
        self._conn = driver_of(work)

    def claim(self, claimed_by: str, lease: timedelta, /) -> Run | None:
        return runs.claim(self._conn, claimed_by, lease)

    def renew(self, held: Run, lease: timedelta, /) -> bool:
        return runs.renew(self._conn, held, lease)

    def finish(self, held: Run, /) -> bool:
        return runs.finish(self._conn, held)

    def record_the_failure(self, held: Run, reason: str, /) -> bool:
        return runs.record_the_failure(self._conn, held, reason)

    def fail(self, held: Run, reason: str, /) -> bool:
        return runs.fail(self._conn, held, reason)

    def try_again_later(self, held: Run, wait: timedelta, /, *,
                        though_withdrawn: bool) -> bool:
        return runs.try_again_later(self._conn, held, wait, though_withdrawn=though_withdrawn)

    def wait_before_settling(self, held: Run, wait: timedelta, /) -> bool:
        return runs.wait_before_settling(self._conn, held, wait)

    def hand_back(self, held: Run, /) -> bool:
        return runs.hand_back(self._conn, held)

    @contextmanager
    def hold_for_a_change(self, held: Fence, /) -> Iterator[bool]:
        with runs.hold_for_a_change(self._conn, held) as holds:
            yield holds

    def escalate_unless_ended(self, incident_id: str, /, *, at: datetime) -> bool:
        return incidents.escalate_unless_ended(self._conn, incident_id, at=at)

    def settle_claims(self, incident_id: str, /) -> None:
        taken_actions.settle_claims(self._conn, incident_id)

    def hold_intake_off(self, incident_id: str, /) -> None:
        incidents.hold_intake_off(self._conn, incident_id)

    def settle_joined_alerts(self,
                             incident_id: str,
                             answers: Sequence[RuleAnswer],
                             /,
                             *,
                             unasked_because: str | None,
                             a_newer_argus_may_come: bool) -> list[JoinedAlertSettled]:
        return joined_alerts.settle(self._work, incident_id, answers,
                                    unasked_because=unasked_because,
                                    a_newer_argus_may_come=a_newer_argus_may_come)

    def no_longer_open(self, incident_id: str, at: datetime, /, *,
                       which: NoLongerOpen) -> None:
        taken_actions.no_longer_open(self._conn, incident_id, at, which=which)


def run_queue_on(work: UnitOfWork) -> RunQueue:
    """The queue, on `work`, which the caller holds and commits - and whose
    fence every write made through it carries."""
    return _OnAConnection(work)
