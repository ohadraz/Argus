"""What Argus asks of whatever serves and records its feature flags.

One port, the write tier's (spec §12.1): changing a flag, reading what the
provider holds for one, and reading its history of changes - the last two beside
the first because the provider serves them to the credential that can change a
flag and to no other. The read tier answers nothing about flags, so there is no
port for it to be handed.

Every operation is named for what Argus wants rather than for the route that
answers it, and every answer is Argus's own value. Nothing here is a URL, a token
or an event name; those are an adapter's, and an adapter is named for its vendor.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from evidence_contract import FlagChange
from mitigation_contract import FlagState, FlagUndo


class FlagAudit(Protocol):
    """What the provider recorded as having changed, and whose change it was."""

    def changes_since(self, since: datetime, /) -> list[FlagChange]:
        """The flag toggles recorded at or after `since`, oldest first.

        A history that cannot be read raises `FlagProviderUnavailable`: "nothing
        changed" is a conclusion Mitigation escalates on.
        """
        ...

    def others_changed_since(self, flag: str, since: datetime, /) -> bool | None:
        """Whether anybody but Argus changed `flag` at or after `since`.

        `None` where nobody can say - the history could not be read, or the
        provider cannot tell Argus's changes from anybody else's.
        """
        ...


class FlagProviderWrites(FlagAudit, Protocol):
    """What changing a flag can ask, beside everything the audit can."""

    def state_of(self, flag: str, /) -> FlagState:
        """Whether `flag` is on, as the provider itself holds it, dated by the
        provider's own clock.

        What a change is planned over, and not the evaluation: evaluation is a
        cache, and says neither what the provider holds nor when. Dated by the
        provider because the history the change is later made over is stamped by
        it, and two clocks compared hide whatever they disagree by.

        A flag that cannot be read, or a read the provider did not date, raises
        `FlagProviderUnavailable`: a flag read as off because nothing was read is
        a change planned from a state the flag was never in.
        """
        ...

    def set(self, flag: str, /, *, enabled: bool) -> FlagUndo:
        """Sets `flag` on or off, returning only once evaluation agrees.

        Answers with what restores the state it replaced. A failure raises
        `FlagWriteFailed`, saying what it left behind.
        """
        ...
