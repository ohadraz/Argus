"""Which of the tier's calls wait for each other: those of one run."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field


@dataclass
class _Turn:
    """One run's turn: what its calls wait on, and how many hold it or wait."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    wanted_by: int = 0


class TurnsByRun:
    """One call at a time for each run, and the calls of different runs side by side.

    A run is one queue whichever of its claims asks: a question asked by a claim
    that took the run back waits for the change an earlier claim's worker is still
    having made, and so reads what that change left.

    A run's turn is kept while a call holds it or waits for it and dropped after,
    so a server that has served a thousand runs keeps nothing of them.
    """

    def __init__(self) -> None:
        # By the loop too: an asyncio lock waited on is bound to the loop that
        # waited, and one server may be asked from several, one after another.
        self._turns: dict[tuple[asyncio.AbstractEventLoop, str | None], _Turn] = {}

    @asynccontextmanager
    async def of(self, run_id: str | None) -> AsyncGenerator[None]:
        """This call's turn, held until the block ends, once every call before it
        for the same run has ended. The calls that name no run (`None`) wait for
        each other."""
        key = asyncio.get_running_loop(), run_id
        turn = self._turns.setdefault(key, _Turn())
        turn.wanted_by += 1

        try:
            async with turn.lock:
                yield
        finally:
            # A call cancelled while it waited is counted out here as well.
            turn.wanted_by -= 1

            if turn.wanted_by == 0:
                del self._turns[key]
