"""Making a change only for the claim that holds the run it is made for.

A worker paused past its lease wakes holding a claim its run has moved past,
and its next change to the world would be a second walk acting on an incident
somebody else is walking. The database refuses that worker's writes
(`core.fencing`); this refuses its changes. A call that changes anything
says which claim it is made for, the run is asked whether that claim still holds
it, and the run is kept so until the change is made - checked and let go, it
could be taken back between the answer and the change.

What a refusal means decides how it is said. A claim the run has moved past is
a lost run, said so the walk stops. A call naming no claim, or one whose run
could not be asked after, is refused as an ordinary refusal: neither says the
run was lost, and a walk told it was would stop in silence where it should reach
a human. So is a change registered as marked whose call names no action: its
write could not say whose it was. All are refused before the tool runs, and say
they left nothing. A change whose run is held elsewhere for longer than a claim
takes to commit - by a change another server process is making for it - is
refused too, before it runs - but without saying it left nothing, since the
change asking may be that same one asked again, and the first may have landed.

Every refusal here is one the tier foresaw, and is raised as a `ChangeRefused`,
which the server answers itself with the refusal whole (`refusal_on_the_wire`):
nothing reaches the SDK to be logged as a crash. The call's span says it
failed with `ChangeRefused`, which of the refusals it was being in the refusal.

Within one server no change meets another's hold. The server answers the calls
made for one run one at a time (`TurnsByRun`), so a change asked again of it waits
for the first to end and let its run go, and is then made for a run that is free -
which is safe only because the client asks again only a change that finds its own
mark and answers as made (`Asking.CHANGE`), and never a restart or a discard.
Different runs' calls are answered side by side. Two runs never change one
application or one flag at once: the database keeps one open change for each, and
an action is claimed there before the tier is asked for it.

A read asks for no hold, since nothing it does can be got wrong by a second walk.
It takes its run's turn all the same: a question about a run's own change is asked
after a crash, and has to be answered with what that change left once it ended.

The hold is a database's, and asking for it - a connection opened, a lock that
may be waited for - and letting it go block until the database answers. Both
are done on a worker thread, so the server's loop goes on answering its
sessions meanwhile; and both are seen through even where the call is cancelled
part way, since a hold taken and never let go keeps the run from every claim
until the database closes its connection.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Callable, Generator, Mapping
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
    ExitStack,
    asynccontextmanager,
    contextmanager,
)
from datetime import timedelta
from typing import Any, Final, override

from anyio import CancelScope, to_thread
from core import Fence, said_in_its_words
from incident_record import ChangeInFlight, run_queue_on
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, InputRequiredResult
from mcp_transport import FENCE_META_KEY, CallRefused, TracedMCPServer
from mitigation_contract import (
    A_CHANGE_TAKES_AT_MOST,
    ChangeRefused,
    a_lost_run,
    a_refusal_saying_what_it_left,
    with_what_it_left,
)
from postgres import DatabaseSettings, connect, require_schema_at

from write_mcp_server.marking import the_action_in
from write_mcp_server.refusal_on_the_wire import refusal_on_the_wire
from write_mcp_server.turns import TurnsByRun

logger = logging.getLogger(__name__)

# Whether `fence` still holds its run, and the run kept so for as long as the
# block runs. A context manager, because keeping it is what makes the answer
# still true when the change is made.
type HoldForAChange = Callable[[Fence], AbstractContextManager[bool]]

# Where a process's holds come from, for as long as it serves: whatever they
# need opened is opened on the way in and closed on the way out.
type OpensHolds = Callable[[DatabaseSettings], AbstractContextManager[HoldForAChange]]

# How long the database lets a connection keep a run held with nothing said on
# it: longer than a change may take, and than its client waits for the answer
# (`mitigation_contract.A_CHANGE_IS_WAITED_FOR`), so that no other worker takes the run while the
# change is still being made. A bound on a server that hung holding a run, not a
# wait anybody expects: the database closes the connection, and the run is let go
# with it.
LONGER_THAN_ANY_CHANGE: Final = A_CHANGE_TAKES_AT_MOST + timedelta(minutes=4)

# How long a change waits for its run to be free before it is refused as one
# already being made. Only a hold of another process's is ever waited for:
# this server answers one run's calls one at a time, so its own last change has
# let the run go before the next call for it begins. Above the moment a claim holds the run
# for while it commits, which is what an honest wait is for; below a restart,
# the longest change there is - so a restart asked of another server process
# while this one's is still being made is refused rather than made twice.
# Every other change is usually over within this wait, so one asked of another
# process is waited out and made: that redo is crash-resume's to answer, not
# this.
LONGER_THAN_ANY_CLAIM: Final = timedelta(seconds=5)

# How long a change waits for the database to take its connection
# at each address its host resolves to, each tried in turn, before it is
# refused as one whose run could not be asked after. The database is beside
# the tier and answers in milliseconds; this bounds one that does not, which
# would otherwise hold the change - and every call for its run queued behind
# it - for as long as the network takes to give up.
LONGER_THAN_ANY_CONNECT: Final = timedelta(seconds=5)


class FencedMCPServer(TracedMCPServer):
    """A traced server whose changes are made only for the claim holding their run.

    A tool is registered as a change with `change()` rather than `tool()`, and
    the difference is the whole of what this adds: a change is answered only
    once `hold_for_a_change` says the claim the call names still holds its run,
    and inside that hold. Asked inside the call's span, so a refusal is said in
    the trace of the walk it refused.

    `anticipated`, `contract` and `told` are the traced server's own, taken by name so
    that a tier that leaves one out is a type error at its own line.
    """

    def __init__(self,
                 name: str,
                 hold_for_a_change: HoldForAChange,
                 *,
                 host: str,
                 port: int,
                 anticipated: tuple[type[Exception], ...],
                 contract: int,
                 told: Mapping[str, str],
                 **settings: Any) -> None:
        super().__init__(name, host=host, port=port, anticipated=anticipated,
                         contract=contract, told=told, **settings)
        self._hold_for_a_change = hold_for_a_change
        self._turns = TurnsByRun()
        self._changes: set[str] = set()
        self._marked: set[str] = set()

    @property
    def changes(self) -> frozenset[str]:
        """Every tool registered as a change, by name."""
        return frozenset(self._changes)

    @property
    def marked(self) -> frozenset[str]:
        """Every change whose writes carry the mark of the action they are made
        for, by name."""
        return frozenset(self._marked)

    def change[F: Callable[..., Any]](self, *, marked: bool) -> Callable[[F], F]:
        """Registers a tool, as `tool()` does, as one that changes the world -
        and, `marked`, as one made only for a call naming the action it is for.
        Said by every change, so that one whose writes carry a mark cannot be
        registered as one that needs none by saying nothing."""
        register = self.tool()

        def registered(tool: F) -> F:
            self._changes.add(tool.__name__)

            if marked:
                self._marked.add(tool.__name__)

            return register(tool)

        return registered

    @override
    def turn_for(self, meta: Mapping[str, Any] | None) -> AbstractAsyncContextManager[None]:
        """The turn of the run the call names, held from before that run is
        asked after until the call ends."""
        named = _the_claim_in(meta)

        return self._turns.of(named.run_id if named is not None else None)

    @override
    def refusal_in(self, raised: Exception) -> CallRefused | None:
        """A refusal in the write tier's own words, as the transport carries it."""
        return refusal_on_the_wire(raised)

    @override
    async def answer(self,
                     name: str,
                     arguments: dict[str, Any],
                     meta: Mapping[str, Any] | None,
                     context: Context | None) -> CallToolResult | InputRequiredResult:
        """A change, made only for the claim holding its run; anything else, as
        it comes."""
        if name not in self._changes:
            return await super().answer(name, arguments, meta, context)

        held = _the_claim_in(meta)

        # Both refused before the tool runs, so both say they left nothing: a
        # refusal that said less would be written up as nobody knowing whether
        # anything was changed.
        if held is None:
            raise ChangeRefused(a_refusal_saying_what_it_left(
                f"[{name}] changes the world, and the call named no run to change it for",
                left_behind=None
            ))

        # Before the hold is asked for, as the fence is: a write nobody could
        # tell from a person's is not made, and the run is not kept still for it.
        if name in self._marked and the_action_in(meta) is None:
            raise ChangeRefused(a_refusal_saying_what_it_left(
                f"[{name}] marks what it writes with the action it is made for, and "
                f"the call named none",
                left_behind=None
            ))

        held_for_now = ExitStack()

        # Taken inside the block that lets it go, on a worker thread a
        # cancelled call still waits for: whatever is raised once the stack
        # holds the run - a cancellation among it - lets the run go. A refusal
        # before then lets go a stack holding nothing.
        async with _let_go_after(held_for_now, name):
            try:
                still_held = await to_thread.run_sync(
                    lambda: held_for_now.enter_context(self._hold_for_a_change(held))
                )
            except ChangeInFlight as in_flight:
                # Refused without saying it left nothing, unlike the refusals
                # around it: what asks is this change asked again while the
                # first is still being made, and that one may well have changed
                # the world. The walk records what it left as unknown, and a
                # person is told.
                raise ChangeRefused(with_what_it_left(
                    f"[{name}] was not made for run [{held.run_id}]: {in_flight}", None
                )) from in_flight
            except Exception as unasked:
                raise ChangeRefused(a_refusal_saying_what_it_left(
                    f"whether run [{held.run_id}] is still held for [{name}] could not be "
                    f"asked: {said_in_its_words(unasked)}",
                    left_behind=None
                )) from unasked

            if not still_held:
                raise ChangeRefused(a_lost_run(
                    f"[{name}] was asked for by claim [{held.epoch}] of run "
                    f"[{held.run_id}], which the run has moved past"
                ))

            return await super().answer(name, arguments, meta, context)


