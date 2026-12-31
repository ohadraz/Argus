"""The kinds of change that leave something to put back, one row each.

These are the kinds of action that leave one: a flag set, a deployment rolled
back, a deployment scaled out, an autoscaler's floor raised, and pods held to
one card. Each is asked the same questions - what it would be, make it as
planned, whether a claim's was made, whether one made is still as Argus left it,
and put it back - and this table says what differs: what the change is asked
for with, which record puts it back, and through which of the write tier's tools
each question is asked. A restart and a discard leave nothing to put back, and
have no row.

A row is handed over with each question, and its type is what holds the question
together: a plan asked for through a scale-out's row is a plan of a scale-out's
record, and a type checker refuses that plan handed to another kind's write.

The tools' names are here because two processes have to say the same ones, the
client that asks and the server that answers, and neither may import the other.
They are a table in code and never a word on a stored record: `FlagUndo.kind` says why.

**Being in the table admits nothing.** Which kinds Argus may take on its own is
the set written by hand in `mitigation.autonomy`, and a row here is no argument
for a place in it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, fields
from datetime import timedelta
from typing import Any, Final, Protocol, get_args, override

from pydantic import BaseModel, ConfigDict

from mitigation_contract.action import (
    AcceleratorPinRestored,
    ActionKind,
    ActionType,
    AutoscalingRestored,
    CapacityRestored,
    DeploymentRestored,
    Leaves,
    PinAutoscaler,
    PinToAccelerator,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    the_kind,
)
from mitigation_contract.named_service import KEPT_UNDER_ITS_KEY, TheService
from mitigation_contract.planned import Planned
from mitigation_contract.undo_descriptor import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    DeploymentRollbackUndo,
    FlagUndo,
    PlatformUndo,
    ReplicaUndo,
    UndoDescriptor,
)

# The longest the write tier spends on one change, whatever platform makes it. A
# restart, the slowest there is, ends by it (`write_mcp_server.restarting`). A client
# waits longer than this for its answer (`A_CHANGE_IS_WAITED_FOR`), and the database
# holds the change's run for longer still (`write_mcp_server.fencing`): each is worked
# out from it, so that the three keep that order.
A_CHANGE_TAKES_AT_MOST: Final = timedelta(minutes=11)

# How long a client waits for a change's answer before it takes the call to be lost,
# unless its process is told another. The minute over what a change may take is for the
# question the platform is being asked when a restart's time is up, and for what comes
# before it: up to five seconds at each of the tier's database's addresses to reach it,
# and five more for the run to be free.
A_CHANGE_IS_WAITED_FOR: Final = A_CHANGE_TAKES_AT_MOST + timedelta(minutes=1)

# The names the write tier's tools ask for a plan and for a change's record by, on both
# ends of the wire. What a plan is asked with is named by the fields of the value it is
# asked for with.
PLANNED_ARGUMENT: Final = "planned"
DESCRIPTOR_ARGUMENT: Final = "descriptor"

# And the state a flag's write is asked for beside its plan.
_ENABLED: Final = "enabled"


class OnAService(BaseModel):
    """A change asked for by the service it is to be made to, and nothing else.

    Everything more such a change needs - the revision to return to, the count
    or the floor to ask for - is worked out by the write tier from the platform
    as it stands, so a caller has nothing else to say.

    Each of these values is what crosses the wire, and the plan's tool names its
    arguments by the keys the value is written under. So a field renamed is an
    argument renamed, unless it keeps its key, as the service does
    (`named_service`).
    """

    model_config = ConfigDict(**KEPT_UNDER_ITS_KEY, frozen=True)

    service: TheService


class OnAServicesCard(BaseModel):
    """A change asked for by the service and the accelerator card its pods are to be
    held to.

    The card is the caller's to say, because it is read off where the pods ran
    before the incident and the platform holds no history of that.
    """

    model_config = ConfigDict(**KEPT_UNDER_ITS_KEY, frozen=True)

    service: TheService
    accelerator: str


class OnAFlag(BaseModel):
    """A change asked for by the flag and the state to leave it in.

    A put-back is asked for with the same value as the change was, the state
    reversed. That is why what is asked for is a value of its own and not the
    action: a put-back has only the record of the change, and no action was
    proposed for it.
    """

    model_config = ConfigDict(frozen=True)

    flag: str
    # Whose flag it is, or `None` where the change being put back was recorded
    # before that was.
    service: str | None = None
    enabled: bool


@dataclass(frozen=True)
class ReadTool:
    """One of the write tier's tools that changes nothing, by its name.

    Asked holding no run: a walk plans before it claims, and a stale walk that
    asks what became of a change gets nothing wrong.
    """

    name: str


@dataclass(frozen=True, kw_only=True)
class ChangeTool:
    """One of the write tier's tools that changes the world, by its name.

    Being one of these is what says the tool is fenced: it is made only for the
    claim that still holds its run. `marked` is whether every write it makes
    also carries the mark of the action it is for, as each write to the
    deployment platform does and a flag's does not, its provider recording who
    made a change in its own way. It has no default, because a row that forgot
    it would register a write nobody could tell from a person's.
    """

    name: str
    marked: bool


class PutBack(Protocol):
    """What every put-back of a change to the deployment platform answers.

    Such a change is two: the kind's own, and the platform's reconciliation of
    the application, suspended first so that it could stand. The answers stay
    one type per kind, since a revision put back and a count put back are not
    the same claim, and each keeps its own first field's name on the wire. This
    is what a reader who does not care which kind it was may ask of any of them.
    """

    @property
    def its_own_half_put_back(self) -> bool:
        """Whether the half that is the kind's own is back: the revision, the
        count, the floor or the card."""
        ...

    @property
    def reconciliation_put_back(self) -> bool:
        """Whether the platform reconciles the application as Argus found it."""
        ...

    @property
    def left_because(self) -> str | None:
        """What was found in place of Argus's change where it was left as somebody
        else set it, or `None` where it was Argus's to put back."""
        ...

    @property
    def reconciliation_still_suspended(self) -> bool:
        """Whether, in a change left so, what Argus suspended is suspended still."""
        ...


