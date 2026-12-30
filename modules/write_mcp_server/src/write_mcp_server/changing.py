"""Registering a platform change's five tools from its row of the table and the
port's member that makes it.

Every kind of change to the deployment platform that leaves something to put back is
asked the same five questions through tools of its own. What differs between them is
said twice already - by the kind's row in `mitigation_contract`, which names the tools
and what each takes and answers, and by the platform's port, whose member for the kind
makes the change - so nothing of a kind is said here but the words a call naming no
claim is refused in. The name on a tool is found by the row that says it.

What is the same of every kind is said here, once:

- **A plan is a read.** It works the change out from the platform as it stands,
  dates it by the platform's own clock and changes nothing, so it is asked holding
  no run. It is asked only with what the caller holds and the tier cannot work out.
- **A write is handed the plan back whole**, under the mark of the action it is
  for, and nothing it could work out again: the plan is what the claim recorded,
  and a write that re-derived it would compare the estate with something nobody
  wrote down.
- **Whether a claim's change was made, and whether one made still stands**, are the
  reads a walk resumed after its worker died asks before it goes on. Where whose a
  change is, is told by the mark it carries, the claim is the whole of the
  question: a call naming none is answered without asking the platform. Whether a
  rollback was made is asked under the claim as well, though the platform records
  whose it is: its compare reads the sync switch by the claim's mark.
- **A put-back is two halves**, the kind's own and the platform's reconciliation of
  the application, and answers with which it managed rather than raising: a
  restore can half-succeed, and somebody has to be able to say which half is still
  changed. A deployment put back while the platform is still not reconciling it
  looks correct from every angle a reader has, and silently receives nothing
  anybody ships to it.

A tool made here is spelled as one written by hand would be: its name, its
description, and the real types of what it takes and answers. The SDK reads all
three off the function. Two functions left with one name would not be refused by
it - the second is dropped with a warning - which is one reason
`refuse_a_table_not_served` asks, once every tool is registered, that each change
the table names is there.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from inspect import Parameter, Signature
from typing import Any, Final

from deployment_platform import Mark, PlatformChange, ToldByItsMark, ToldByTheAccount
from mcp.server.mcpserver import Context
from mitigation_contract import (
    THE_CHANGE_KINDS,
    ChangeFound,
    ChangeRefused,
    ChangeTool,
    Made,
    NotMade,
    Planned,
    PlatformChangeKind,
    PlatformUndo,
    PutBack,
    the_tools_of,
)
from pydantic import BaseModel

from write_mcp_server import marking
from write_mcp_server.fencing import FencedMCPServer
from write_mcp_server.refusing import no_claim_to_compare_with

type _Call = Context[Any, Any]

# The names a tool takes a plan and a record by, and the one the SDK hands the
# call itself in by, which it leaves out of what the tool declares.
_PLANNED: Final = "planned"
_DESCRIPTOR: Final = "descriptor"
_CTX: Final = "ctx"

# What a tool's description says a change is made to, where a refusal names the
# service itself.
_A_SERVICE: Final = "a service"


def serve_a_change_told_by_its_mark[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
    mcp: FencedMCPServer,
    its: PlatformChangeKind[Asked, Record, Answer],
    changes: ToldByItsMark[Asked, Record, Answer],
    *,
    the_change: str
) -> None:
    """Registers the five tools of a change whose own object carries Argus's mark,
    so that whether one still stands is asked under the claim the call names.

    `the_change` says the change of whatever it is made to, which stands where the
    braces are: `"the scale-out of {}"`.
    """
    _serve_all_but_the_check(mcp, its, changes, the_change=the_change)

    def still_argus_s(descriptor: Record, ctx: _Call) -> ChangeFound:
        action_id = _the_action_of(ctx)

        if action_id is None:
            return ChangeFound(
                still_argus_s=None,
                found=no_claim_to_compare_with(_said_of(descriptor, the_change)).words
            )

        return changes.still_argus_s(descriptor, action_id)

    mcp.tool()(_spelled(
        still_argus_s,
        its.still_argus_s.name,
        f"Answers whether {the_change.format(_A_SERVICE)} that Argus made is still as "
        f"Argus left it, under the claim the call names. A read, asked holding no run, and "
        f"answered that nobody can say, without asking the platform, where the call names "
        f"no claim.",
        takes={_DESCRIPTOR: its.record, _CTX: Context[Any, Any]},
        answers=ChangeFound
    ))


def serve_a_change_told_by_the_account[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
    mcp: FencedMCPServer,
    its: PlatformChangeKind[Asked, Record, Answer],
    changes: ToldByTheAccount[Asked, Record, Answer],
    *,
    the_change: str
) -> None:
    """Registers the five tools of a change the platform records by the account
    that made it, so that whether one still stands is asked with no claim.

    `the_change` is as `serve_a_change_told_by_its_mark` takes it.
    """
    _serve_all_but_the_check(mcp, its, changes, the_change=the_change)

    def still_argus_s(descriptor: Record) -> ChangeFound:
        return changes.still_argus_s(descriptor)

    mcp.tool()(_spelled(
        still_argus_s,
        its.still_argus_s.name,
        f"Answers whether {the_change.format(_A_SERVICE)} that Argus made is still as "
        f"Argus left it, against the account Argus signs in as. A read, asked holding no "
        f"run.",
        takes={_DESCRIPTOR: its.record},
        answers=ChangeFound
    ))


def refuse_a_table_not_served(mcp: FencedMCPServer) -> None:
    """Raises where a change the table names is not registered on `mcp` as one, or
    is marked otherwise than its row says.

    Asked as the server is built, so that a kind nobody registered is a tier that
    does not start and never a tool found missing during an incident.
    """
    otherwise = [
        tool.name for kind in THE_CHANGE_KINDS for tool in the_tools_of(kind)
        if isinstance(tool, ChangeTool)
        and (tool.name not in mcp.changes or tool.marked != (tool.name in mcp.marked))
    ]

    if otherwise:
        raise TypeError(
            f"the write tier does not serve these changes as the table says: {otherwise}"
        )


def _serve_all_but_the_check[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
    mcp: FencedMCPServer,
    its: PlatformChangeKind[Asked, Record, Answer],
    changes: PlatformChange[Asked, Record, Answer],
    *,
    the_change: str
) -> None:
    """Registers the four tools every platform change is asked through alike: its
    plan, the write, whether a claim's was made, and the put-back."""
    said = the_change.format(_A_SERVICE)
    # Built from the row as the server is, which mypy cannot follow: `Any` where
    # the types are handed to the SDK, and the functions below keep them.
    a_plan: Any = Planned.__class_getitem__(its.record)
    whether_made: Any = (Made.__class_getitem__(its.record)
                         | NotMade.__class_getitem__(its.record))

    def plan(**asked: object) -> Planned[Record]:
        return changes.plan(its.asked.model_validate(asked))

    def make(planned: Planned[Record], ctx: _Call) -> Record:
        return changes.make(planned, _the_mark_of(ctx))

    def was_made(planned: Planned[Record], ctx: _Call) -> Made[Record] | NotMade[Record]:
        action_id = _the_action_of(ctx)

        if action_id is None:
            raise ChangeRefused(no_claim_to_compare_with(
                _said_of(planned.descriptor, the_change)
            ))

        return changes.was_made(planned, action_id)

    def put_back(descriptor: Record, ctx: _Call) -> Answer:
        return changes.put_back(descriptor, _the_mark_of(ctx))

    mcp.tool()(_spelled(
        plan,
        its.plan.name,
        f"Plans {said}, worked out from the deployment platform as it stands and dated by "
        f"the platform's own clock. A read, asked holding no run, and changes nothing.",
        # By the key each is written under, which the caller asks with (`to_plan`).
        takes={field.serialization_alias or name: field.annotation
               for name, field in its.asked.model_fields.items()},
        answers=a_plan
    ))
    mcp.change(marked=its.make.marked)(_spelled(
        make,
        its.make.name,
        f"Makes {said} as its plan said, and answers with the record that puts it back. A "
        f"generic mitigation (§13), which mitigates without resolving: the repository still "
        f"declares what the change moved away from. Answered as made, writing nothing, where "
        f"this action's own change already landed, and refused as changed since where "
        f"somebody else changed the same thing after the plan.",
        takes={_PLANNED: a_plan, _CTX: Context[Any, Any]},
        answers=its.record
    ))
    mcp.tool()(_spelled(
        was_made,
        its.was_made.name,
        f"Answers whether {said} that a claim planned was made, under the claim the call "
        f"names: made, with when the platform says it was; not made where nothing landed, "
        f"carrying the plan where the claim's suspension of the sync stands; refused as "
        f"`{its.make.name}` refuses it where it would. A read, asked holding no run, and "
        f"refused without asking the platform where the call names no claim.",
        takes={_PLANNED: a_plan, _CTX: Context[Any, Any]},
        answers=whether_made
    ))
    mcp.change(marked=its.put_back.marked)(_spelled(
        put_back,
        its.put_back.name,
        f"Puts back both of the things {said} changed, where they are still Argus's, and "
        f"answers with which of them it managed: the change itself, and the reconciliation "
        f"that had to be suspended for it to stand. Neither where somebody has changed the "
        f"same thing since, which is left as they set it, and the answer says what was found.",
        takes={_DESCRIPTOR: its.record, _CTX: Context[Any, Any]},
        answers=its.answer
    ))