def _said_as_postgres_says_it(wait: timedelta) -> str:
    """A duration as a Postgres setting takes one, in whole milliseconds."""
    return f"{wait // timedelta(milliseconds=1)}ms"


@contextmanager
def holds_in_the_database(
    settings: DatabaseSettings,
    wait: timedelta = LONGER_THAN_ANY_CLAIM,
    idle: timedelta = LONGER_THAN_ANY_CHANGE,
    required: Callable[[DatabaseSettings], None] = require_schema_at
) -> Generator[HoldForAChange]:
    """The run asked after and kept on a connection of the change's own.

    Kept by the session rather than by a transaction (`RunQueue.hold_for_a_change`),
    so the connection commits each statement as it is said and holds nothing
    the event log would wait behind. The database closes it if nothing is said
    on it for `idle`, which lets the run go, and a run already held is waited
    for no longer than `wait` - both the tier's own bounds unless a caller has
    reason to say shorter ones.
    The connection is waited for no longer than `LONGER_THAN_ANY_CONNECT` at
    each address the database's host resolves to, and a database that takes
    longer at every one is a run that could not be asked after.

    One connection per change rather than a pool, because closing it is the
    one way of letting go that cannot fail to: a pooled connection whose
    letting go had failed would carry the run, held, into whichever change
    took it next. A change is rare and slow, and a connection costs it nothing
    worth counting.

    Opened only on a database with its schema, as every service's database is
    (`required`, which raises where it has none): the holds are opened as the
    tier starts, and a tier with no pool to open is checked here instead - or
    it would learn of the missing schema at its first change.
    """
    required(settings)

    @contextmanager
    def hold(held: Fence) -> Generator[bool]:
        with (
            connect(settings, connection={
                "autocommit": True,
                "connect_timeout": LONGER_THAN_ANY_CONNECT // timedelta(seconds=1),
                "options": f"-c idle_session_timeout={_said_as_postgres_says_it(idle)} "
                           f"-c lock_timeout={_said_as_postgres_says_it(wait)}"
            }) as conn,
            run_queue_on(conn).hold_for_a_change(held) as still_held
        ):
            yield still_held

    yield hold