@dataclass(frozen=True, kw_only=True)
class ChangeKind[Asked: BaseModel, Record: UndoDescriptor]:
    """One kind of change that leaves something to put back: what it is asked for
    with, what it records, and the tools it is asked through.

    `action` is the kind of action that makes it, `asked` the value its plan is
    asked for with, and `record` the undo descriptor its plan carries, its write
    answers with and its put-back is handed.

    `plan` works the change out and dates it. `make` makes it as planned.
    `was_made` says whether a claim's change was made, and `still_argus_s`
    whether one made is still as Argus left it.

    No tool that puts a change back, because not every kind has one: a flag's
    put-back is a change of its own, planned and made as the first was.
    """

    action: type[ActionKind]
    asked: type[Asked]
    record: type[Record]
    plan: ReadTool
    make: ChangeTool
    was_made: ReadTool
    still_argus_s: ReadTool

    def to_plan(self, asked: Asked) -> dict[str, object]:
        """What the plan's tool is asked with, by its own names for it.

        A method here rather than a dump at each caller for more than the one
        spelling. Taking the value is what ties a row to the one it is asked
        for with: a row that only held its `type` would pass, to a type checker,
        for a row asked for with any model at all, and a pin to a card planned
        with no card would be found out by the tier, during an incident.
        """
        return asked.model_dump()

    def to_make(self, planned: Planned[Record]) -> dict[str, object]:
        """What the write's tool is asked with, by its own names for it: the plan,
        whole, since it is what the write compares the estate with."""
        return {PLANNED_ARGUMENT: planned}


@dataclass(frozen=True, kw_only=True)
class FlagChangeKind(ChangeKind[OnAFlag, FlagUndo]):
    """A flag's change, whose write is told the state to set beside the plan.

    A kind of its own so that no other has to take that argument and ignore it.
    """

    @override
    def to_make(self, planned: Planned[FlagUndo]) -> dict[str, object]:
        """The plan and the state to set, which is always the reverse of the one
        the plan found: a flag already as asked is refused when it is planned."""
        return {**super().to_make(planned), _ENABLED: not planned.descriptor.was_enabled}


@dataclass(frozen=True, kw_only=True)
class PlatformChangeKind[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
    ChangeKind[Asked, Record]
):
    """A change to the deployment platform, which one tool puts back.

    `put_back` is that tool and `answer` what it answers with. Both are here and
    not on every kind, so that a flag handed to whatever puts one of these back
    is a type error and not a tool that does not exist.
    """

    put_back: ChangeTool
    answer: type[Answer]


FLAG_CHANGES: Final = FlagChangeKind(
    action=RevertFeatureFlag,
    asked=OnAFlag,
    record=FlagUndo,
    plan=ReadTool("plan_flag"),
    make=ChangeTool(name="set_feature_flag", marked=False),
    was_made=ReadTool("whether_flag_was_made"),
    still_argus_s=ReadTool("flag_still_argus_s")
)