def _spelled[Tool: Callable[..., Any]](tool: Tool,
                                       name: str,
                                       said: str,
                                       *,
                                       takes: Mapping[str, Any],
                                       answers: Any) -> Tool:
    """`tool` as the SDK reads one: its name, its description, and the real types of
    what it takes and answers.

    The types it was written with are this module's type parameters, and text at
    that, which the SDK could make no schema of.
    """
    tool.__name__ = name
    tool.__doc__ = said
    tool.__annotations__ = {**takes, "return": answers}
    vars(tool)["__signature__"] = Signature(
        [Parameter(argument, Parameter.POSITIONAL_OR_KEYWORD, annotation=what)
         for argument, what in takes.items()],
        return_annotation=answers
    )

    return tool


def _said_of(record: PlatformUndo, the_change: str) -> str:
    """`the_change`, of the service `record` names."""
    return the_change.format(f"[{record.service}]")


def _the_mark_of(ctx: _Call) -> Mark:
    """The mark the call asking for a tool names, as `marking` reads it off the
    call's `_meta`."""
    return marking.the_mark_in(_the_meta_of(ctx))


def _the_action_of(ctx: _Call) -> str | None:
    """The claim the call asking for a read names, as `marking` reads it off the
    call's `_meta` - `None` where it names none, which the read answers as a
    question nobody can answer rather than refusing to be asked."""
    return marking.the_action_in(_the_meta_of(ctx))


def _the_meta_of(ctx: _Call) -> dict[str, Any] | None:
    """The call's `_meta`, as a mapping, or `None` where it carried none."""
    meta = ctx.request_context.meta

    return dict(meta) if meta is not None else None
