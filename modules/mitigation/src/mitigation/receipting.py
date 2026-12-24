"""A receipt for every call the Mitigator makes (spec §4 principle 6).

Every call out of the process is written to the replay log, with what was asked
and what came back, so an incident can be examined later without reaching the
estate again. The Mitigator's calls are the ones a later reader most needs: the
writes that changed production and the ones that put it back, the plans each
was written from, the reads a resumed walk asks of the estate, and the reads
the verification wait judged the change on.

Kept around the ports the calls are made through rather than at each place that
makes one: a port is bound once for the process, and an incident is known only
when an action is taken for it - so whoever takes it receipts the port it was
handed, under the incident it is taking it for. The receipt itself is
`core.replay.receipted`'s, one place every call passes through.

Each call of a port is one call to a tier, filed under the tier's own name for
it, and its arguments under the names the tier asks them by. For a kind of
change both are read off the kind's row (`mitigation_contract.ChangeKind`), which
is where the tier's client reads them too, so a receipt names the tool that was
asked. A call that raised files nothing: nothing came back.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Final

from core.replay import Replay, receipted
from mitigation_contract import (
    FLAG_CHANGES,
    CacheEntriesDiscarded,
    ChangeFound,
    ChangeKind,
    FlagUndo,
    Made,
    NotMade,
    Planned,
    PlatformChangeKind,
    PlatformUndo,
    PutBack,
    RestartedService,
    UndoDescriptor,
)
from pydantic import BaseModel

from mitigation.tools import PerformingWrites, PlansAndMakes, PuttingBack

__all__ = [
    "ALERT_RULE_TOOL",
    "FLAG_CHANGED_BY_OTHERS_TOOL",
    "METRICS_SUMMARY_TOOL",
    "ROLLOUT_PROGRESS_TOOL",
    "RULE_ARGUMENT",
    "SERVICE_ARGUMENT",
    "receipted_putting_back",
    "receipted_writes"
]

# The write tier's names for the calls that belong to no kind's row: the two
# writes that leave nothing to put back, and the check that guards a flag's
# put-back.
_RESTART_SERVICE_TOOL: Final = "restart_service"
_DISCARD_CACHE_ENTRIES_TOOL: Final = "discard_cache_entries"
FLAG_CHANGED_BY_OTHERS_TOOL: Final = "was_flag_changed_by_others_since"

# The read tier's names for the reads the verification wait judges a change on.
METRICS_SUMMARY_TOOL: Final = "get_metrics_summary"
ALERT_RULE_TOOL: Final = "get_alert_rule"
ROLLOUT_PROGRESS_TOOL: Final = "get_rollout_progress"

# The names the tiers ask by, but for what a plan and a write are asked with,
# which the kind's row says.
_PLANNED_ARGUMENT: Final = "planned"
SERVICE_ARGUMENT: Final = "service"
_KEYS_ARGUMENT: Final = "keys"
_FLAG_ARGUMENT: Final = "flag"
_DESCRIPTOR_ARGUMENT: Final = "descriptor"
_SINCE_ARGUMENT: Final = "since"
RULE_ARGUMENT: Final = "rule"


def receipted_writes(writes: PerformingWrites, replay: Replay) -> PerformingWrites:
    """`writes`, every call keeping a receipt in `replay` for each answer it
    returns.

    Every call: one the port gains and `_ReceiptedWrites` does not is a type
    error at the line below, rather than a call the log never hears of.
    """
    return _ReceiptedWrites(writes, replay)


def receipted_putting_back(putting_back: PuttingBack, replay: Replay) -> PuttingBack:
    """`putting_back`, every call keeping a receipt in `replay` for each answer
    it returns - every one, as `receipted_writes` has it."""
    return _ReceiptedPuttingBack(putting_back, replay)


def _filed[T](replay: Replay, tool: str, asked: Mapping[str, object], call: Callable[[], T]) -> T:
    """`call`'s answer, filed under the tier's `tool` with what it was asked.

    A call through a kind's row is made with the row first and one value after
    it, where the tier is asked by the names in `asked` - so what is filed is
    handed over apart from the call that is made.
    """
    def under_its_own_names(**_: object) -> T:
        return call()

    return receipted(replay, tool, under_its_own_names)(**asked)


class _ReceiptedPlansAndMakes[Port: PlansAndMakes]:
    """The two calls both ports have, each keeping its receipt."""

    def __init__(self, port: Port, replay: Replay) -> None:
        self._port = port
        self._replay = replay

    def plan[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], asked: Asked, /
    ) -> Planned[Record]:
        return _filed(self._replay, its.plan.name, its.to_plan(asked),
                      lambda: self._port.plan(its, asked))

    def make[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], planned: Planned[Record], /
    ) -> Record:
        return _filed(self._replay, its.make.name, its.to_make(planned),
                      lambda: self._port.make(its, planned))


class _ReceiptedWrites(_ReceiptedPlansAndMakes[PerformingWrites]):
    """`PerformingWrites`, every call of it keeping its receipt."""

    def was_made[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], planned: Planned[Record], /
    ) -> Made[Record] | NotMade[Record]:
        return _filed(self._replay, its.was_made.name, {_PLANNED_ARGUMENT: planned},
                      lambda: self._port.was_made(its, planned))

    def still_argus_s[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
        self, its: PlatformChangeKind[Asked, Record, Answer], record: Record, /
    ) -> ChangeFound:
        return _filed(self._replay, its.still_argus_s.name, {_DESCRIPTOR_ARGUMENT: record},
                      lambda: self._port.still_argus_s(its, record))

    def flag_still_argus_s(self, planned: Planned[FlagUndo], descriptor: FlagUndo, /
                           ) -> ChangeFound:
        return receipted(self._replay, FLAG_CHANGES.still_argus_s.name,
                         self._port.flag_still_argus_s, _PLANNED_ARGUMENT,
                         _DESCRIPTOR_ARGUMENT)(planned, descriptor)

    def restart_service(self, service: str, /) -> RestartedService:
        return receipted(self._replay, _RESTART_SERVICE_TOOL, self._port.restart_service,
                         SERVICE_ARGUMENT)(service)

    def discard_cache_entries(self, keys: Sequence[str], /) -> CacheEntriesDiscarded:
        return receipted(self._replay, _DISCARD_CACHE_ENTRIES_TOOL,
                         self._port.discard_cache_entries, _KEYS_ARGUMENT)(keys)


class _ReceiptedPuttingBack(_ReceiptedPlansAndMakes[PuttingBack]):
    """`PuttingBack`, every call of it keeping its receipt."""

    def put_back[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
        self, its: PlatformChangeKind[Asked, Record, Answer], record: Record, /
    ) -> Answer:
        return _filed(self._replay, its.put_back.name, {_DESCRIPTOR_ARGUMENT: record},
                      lambda: self._port.put_back(its, record))

    def was_flag_changed_by_others_since(self, flag: str, since: datetime, /) -> bool | None:
        return receipted(self._replay, FLAG_CHANGED_BY_OTHERS_TOOL,
                         self._port.was_flag_changed_by_others_since, _FLAG_ARGUMENT,
                         _SINCE_ARGUMENT)(flag, since)