ROLLBACKS: Final = PlatformChangeKind(
    action=RollBackDeployment,
    asked=OnAService,
    record=DeploymentRollbackUndo,
    answer=DeploymentRestored,
    plan=ReadTool("plan_rollback"),
    make=ChangeTool(name="roll_back_deployment", marked=True),
    was_made=ReadTool("whether_rollback_was_made"),
    still_argus_s=ReadTool("rollback_still_argus_s"),
    put_back=ChangeTool(name="restore_deployment", marked=True)
)

SCALE_OUTS: Final = PlatformChangeKind(
    action=ScaleOut,
    asked=OnAService,
    record=ReplicaUndo,
    answer=CapacityRestored,
    plan=ReadTool("plan_scale_out"),
    make=ChangeTool(name="scale_out", marked=True),
    was_made=ReadTool("whether_scale_out_was_made"),
    still_argus_s=ReadTool("scale_out_still_argus_s"),
    put_back=ChangeTool(name="restore_replica_count", marked=True)
)

AUTOSCALER_PINS: Final = PlatformChangeKind(
    action=PinAutoscaler,
    asked=OnAService,
    record=AutoscalerUndo,
    answer=AutoscalingRestored,
    plan=ReadTool("plan_autoscaler_pin"),
    make=ChangeTool(name="pin_autoscaler", marked=True),
    was_made=ReadTool("whether_autoscaler_pin_was_made"),
    still_argus_s=ReadTool("autoscaler_pin_still_argus_s"),
    put_back=ChangeTool(name="restore_autoscaler_floor", marked=True)
)

ACCELERATOR_PINS: Final = PlatformChangeKind(
    action=PinToAccelerator,
    asked=OnAServicesCard,
    record=AcceleratorPinUndo,
    answer=AcceleratorPinRestored,
    plan=ReadTool("plan_accelerator_pin"),
    make=ChangeTool(name="pin_to_accelerator", marked=True),
    was_made=ReadTool("whether_accelerator_pin_was_made"),
    still_argus_s=ReadTool("accelerator_pin_still_argus_s"),
    put_back=ChangeTool(name="restore_accelerator_pin", marked=True)
)

# Every row, for whoever asks something of all of them. `Any`, because no one
# type says that each row's value, record and answer belong together: a caller
# asking about one kind names its row and keeps the types.
THE_CHANGE_KINDS: Final[tuple[ChangeKind[Any, Any], ...]] = (
    FLAG_CHANGES, ROLLBACKS, SCALE_OUTS, AUTOSCALER_PINS, ACCELERATOR_PINS
)


def the_tools_of(kind: ChangeKind[Any, Any]) -> list[ReadTool | ChangeTool]:
    """Every tool `kind` is asked through, read off the row's own fields, so that
    a tool a kind of row gains is among them without anybody adding it."""
    return [value for value in (getattr(kind, field.name) for field in fields(kind))
            if isinstance(value, ReadTool | ChangeTool)]


def refuse_a_table_that_differs(table: Iterable[ChangeKind[Any, Any]]) -> None:
    """Raises where `table` is not one row for each kind of action that leaves
    something to put back and one for each record that puts a change back, or
    names one tool twice.

    The kinds of action say what they leave, the union of records says what puts
    a change back, and the table is a third declaration of the same kinds. A kind
    in the first two and not here would be one with no tool to ask through, found
    out as an incident acts. So this module refuses to import where they differ,
    as `action` does over its own two.
    """
    rows = list(table)

    leaving = [kind.__name__ for kind in map(the_kind, get_args(ActionType.__value__))
               if kind.leaves is Leaves.SOMETHING_TO_PUT_BACK]
    made = [row.action.__name__ for row in rows]
    if sorted(made) != sorted(leaving):
        raise TypeError(
            f"the actions with a row {sorted(made)} and the kinds that leave something to "
            f"put back {sorted(leaving)} differ"
        )

    putting_back = [record.__name__ for record in get_args(get_args(UndoDescriptor.__value__)[0])]
    recorded = [row.record.__name__ for row in rows]
    if sorted(recorded) != sorted(putting_back):
        raise TypeError(
            f"the records with a row {sorted(recorded)} and the members of UndoDescriptor "
            f"{sorted(putting_back)} differ"
        )

    named = Counter(tool.name for row in rows for tool in the_tools_of(row))
    twice = sorted(name for name, times in named.items() if times > 1)
    if twice:
        raise TypeError(f"the table names these tools twice: {twice}")


refuse_a_table_that_differs(THE_CHANGE_KINDS)
