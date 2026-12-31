"""What Argus asks of whatever serves and records its feature flags.

One port, the write tier's (spec §12.1): changing a flag, reading what the
provider holds for one, and reading its history of changes - the last two beside
the first because the provider serves them to the credential that can change a
flag and to no other. The read tier answers nothing about flags, so there is no
port for it to be handed.

Every operation is named for what Argus wants rather than for the route that
answers it, and every answer is Argus's own value. Nothing here is a URL, a token
or an event name; those are an adapter's, and an adapter is named for its vendor.

Each asks about one service's flags, by the name its alerts call it. `None` is a
change recorded before a flag's service was: where its flag is held is the
adapter's to know, being where every flag was then. A service the provider keeps no
flags for, where it was told whose each service's are, is refused as unavailable
and never answered with none.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from evidence_contract import RecordedFlagChange
from mitigation_contract import FlagState, FlagUndo


class FlagAudit(Protocol):
    """What the provider recorded as having changed, and whose change it was."""

    def changes_since(self,
                      service: str | None,
                      since: datetime, /) -> list[RecordedFlagChange]:
        """The changes of `service`'s flags recorded at or after `since`, oldest
        first: each switch, on or off, and each change of who gets a flag that
        was on. One that moved nobody is none.

        A history that cannot be read raises `FlagProviderUnavailable`: "nothing
        changed" is a conclusion Mitigation escalates on.
        """
        ...

    def others_changed_since(self,
                             service: str | None,
                             flag: str,
                             since: datetime, /) -> bool | None:
        """Whether anybody but Argus changed `service`'s `flag` at or after `since`.

        `None` where nobody can say - the history could not be read, or the
        provider cannot tell Argus's changes from anybody else's.
        """
        ...


class FlagProviderWrites(FlagAudit, Protocol):
    """What changing a flag can ask, beside everything the audit can."""

    def state_of(self, service: str | None, flag: str, /) -> FlagState:
        """Whether `service`'s `flag` is on, as the provider itself holds it, dated by the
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

    def set(self, service: str | None, flag: str, /, *, enabled: bool) -> FlagUndo:
        """Sets `service`'s `flag` on or off, returning only once that is in force:
        once evaluation agrees, or, for a flag only some users get, once the
        provider holds it so.

        Answers with what restores the state it replaced, whose flag it is among
        it: that is all a put-back has to find the flag by. A failure raises
        `FlagWriteFailed`, saying what it left behind.
        """
        ...
