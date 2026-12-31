from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from types import TracebackType
from typing import Any, Final, Self, cast

from core import Holding, to_iso
from core.replay import Receipts
from evidence_contract import RecordedFlagChange
from fix_contract import OpenedPullRequest
from mcp_transport import (
    Asking,
    BuildsClient,
    CallRefused,
    LostAfterSending,
    McpClient,
    McpToolError,
    McpUnreachable,
    NothingSent,
    WriteMcpEndpoint,
)
from mitigation_contract import (
    DESCRIPTOR_ARGUMENT,
    FLAG_CHANGES,
    PLANNED_ARGUMENT,
    WRITE_TIER_CONTRACT,
    CacheEntriesDiscarded,
    ChangeFound,
    ChangeKind,
    ChangeRefusal,
    ChangeRefused,
    FlagUndo,
    Made,
    NotMade,
    OutcomeUnknown,
    Planned,
    PlatformChangeKind,
    PlatformUndo,
    PutBack,
    RestartedService,
    UndoDescriptor,
    WriteTierUnreachable,
    parse_undo_descriptor,
    with_what_it_left,
)
from pydantic import BaseModel, TypeAdapter, ValidationError

logger = logging.getLogger(__name__)

# The provider's history, answered as a list this module has to build.
_FLAG_HISTORY: Final = TypeAdapter(list[RecordedFlagChange])

# Whether anybody else changed a flag, answered as a yes, a no, or
# nobody-can-say - validated rather than cast, so `None` crosses as itself and
# anything else the tier said is refused here rather than read as an answer.
_AN_ANSWER_OR_NONE: Final[TypeAdapter[bool | None]] = TypeAdapter(bool | None)

_OPENED_PULL_REQUEST: Final = TypeAdapter(OpenedPullRequest)

_RESTARTED_SERVICE: Final = TypeAdapter(RestartedService)

_CACHE_ENTRIES_DISCARDED: Final = TypeAdapter(CacheEntriesDiscarded)

# What a performed change was found to be: still Argus's, changed since, or
# nobody's to say. The same answer whichever kind made it.
_CHANGE_FOUND: Final = TypeAdapter(ChangeFound)

# The branch a fix was written to, which the server answers with as a bare
# string. Validated rather than cast: what comes back is handed straight to
# `open_pull_request` as the branch to propose, and a tool that answered with
# something else would have that failure surface two calls later.
_A_BRANCH: Final = TypeAdapter(str)

# Where the server's tools are served, under the address the endpoint names.
_MCP_PATH: Final = "/mcp"


def write_mcp(endpoint: WriteMcpEndpoint,
              *,
              answered_within: float,
              holding: Holding,
              receipts: Receipts,
              builds_client: BuildsClient = McpClient) -> WriteTier:
    """The write tier, over one session held to `argus-write-mcp`.

    Built where a process starts, and separate from the read tier because the
    servers are separate - two sessions to two addresses.

    A process that walks runs hands over what it is `holding`, and each call
    says the claim held as it is made: the tier makes a change only for the
    claim that holds its run. `receipts` keeps each answered call for the
    incident that run walks, whoever asked it.

    Each call waits `answered_within` seconds for its answer, which its process is
    configured with (`WriteMcpWait`): above the slowest tool this tier serves, which
    is `restart_service`. `builds_client` builds the session, and is a parameter so
    that what it was built with can be asserted without building one.
    """
    return WriteTier(builds_client(f"{endpoint.write_mcp_url}{_MCP_PATH}",
                                   contract=WRITE_TIER_CONTRACT,
                                   answered_within=answered_within,
                                   holding=holding,
                                   receipts=receipts))


def _a_plan_of[Record: UndoDescriptor](record: type[Record]) -> TypeAdapter[Planned[Record]]:
    """How a plan of `record` is read.

    As the plan of the kind that was asked: the kind is the tool's and not the
    answer's to choose, so a plan of any other is refused here rather than read
    through the union.

    Built from the row as the call is made, which mypy cannot follow - so this
    and `_whether_it_was_made_of` are the two places its word is given for it.
    """
    return cast(TypeAdapter[Planned[Record]], TypeAdapter(Planned.__class_getitem__(record)))


