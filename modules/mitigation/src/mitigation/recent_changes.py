"""What somebody changed just before an incident: the flags' record and the
deployments', read over one span (`_the_span_looked_back_over`), with Argus's own
changes left out of both."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import NamedTuple, Protocol

from anomaly import the_end_of_the_onset
from core import Now, utc_now
from evidence_contract import ChangeEvent, FlagChange, FlagHistory, Window

from mitigation.settings import MitigationSettings


# A service's flag history asked from a moment the caller says, rather than one
# configuration says: `fetch_recent_flag_changes` works the start out from the
# lookback and, where one was stated, the onset.
class FlagChangesSince(Protocol):
    def __call__(self, *, service: str, since: datetime) -> list[FlagChange]: ...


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


def _the_span_looked_back_over(settings: MitigationSettings,
                               onset: datetime | None,
                               now: Now) -> _Span:
    """The configured lookback, ending with the onset where the alert stated one and now
    where it did not.

    One span for both records of what was changed, which neither read decides for
    itself. A mode that names the damage rather than the change is answered by undoing
    whichever of the two the record holds, so with a span each, which of them is blamed
    would depend on which reached further."""
    anchored_at = onset if onset is not None else now()

    return _Span(
        since=anchored_at - timedelta(minutes=settings.mitigation_change_lookback_minutes),
        until=the_end_of_the_onset(onset) if onset is not None else anchored_at
    )


def fetch_recent_flag_changes(
    settings: MitigationSettings,
    fetch: FlagChangesSince,
    service: str,
    now: Now = utc_now,
    *,
    onset: datetime | None
) -> FlagHistory:
    """The toggles of `service`'s flags recorded over the configured lookback,
    oldest first - excluding the ones Argus itself made - and the window they were
    read over.

    The window is the one the changes were kept from, its end computed once and
    used for the question and the cut alike, so that what is said of the read
    is exactly what the list covers.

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
    a window carrying it makes the unambiguous case - one flag changed, so that
    is the one to revert - report two flags and refuse to act. Whose a change
    was is the provider's adapter's to say (`FlagChange.made_by_argus`); a
    change nobody can say of is kept, because the costly mistake is discarding a
    human's change - the real evidence - rather than keeping one of Argus's.

    `onset` moves the window back to end where the incident began, and is `None`
    for almost every incident. Ending it at the present asks what somebody
    *just* changed, which is the right question about an incident happening now
    and the wrong one about an incident a check found long afterwards: there the
    flag moved a week ago, a window ending now does not reach it, and the Mitigator
    proposes nothing about a flag that is still on.

    Anchored rather than widened, and the difference matters. The lookback is
    short on purpose - a wide window makes "two flags changed, so no action" the
    common case - so it keeps its lookback and ends with the onset. The upper bound
    is applied here because the provider is asked from a moment and answers to
    the present: without it, a window anchored a week back carries a week. What
    it drops is changes made after the incident began, which did not cause it,
    and that is the rule the Investigator's own default window already applies:
    it ends with the onset (`the_end_of_the_onset`), so a flag switched on a
    few seconds into the minute it broke is read by both.
    """
    looked_at = _the_span_looked_back_over(settings, onset, now)
    changes = fetch(service=service, since=looked_at.since)

    return FlagHistory(
        changes=[change for change in changes
                 if change.made_by_argus is not True
                 and change.occurred_at <= looked_at.until],
        since=looked_at.since,
        until=looked_at.until
    )


def fetch_recent_deployments(
    settings: MitigationSettings,
    fetch: DeploymentsBetween,
    service: str,
    now: Now = utc_now,
    *,
    onset: datetime | None
) -> list[ChangeEvent]:
    """The deployments of `service` recorded over the configured lookback,
    oldest first.

    Over the flag history's span, for the reason `_the_span_looked_back_over` gives.

    Argus's own rollbacks are dropped, as its flag reverts are and for the same
    reason: where no onset was stated the window ends now, and a round after
    Argus rolled back would read its rollback as the newest deployment - and
    propose rolling that back. Which deployments are Argus's is the platform's
    adapter's to say - it knows the account Argus signs in as - so the read tier
    is asked to leave them out rather than told what Argus is called.
    """
    looked_at = _the_span_looked_back_over(settings, onset, now)

    return fetch(
        service=service,
        window=Window(start=looked_at.since, end=looked_at.until),
        excluding_argus_s_own=True
    )
