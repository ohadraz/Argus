"""The flag provider's port, answered from memory.

Built from a `ProviderState` and changed by every write, so a write is read back
as the provider would read it back. Everything it says is what the port
promises and the port's suite pins over both its adapters - so what Unleash does
that the port does not promise, it does not do either: it says every moment it
answers with to the second, as Unleash's `Date` header does, and tells Argus's
own changes from anybody's as the Unleash adapter does.

Two things held apart, as the port holds them apart: what the provider holds,
which `state_of` reads, and what evaluates, which only the suite asks. A write
changes the first at once and, unless the seed says evaluation never follows,
the second with it - so the wait the Unleash adapter makes for evaluation to
agree is over before it starts.

Where the seed says whose each flag is, a service is answered about its own flags
and no other, and one the seed never names is refused rather than answered with
none, as the Unleash adapter refuses one no project is declared for.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from evidence_contract import FlagChange, RecordedFlagChange
from flag_provider import FlagProviderUnavailable, FlagWriteFailed
from mitigation_contract import FlagState, FlagUndo

from flag_provider_double.state import ProviderState, RecordedToggle


class InMemoryFlagProvider:
    """A feature-flag provider held in memory.

    `argus_actor` is the name Argus is configured to recognise as its own -
    empty or `None` where none is, and then no change is told as Argus's or
    anybody else's, and whether anybody else changed a flag is not answered.
    `clock` is the provider's own: what every change is recorded at and every
    read and write is dated by. `unreachable` builds a provider nothing reaches,
    every call to which fails as never having been sent.
    """

    def __init__(self,
                 state: ProviderState,
                 *,
                 argus_actor: str | None,
                 clock: Callable[[], datetime],
                 unreachable: bool = False) -> None:
        self._environment = state.environment
        self._held = dict(state.flags)
        self._evaluating = dict(state.flags)
        self._history = list(state.history)
        self._signed_in_as = state.signed_in_as
        self._evaluation_follows = state.evaluation_follows
        self._whose = dict(state.whose)
        self._argus_actor = argus_actor
        self._clock = clock
        self._unreachable = unreachable

    def evaluating(self) -> list[str]:
        """The flags the service would be told are on, in the order they are held -
        no question of the port's, but what a suite sees a write reach."""
        return [flag for flag, on in self._evaluating.items() if on]

    def state_of(self, service: str | None, flag: str, /) -> FlagState:
        """Refused as unavailable for a flag the provider does not hold for
        `service`, as the Unleash adapter refuses one the provider answers 404
        for."""
        self._reached()

        if not self._holds(service, flag):
            raise FlagProviderUnavailable(f"the provider holds no flag [{flag}]")

        return FlagState(enabled=self._held[flag], read_at=self._now())

    def set(self, service: str | None, flag: str, /, *, enabled: bool) -> FlagUndo:
        """Recorded only where the flag moved: the provider stores a change of
        a flag's state and nothing for a write that left it as it was."""
        try:
            self._reached()
            held = self._holds(service, flag)
        except FlagProviderUnavailable as failure:
            raise FlagWriteFailed(str(failure), known_not_applied=True,
                                  left_behind=None) from failure

        if not held:
            raise FlagWriteFailed(f"the provider holds no flag [{flag}]", known_not_applied=True,
                                  left_behind=None)

        if self._held[flag] != enabled:
            self._held[flag] = enabled
            self._history.append(RecordedToggle(flag=flag,
                                                enabled=enabled,
                                                occurred_at=self._clock(),
                                                actor=self._signed_in_as))

        undo = FlagUndo(flag=flag,
                        service=service,
                        was_enabled=not enabled,
                        environment=self._environment,
                        written_at=self._now())

        if self._evaluation_follows:
            self._evaluating[flag] = enabled

        if self._evaluating[flag] != enabled:
            raise FlagWriteFailed(f"flag [{flag}] was taken but does not evaluate as set",
                                  left_behind=undo)

        return undo

    def changes_since(self,
                      service: str | None,
                      since: datetime, /) -> list[RecordedFlagChange]:
        self._reached()
        self._known(service)

        return [
            FlagChange(flag=toggle.flag,
                       enabled=toggle.enabled,
                       occurred_at=toggle.occurred_at,
                       actor=toggle.actor,
                       made_by_argus=self._was_argus(toggle.actor))
            for toggle in self._history
            if toggle.occurred_at >= since and self._is_of(service, toggle.flag)
        ]

    def others_changed_since(self,
                             service: str | None,
                             flag: str,
                             since: datetime, /) -> bool | None:
        """`None` where nobody can say, as the Unleash adapter says it: no name
        is configured as Argus's, or the history could not be read."""
        if not self._argus_actor:
            return None

        try:
            changes = self.changes_since(service, since)
        except FlagProviderUnavailable:
            return None

        return any(change.made_by_argus is False for change in changes if change.flag == flag)

    def _reached(self) -> None:
        if self._unreachable:
            raise FlagProviderUnavailable("the provider is not reachable")

    def _known(self, service: str | None) -> None:
        if self._whose and service is not None and service not in self._whose.values():
            raise FlagProviderUnavailable(f"no flags are said to be [{service}]'s")

    def _holds(self, service: str | None, flag: str) -> bool:
        self._known(service)

        return flag in self._held and self._is_of(service, flag)

    def _is_of(self, service: str | None, flag: str) -> bool:
        """Whether `flag` is one that is asked about for `service`: every flag
        where the seed says whose none of them is."""
        return not self._whose or self._whose.get(flag) == service

    def _was_argus(self, actor: str) -> bool | None:
        """As the Unleash adapter tells it: without regard to case, and `None`
        where no name is configured."""
        if not self._argus_actor:
            return None

        return actor.casefold() == self._argus_actor.casefold()

    def _now(self) -> datetime:
        """The provider's clock, to the second, as its `Date` header says it."""
        return self._clock().astimezone(UTC).replace(microsecond=0)