def _whether_it_was_made_of[Record: UndoDescriptor](
    record: type[Record]
) -> TypeAdapter[Made[Record] | NotMade[Record]]:
    """How the answer to whether a claim's change was made is read, for `record`,
    as `_a_plan_of` reads a plan.

    Made, or not made with what of the claim's is out there all the same carried
    on it. The two share no field and `NotMade` refuses extra ones, so neither is
    read as the other.
    """
    return cast(
        TypeAdapter[Made[Record] | NotMade[Record]],
        TypeAdapter(Made.__class_getitem__(record) | NotMade.__class_getitem__(record))
    )


def _on_the_wire(asked: Mapping[str, object]) -> dict[str, object]:
    """What a tool is asked with, as the call carries it: a plan or a record goes
    whole, as JSON, and anything else as it is.

    Whole, because each is one record, and a caller assembling it from fields
    could assemble one nobody planned, or one of a change that never happened.
    """
    return {name: said.model_dump(mode="json") if isinstance(said, BaseModel) else said
            for name, said in asked.items()}


def _what_was_refused(tool: str, words: str, refusal: CallRefused | None) -> ChangeRefusal:
    """The refusal `tool` answered with, read from what the transport carried of it.

    A tool that answered with none, or with one that carried nothing, said nothing about
    the estate, and is a refusal saying the same: in its own `words`, and vouching for
    nothing. So is one this client cannot read, which is logged, since what it said is
    lost.
    """
    if refusal is None or refusal.carried is None:
        return with_what_it_left(words, None)

    try:
        return ChangeRefusal.model_validate(refusal.carried)
    except ValidationError:
        logger.warning("what a refusal carried could not be read", exc_info=True,
                       extra={"tool": tool})

        return with_what_it_left(words, None)


