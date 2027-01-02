"""One wait for a change in force to show in the service: what its judge is handed, and what
a judge answers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Protocol

from anomaly import a_new_process_serves_since, minutes_failing_more_since
from core import the_minute, to_iso
from evidence_contract import MetricBucket
from incident_events import AwaitingRecovery, Narrator, RecoveryChecked

from mitigation.actions import Verdict
from mitigation.watching.settled import ENDED_DURING_THE_WAIT, Settled
from mitigation.watching.watched import Watched, WatchingWith

# More of the service's requests fail since the change than before it, whatever else came
# back. `REFUTED`, not `ESCALATED`: what the change left is worse than what it found, and
# putting it back is what ends that.
_MORE_REQUESTS_FAIL_SINCE: Final = Settled(
    Verdict.REFUTED,
    "more of the service's requests have been failing since the change than before it"
)

# How many minutes a new process may fail more requests than the one before it did - its
# pools empty, its caches cold - before that is taken for what the change did. A choice and
# not a measurement: as far back as most paging rules look, so a start that fails for
# longer pages by itself.
_A_NEW_PROCESS_MAY_FAIL_FOR: Final = 5


@dataclass
class Wait:
    """One wait for the service to answer a change in force, as both judges use it: what
    it was handed, which stays as it was, and the two moments its judge moves on.

    Whether to look again is the front's loop's; what a look settles is the judge's,
    which holds this. It does not know which of the two that is.
    """

    watched: Watched
    using: WatchingWith
    arrived_at: datetime
    first_minute_begins: datetime
    a_read_may_go_unanswered_for: timedelta
    # When to stop watching: the configured bound while nothing has been
    # measured, and the judge's own answer from the first reading that comes
    # back.
    watch_until: datetime
    # The first minute a recovery is looked for in: the first that wholly followed the
    # change, or the one after the last a new process failed more in as it started, which
    # is over in `_A_NEW_PROCESS_MAY_FAIL_FOR`.
    judged_from: datetime

    @property
    def narrator(self) -> Narrator:
        """Where what each look found is said, of the incident waited on."""
        return Narrator(self.watched.waiting_on.incident_id, self.using.publisher)

    def still_wanted(self) -> bool:
        """Whether the incident is still one to wait for."""
        return self.watched.waiting_on.still_wanted()

    @property
    def began(self) -> datetime | None:
        """The minute the incident is dated from, however it is known - what
        its calm is read from before, and no recovery is dated before."""
        incident_began = self.watched.waiting_on.incident_began

        return incident_began.minute if incident_began is not None else None

    @property
    def acted_in(self) -> datetime:
        """The minute the change was made in, which its answer may follow by one."""
        return the_minute(self.watched.acted_from)

    @property
    def deadline(self) -> datetime:
        """When the wait ends: `watch_until`, moved on by as much as `judged_from` was."""
        return self.watch_until + (self.judged_from - self.first_minute_begins)

    def a_look_is_still_owed_at(self, asked_at: datetime) -> bool:
        """Whether a look taken now may still be answered by a later one: a read may
        go unanswered for as long past the deadline as it may before it."""
        return asked_at < self.deadline + self.a_read_may_go_unanswered_for

    def minutes_failing_more(self, buckets: list[MetricBucket]) -> int:
        """For how many minutes now more of the service's requests have failed than
        before the change (`minutes_failing_more_since`) - nought where the window could
        not be read."""
        return minutes_failing_more_since(
            buckets, self.first_minute_begins, self.using.thresholds,
            onset=self.began, acted_in=self.acted_in
        )

    def judged_by_what_fails_since(self,
                                   asked_at: datetime,
                                   buckets: list[MetricBucket],
                                   failing_more_for: int) -> Settled | None:
        """What a look settles that found more of the service's requests failing than
        before the change, for `failing_more_for` minutes now: that the change made it
        worse, once that has lasted, and nothing until then.

        Lasted is as long as a state does. Counted from the change and from where these
        minutes began as well: one noisy minute late in a long wait is no state. From the
        change a new process has longer (`_A_NEW_PROCESS_MAY_FAIL_FOR`), as has one nobody
        can say is not new, and as has a restarted dependency's: it is as new, and the
        service watched fails while it starts. How it started is not how it runs, so a
        recovery is looked for after the last minute of its start it failed more in, and
        is waited for as long from there. A minute it fails more in once that is over is
        how it runs, and moves no deadline: a service failing on and off would be waited
        for without an end.
        """
        self.narrator.say(
            RecoveryChecked,
            incident_id=self.narrator.incident_id,
            minute=to_iso(self.first_minute_begins),
            recovered=False,
            fails_more=True
        )

        if not self.still_wanted():
            return ENDED_DURING_THE_WAIT

        a_state = self.using.thresholds.persistence_minutes
        may_fail_for = a_state
        the_next_minute = buckets[-1].bucket_id + timedelta(minutes=1)

        if self.watched.a_dependency_was_restarted or a_new_process_serves_since(
            buckets, self.first_minute_begins, self.acted_in
        ):
            may_fail_for = _A_NEW_PROCESS_MAY_FAIL_FOR
            its_start_is_over = self.first_minute_begins + timedelta(minutes=may_fail_for)
            self.judged_from = min(the_next_minute, its_start_is_over)

        it_has_lasted_at = max(
            self.first_minute_begins + timedelta(minutes=may_fail_for),
            the_next_minute + timedelta(minutes=a_state - failing_more_for)
        ) + timedelta(minutes=self.using.reporting_lag_minutes)

        return _MORE_REQUESTS_FAIL_SINCE if asked_at >= it_has_lasted_at else None

    def say_the_wait(self, *, until_read_again: bool) -> None:
        """The line saying what is waited for and for how long, once
        `watch_until` has been measured.

        `until_read_again` is for a blind spot, whose minutes are waited for to be
        published again: said as a level to come down from, it promised a reading
        nobody took."""
        self.narrator.say(
            AwaitingRecovery,
            incident_id=self.narrator.incident_id,
            from_minute=to_iso(self.first_minute_begins),
            seconds_allowed=(self.watch_until - self.arrived_at).total_seconds(),
            until_read_again=until_read_again
        )


class Judge(Protocol):
    """What a wait is judged by: the rule that paged, or a window of minutes. Picked once
    for a wait, and holding what its looks have found so far."""

    def a_look(self,
               asked_at: datetime,
               buckets: list[MetricBucket] | None, /) -> Settled | None:
        """What one look settles, or `None` where another is needed. `buckets` is `None`
        where the window could not be read."""
        ...
