"""What somebody changed before an incident and since: the flags' record and the
deployments', read over one span (`_the_span_looked_back_over`), with Argus's own
changes left out of both."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import NamedTuple, Protocol

from core import Now, utc_now
from evidence_contract import (
    ChangeEvent,
    EvidenceWindows,
    FlagHistory,
    RecordedFlagChange,
    Window,
)


# A service's flag history asked from a moment the caller says, rather than one
# configuration says: `fetch_recent_flag_changes` works the start out from the
# lookback and the onset.
class FlagChangesSince(Protocol):
    def __call__(self, *, service: str, since: datetime) -> list[RecordedFlagChange]: ...


class DeploymentsBetween(Protocol):
    """What Mitigation needs from whatever reads a service's deploy history.

    A window rather than a moment, unlike the flag history above, because that
    is how the platform is asked: the read tier answers for a span of an
    application's history. `excluding_argus_s_own` leaves out
    the deployments the platform says Argus started, which only its adapter can
    tell.
    """

    def __call__(self,
                 *,
                 service: str,
                 window: Window,
                 excluding_argus_s_own: bool) -> list[ChangeEvent]: ...


class _Span(NamedTuple):
    # Not a `Window`, which is to the second: cut at one, a flag switched on within the
    # current second would be left out.
    since: datetime
    until: datetime


def _the_span_looked_back_over(windows: EvidenceWindows,
                               onset: datetime | None,
                               now: Now) -> _Span:
    """From the change lookback before the onset - before now, where nothing dates the
    incident - up to now.

    The investigation's own lookback, so a cause the Investigator could name is one the
    record handed to Mitigation reaches. Up to now and not to the onset, because what
    came since says whether the change still stands: which change began the incident is
    a strategy's to work out, from when each was made.

    One span for both records of what was changed, which neither read decides for
    itself. A mode that names the damage rather than the change is answered by undoing
    whichever of the two the record holds, so with a span each, which of them is blamed
    would depend on which reached further."""
    until = now()

    return _Span(
        since=(onset if onset is not None else until)
        - timedelta(minutes=windows.change_lookback_minutes),
        until=until
    )


def fetch_recent_flag_changes(
    windows: EvidenceWindows,
    fetch: FlagChangesSince,
    service: str,
    now: Now = utc_now,
    *,
    onset: datetime | None
) -> FlagHistory:
    """The changes of `service`'s flags recorded from the change lookback before
    `onset` up to now, oldest first - excluding the ones Argus itself made - and the
    window they were read over. `onset` is `None` where nothing dates the incident,
    and the lookback then ends now.

    The window is the one the changes were kept from, its end computed once, so
    that what is said of the read is exactly what the list covers.

    A named function rather than `get_recent_flag_changes` passed directly,
    because the Mitigator needs exactly one of that tool's calling shapes - a
    window ending now - and a seam is only useful if a test can spec against
    the shape the caller actually uses. Deciding the window here also keeps
    `propose_action` free of both configuration and I/O.

    `fetch` is not defaulted. It is the provider reached over a connection
    somebody opened, and a default would be this module deciding where that
    provider is - which belongs to whoever started the process. The clock still
    is: a clock is not an address.

    Argus's own changes are dropped here rather than by the caller, because
    every caller wants the same thing: what somebody *else* did. Once Argus can
    act more than once on an incident, its own revert lands in this window, and
    read as somebody's it would say that the flag was put back. Whose a change
    was is the provider's adapter's to say (`FlagChange.made_by_argus`); a
    change nobody can say of is kept, because the costly mistake is discarding a
    human's change - the real evidence - rather than keeping one of Argus's.
    """
    looked_at = _the_span_looked_back_over(windows, onset, now)
    changes = fetch(service=service, since=looked_at.since)

    return FlagHistory(
        changes=[change for change in changes
                 if change.made_by_argus is not True
                 and change.occurred_at <= looked_at.until],
        since=looked_at.since,
        until=looked_at.until
    )


def fetch_recent_deployments(
    windows: EvidenceWindows,
    fetch: DeploymentsBetween,
    service: str,
    now: Now = utc_now,
    *,
    onset: datetime | None
) -> list[ChangeEvent]:
    """The deployments of `service` recorded over the flag history's span, oldest
    first, for the reason `_the_span_looked_back_over` gives.

    Argus's own rollbacks are dropped, as its flag reverts are and for the same
    reason: the window ends now, and a round after Argus rolled back would read
    its rollback as the newest deployment. Which deployments are Argus's is the platform's
    adapter's to say - it knows the account Argus signs in as - so the read tier
    is asked to leave them out rather than told what Argus is called.
    """
    looked_at = _the_span_looked_back_over(windows, onset, now)

    return fetch(
        service=service,
        window=Window(start=looked_at.since, end=looked_at.until),
        excluding_argus_s_own=True
    )