class WriteTier:
    """`argus-write-mcp`: one method per question asked of every kind of change,
    and one per tool that belongs to no kind.

    A type of its own rather than the session it is asked over, for the reason
    the read tier's is: held as a bare client, the two tiers were
    interchangeable to the type checker, and a write bound to the read tier -
    or a read bound here - failed only when it was asked. The read tier's
    class has none of these methods and this one has none of its, so binding
    either to the wrong tier is a type error.

    Five questions are the same for every kind that leaves something to put back,
    so each is one method, handed the kind's row first (`its`): which tool to ask,
    by which argument names, and what record its answer holds are the row's to
    say (`mitigation_contract.ChangeKind`). Its types are the call's, so another
    kind's plan, another kind's record, or a pin to a card asked for with no card
    is a type error and not a refusal met in an incident. No method here spells a
    kind's tool. A flag is asked two of the five otherwise: whether its change is
    still Argus's is asked with the plan beside the record (`flag_still_argus_s`),
    and it is put back by a change of its own, planned and made as the first was.

    The Mitigator's two ports, what performs a change and what puts one back, are
    met by this class as it stands, so a root hands the tier over and nothing is
    bound call by call.

    Holding one authorizes nothing: what makes the write tier the write tier is
    the credential that server holds and the tools it has (spec §12.1, §13).
    """

    def __init__(self, session: McpClient) -> None:
        self._session = session

    def __enter__(self) -> Self:
        return self

    def __exit__(self,
                 exc_type: type[BaseException] | None,
                 exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self._session.close()

    def what_it_was_told(self) -> dict[str, str]:
        """What this tier's process was told of what it shares with the others, each
        fact by the name it is configured under. Raises `McpUnreachable`."""
        return self._session.what_it_was_told()

    def is_there(self) -> None:
        """Raises `WriteTierUnreachable` where the tier is not there to be asked. Asks
        nothing of the estate."""
        try:
            self._session.what_it_was_told()
        except McpUnreachable as away:
            raise WriteTierUnreachable(str(away)) from away

    def _call[T](self, name: str, returns: Callable[[Any], T], *, asking: Asking,
                 **arguments: object) -> T:
        """Asks the tier's tool `name`, and says how it failed in the domain's
        words rather than the wire's.

        A refusal is raised as the `ChangeRefused` the tool raised, whole; a
        tool that failed without one said nothing about the estate, and is a
        refusal saying the same - in its own words, and vouching for nothing.
        A change sent and never answered is `OutcomeUnknown`, and a tier that was
        not there to be asked `WriteTierUnreachable`. So whoever asked for the
        change decides on what was refused, never on how the refusal travelled. A
        lost run is raised as it came, not being the tier's answer; and so is a
        client closed with a change in flight, which may have been sent.
        """
        try:
            return self._session.call(name, returns, asking=asking, **arguments)
        except McpToolError as refused:
            raise ChangeRefused(
                _what_was_refused(name, str(refused), refused.refusal)
            ) from refused
        except LostAfterSending as lost:
            raise OutcomeUnknown(str(lost)) from lost
        except McpUnreachable as away:
            if asking is Asking.READ or isinstance(away, NothingSent):
                raise WriteTierUnreachable(str(away)) from away

            raise

    def plan[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], asked: Asked, /
    ) -> Planned[Record]:
        """Plans a change of this kind: the state it would change, what it would
        change it to, and when the provider or the platform says that was read.

        A read, asked before the action is claimed, and it changes nothing. What
        it answers is what the claim records and what `make` is handed back: the
        write compares the estate with it, and never works it out again.

        `asked` holds only what the tier cannot work out. Which revision to go
        back to, how many replicas, how high a floor: nothing on this side of the
        port holds a deployment's history or can read what it is running, so none
        of them is a parameter, and the plan is how the tier says which.

        Refused as an exhausted action where there is nothing left of it to do - a
        flag already as asked, a deployment already as large as Argus may make it.
        """
        return self._call(
            its.plan.name,
            _a_plan_of(its.record).validate_python,
            asking=Asking.READ,
            **_on_the_wire(its.to_plan(asked))
        )

    def make[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], planned: Planned[Record], /
    ) -> Record:
        """Makes the change its plan worked out, and returns the record that puts
        it back.

        A generic mitigation of spec §7.3, taken unasked because its kind is in the
        declared set (§13), not because it can be reversed.

        The plan is what the tier compares the estate with before it writes:
        refused where somebody else changed the thing since, carrying what this
        action's earlier asking left. Raises rather than returning quietly where
        the change did not land. A verdict formed against a service nothing was
        done to would describe an experiment that never ran.

        The record is the point of the return value. A change to the deployment
        platform records *two* things: the state that was there, and whether the
        platform was reconciling the application itself, which has to be suspended
        because a reconciling platform puts the change straight back. Both are what
        a withdrawal puts back, and only the tier that did the work ever knew
        either.

        Read through `parse_undo_descriptor` rather than as the kind's own record,
        because a union decides which member a stored object is and that decision
        has one door. So a record of another kind is read for what it is, and
        refused here: a change recorded as one nobody made is one nobody could put
        back.
        """
        made = self._call(
            its.make.name,
            parse_undo_descriptor,
            asking=Asking.CHANGE,
            **_on_the_wire(its.to_make(planned))
        )

        if not isinstance(made, its.record):
            raise ValueError(
                f"[{its.make.name}] answered with a [{made.kind}] descriptor, which is "
                f"no record of the change it makes"
            )

        return made

    def was_made[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], planned: Planned[Record], /
    ) -> Made[Record] | NotMade[Record]:
        """Whether the change a claim planned was made: made, with what puts it
        back and when the estate says it was - `None` where nothing says - or not
        made, carrying what of the claim's is out there all the same.

        The first question a walk resumed after its worker died asks of a claim -
        the write's own rule on the claim's plan, with the write left out. So it
        refuses where `make` would: where somebody else changed the thing since
        the plan, carrying what of the claim's landed, and a plain refusal where
        nobody can say.
        """
        return self._call(
            its.was_made.name,
            _whether_it_was_made_of(its.record).validate_python,
            asking=Asking.READ,
            **_on_the_wire({PLANNED_ARGUMENT: planned})
        )

    def still_argus_s[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
        self, its: PlatformChangeKind[Asked, Record, Answer], record: Record, /
    ) -> ChangeFound:
        """Whether a change Argus made to the deployment platform is still as Argus
        left it, under the claim the call is made for - or somebody changed it
        since, saying what was found, or nobody can say, saying why.

        What a walk resumed after its worker died asks before it watches a change
        an earlier worker made: the put-back's own check, asked on its own. A read.
        Of the platform's kinds alone: a flag's is asked with its plan beside the
        record (`flag_still_argus_s`), so its row handed here is a type error.
        """
        return self._call(
            its.still_argus_s.name,
            _CHANGE_FOUND.validate_python,
            asking=Asking.READ,
            **_on_the_wire({DESCRIPTOR_ARGUMENT: record})
        )

    def put_back[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
        self, its: PlatformChangeKind[Asked, Record, Answer], record: Record, /
    ) -> Answer:
        """Puts back both of the things a change to the deployment platform
        changed.

        What a withdrawal does to such a change, and what a refuted one does to
        itself. Answers with which halves were managed rather than raising, because
        a restore can half-succeed and the half that fails is the quiet one - a
        deployment whose own half is back while reconciliation is still suspended
        looks right and receives nothing.
        """
        return self._call(
            its.put_back.name,
            TypeAdapter(its.answer).validate_python,
            asking=Asking.CHANGE,
            **_on_the_wire({DESCRIPTOR_ARGUMENT: record})
        )

    def discard_cache_entries(self, service: str, keys: Sequence[str]) -> CacheEntriesDiscarded:
        """Discards the named entries of `service`'s cache, returning how many of them
        were there.

        A generic mitigation of spec §7.3: Mitigation's response to a store holding
        copies that have stopped agreeing with the records they came from. Taken
        unasked because its kind is in the declared set (§13), and the only one of
        that set which reaches a datastore rather than a control plane.

        The keys come from the incident's own evidence and are passed through
        untouched. Nothing here composes one: a key's format belongs to whoever wrote
        the store, and a template on this side would be Argus holding one service's
        internals.

        No undo descriptor, and for neither of the reasons the other actions give.
        A restart returns none because it changed nothing persistent; a rollback
        returns one because what it replaced is worth putting back. This changed
        something persistent and there is nothing to put back: the entries were a
        copy of records it never touched, and writing the old figures back would be
        recreating the incident.

        The count is what makes the discard checkable, and it is the only action here
        whose own answer does that. A store reporting how many of the named keys
        existed and are now gone has stated the thing the incident was about, so
        nothing afterwards has to be watched for.

        Not asked again where its answer was lost: a second asking finds nothing
        of the first to answer by, and discards whatever was written under the
        keys since. Such a call is `OutcomeUnknown`, and a walk told so cannot
        say whether the entries went.
        """
        return self._call(
            "discard_cache_entries",
            _CACHE_ENTRIES_DISCARDED.validate_python,
            asking=Asking.CHANGE_ASKED_ONCE,
            service=service,
            keys=list(keys)
        )

    def restart_service(self, service: str) -> RestartedService:
        """Restarts a service, returning the start time of its newest process, which need
        not be serving yet.

        A generic mitigation of spec §7.3: Mitigation's response to a resource
        leak. It is taken unasked because its kind is in the declared set (§13),
        not because it can be reversed - it cannot, and it returns no undo
        descriptor, because it changed no persistent state for one to describe.

        The start time is what makes the restart checkable. Memory falling is
        ambiguous on its own - the process restarted, or the traffic dropped - and
        only a start time that moved says which happened.

        Raises rather than returning quietly when no new process came up. A verdict
        formed against a service nothing was done to would describe an experiment
        that never ran, and would read a leak still climbing as evidence that
        restarting a leaking service does not work.

        Not asked again where its answer was lost: a restart is the platform's own
        resource action and carries no mark a second asking could find, so a
        second asking is a second restart. Such a call is `OutcomeUnknown`, and a
        walk told so cannot say whether the service was restarted.
        """
        return self._call(
            "restart_service",
            _RESTARTED_SERVICE.validate_python,
            asking=Asking.CHANGE_ASKED_ONCE,
            service=service
        )

    def get_recent_flag_changes(self,
                                service: str,
                                since: datetime) -> list[RecordedFlagChange]:
        """Reads the changes of `service`'s flags the provider recorded since `since` -
        each a switch or a change to who gets the flag - oldest first.

        How Mitigation learns which flag an incident is about, and in which
        direction it moved - neither of which current flag state can answer, since
        a flag switched off into an incident evaluates exactly like one that has
        been off for a year.

        On the write tier rather than the read tier because the provider serves
        its history to admin credentials only, and `argus-read-mcp` holds none by
        design. Reading is less than the write tier can already do; the tier split
        is the claim that the *read* process cannot mutate.

        Raises rather than returning an empty list when the provider cannot be
        reached: "nothing changed" is a conclusion the caller escalates on.
        """
        return self._call(
            "get_recent_flag_changes",
            _FLAG_HISTORY.validate_python,
            asking=Asking.READ,
            service=service,
            since=to_iso(since)
        )

    def flag_still_argus_s(self, planned: Planned[FlagUndo], descriptor: FlagUndo) -> ChangeFound:
        """Whether a flag change Argus made from `planned` is still as Argus left
        it, asked when `still_argus_s` is and answered as it is.

        A read; the plan and the descriptor go over the wire whole, as the claim
        stored them - the history is read from the plan's. The plan is why this is no
        `still_argus_s`: every other kind is asked after by the record alone.
        """
        return self._call(
            FLAG_CHANGES.still_argus_s.name,
            _CHANGE_FOUND.validate_python,
            asking=Asking.READ,
            **_on_the_wire({PLANNED_ARGUMENT: planned, DESCRIPTOR_ARGUMENT: descriptor})
        )

    def was_flag_changed_by_others_since(self,
                                         service: str | None,
                                         flag: str,
                                         since: datetime) -> bool | None:
        """Whether anybody but Argus changed `service`'s `flag` at or after `since`,
        or `None` where nobody can say.

        What an undo asks before it writes. `None` is never "nobody": the two are
        the difference between putting a change back and overwriting a person.
        """
        return self._call(
            "was_flag_changed_by_others_since",
            _AN_ANSWER_OR_NONE.validate_python,
            asking=Asking.READ,
            service=service,
            flag=flag,
            since=to_iso(since)
        )

    def commit_to_new_branch(self,
                             branch: str,
                             base_commit: str,
                             files: Mapping[str, str],
                             message: str,
                             *,
                             service: str) -> str:
        """Puts a proposed fix on a branch of its own, on `base_commit`, in the
        repository that holds `service`, and returns that branch.

        The first half of Code-Fix's outward act (spec §7.4), and the half that
        touches code. `files` maps a repository path to that file's whole new
        content - a patch, already applied by whoever wrote it, rather than a diff
        for something downstream to apply.

        Only ever a branch. The base is never written, so the worst a wrong fix can
        do is sit somewhere unrun until a person looks at it, and the pull request
        that follows is a proposal rather than a change.

        On a commit rather than on the base branch's head, so that asked again -
        after its answer was lost, or by a step run again - the same fix writes
        the same tree and finds its own branch, however far the base has moved.

        Raises rather than returning quietly when any part of the patch did not
        land. A branch reported as written but only half there would be proposed as
        a whole fix, and read by a human as one.
        """
        return self._call(
            "commit_to_new_branch",
            _A_BRANCH.validate_python,
            asking=Asking.CHANGE,
            service=service,
            branch=branch,
            base_commit=base_commit,
            files=dict(files),
            message=message
        )

    def open_pull_request(self,
                          head_branch: str,
                          base_branch: str,
                          title: str,
                          body: str,
                          *,
                          service: str) -> OpenedPullRequest:
        """Opens a draft pull request proposing a code fix, in the repository that
        holds `service`, and returns where a human can read it.

        Code-Fix's one outward act (spec §7.4). Everything before it - the
        retrieval, the patch, the branch - is Argus working; this is Argus handing
        the work to somebody, which is why what comes back is an address rather than
        an outcome.

        **There is no `merge_pull_request` beside this, and there is not going to
        be.** Merging is a deploy, and no deploy is among the mitigations Argus may
        take unasked (§13), so the tier this module gives an agent has no method
        for it at all - tier enforcement by absence, which no caller can skip and
        no prompt can talk its way around. The draft is not a parameter
        here either, for the same reason it is not one on the server.

        Raises rather than returning quietly when no pull request was opened: a fix
        reported as proposed but never opened closes an incident on a link to
        nothing.
        """
        return self._call(
            "open_pull_request",
            _OPENED_PULL_REQUEST.validate_python,
            asking=Asking.CHANGE,
            service=service,
            head_branch=head_branch,
            base_branch=base_branch,
            title=title,
            body=body
        )