def _the_claim_in(meta: Mapping[str, Any] | None) -> Fence | None:
    """The claim a call says it is made for, or `None` where it says none."""
    spoken = (meta or {}).get(FENCE_META_KEY)

    return Fence.heard(spoken) if isinstance(spoken, str) else None


@asynccontextmanager
async def _let_go_after(held_for_now: ExitStack, tool: str) -> AsyncGenerator[None]:
    """Lets the run go once the change is made, however it was made.

    A change that raised is raised as it was, the run let go on its way out. A
    change made and then not let go is answered all the same: the world was
    changed, and answering with a failure would have the walk record nothing to
    put back for a change that is there. Either way a run not let go is said,
    because a run kept past its change is a run nobody can take back until the
    database lets it go.

    Let go on a worker thread, shielded: a cancelled call - the change itself
    the thing cancelled - still lets its run go before its cancellation goes on.
    """
    try:
        yield
    except BaseException as failed:
        # What the change raised is the answer, whatever letting go raises.
        try:
            with CancelScope(shield=True):
                await to_thread.run_sync(
                    held_for_now.__exit__, type(failed), failed, failed.__traceback__
                )
        except Exception:
            logger.warning("the change failed and its run could not be let go",
                           exc_info=True, extra={"tool": tool})

        raise

    try:
        with CancelScope(shield=True):
            await to_thread.run_sync(held_for_now.close)
    except Exception:
        logger.warning("the change was made and its run could not be let go",
                       exc_info=True, extra={"tool": tool})
