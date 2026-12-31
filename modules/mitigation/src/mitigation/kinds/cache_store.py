"""The kind of action taken on the cache store: entries discarded, with nothing to put back."""

from __future__ import annotations

from mitigation_contract import DiscardCacheEntries, UndoDescriptor

from mitigation.arriving import HasArrived, an_action_in_force_at_once
from mitigation.kinds.kind import Performed
from mitigation.tier_ports import PerformingWrites, RolloutReader


class DiscardCacheEntriesKind:
    """Throwing away cached figures that disagree with their records, which owes
    no undo."""

    def perform(self,
                action: DiscardCacheEntries,
                planned: None,
                writes: PerformingWrites, /) -> Performed:
        discarded = writes.discard_cache_entries(action.service, action.keys)

        return Performed(
            said=(
                # The store's figure and never the number of keys asked for.
                # This is the one action confirmed from its own answer, so a
                # sentence quoting what was requested would report a discard
                # that removed nothing as one that removed everything - and
                # nothing downstream watches a series that could contradict
                # it.
                f"discarded [{discarded.discarded}] of "
                f"[{action.service}]'s stale cached figures"
            ),
            # The one action that changes something persistent and still
            # records no way back. A restart records none because it changed
            # nothing to record; this changed something and there is nothing
            # to restore, because the figures were a copy of records it never
            # touched. A descriptor here would promise to write the stale
            # values back, which is a promise to recreate the incident.
            undo_descriptor=None
        )

    def intent(self, action: DiscardCacheEntries, /) -> str:
        # Figures thrown away, never data deleted or a cache cleared. What
        # goes is a copy and the records behind it are untouched, so a verb
        # suggesting otherwise would describe an action a reader should be
        # alarmed by - in a line that exists to explain why Argus is *not*
        # doing it again.
        return f"discard [{action.service}]'s stale cached figures"

    def arrival(self, action: DiscardCacheEntries, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Nothing to wait for: a discard is answered with how many entries went -
        the store has already done it by the time it says so, and nothing converges
        on an absence."""
        return an_action_in_force_at_once
