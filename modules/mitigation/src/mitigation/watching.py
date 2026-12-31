"""The verification wait: what the service did once a change was in force
(spec §7.3).

`trying.py` performs an action and puts it back where the wait refutes it;
this is the wait between the two, and decides nothing about either. It waits
for the change to reach the service, re-reads the service - or the rule that
paged - until a minute that wholly followed the change can be judged, and
answers with a verdict and the sentence that says why.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Literal, NamedTuple, Protocol, assert_never

from anomaly import (
    AnomalyThresholds,
    a_new_process_serves_since,
    could_hide_an_incident,
    find_onset,
    find_recovery,
    has_a_departure_in_it,
    has_a_reading_since,
    has_been_clear_since,
    has_recovered_in_part_since,
    has_recovered_since,
    has_too_little_calm_before,
    its_calm_was_read,
    minutes_failing_more_since,
    minutes_to_wait_for_a_recovery,
    persists_above_its_calm,
    rises_above_its_calm,
)
from core import Now, Sleep, said_in_its_words, the_minute, to_iso
from core.still_wanted import StillWanted
from evidence_contract import (
    THE_MEMORY_WENT_UNREAD,
    AlertRuleStanding,
    MetricBucket,
    ServiceUnderRule,
    memory_was_read_throughout,
)
from incident_events import (
    AwaitingRecovery,
    Narrator,
    RecoveryChecked,
    RetrievalUnanswered,
)
from investigation_contract import EstablishedOnset
from mitigation_contract import RESTART_SERVICE, ActionType, the_kind

from mitigation.actions import Verdict
from mitigation.arriving import HasArrived, NotArrived, when_it_arrived
from mitigation.settings import MitigationSettings

__all__ = ["Settled", "what_watching_the_service_settled"]

logger = logging.getLogger(__name__)

# How often the service is re-read while waiting for it to answer an action.
# Metrics are aggregated per minute, so a tighter interval only re-reads the
# same minutes; a looser one spends the verification budget waiting.
_SECONDS_BETWEEN_METRIC_READS = 10.0

# What a wait that measured nothing was missing, in its log line: a minute of the
# service, an evaluation of the rule that paged, or whether the change had arrived. The
# verdict's own sentence says it to a person; this says where to look.
_MISSING: Final = "missing"
_THE_METRICS: Final = "metrics"
_THE_RULE: Final = "rule"
_THE_ARRIVAL: Final = "arrival"


class Settled(NamedTuple):
    """What watching the service concluded, and why it concluded it.

    The reason travels with the verdict because one verdict is reached two ways
    that mean different things. `ESCALATED` covers a service that could not be
    read and a change the platform never applied, and an account that described
    both as "could not be read" would tell a person to go looking at a monitoring
    system when what had happened was a held rollout. So the sentence is written
    where the finding is made rather than guessed at by whoever reports it.

    `taken_back` is whether the wait ended on the change having been written over before
    it was in force. It is no longer there, so what Argus stopped for it stands for
    nothing, which is what the caller has to act on.
    """

    verdict: Literal[Verdict.CONFIRMED, Verdict.REFUTED, Verdict.ESCALATED,
                     Verdict.STOPPED]
    because: str
    taken_back: bool = False


# What a blind spot's confirmation adds where the minutes it came back to depart
# from the service's baseline: a finding of its own, beside a verdict it does not
# change (spec: unreadable-service-recovery).
_THE_RETURNED_MINUTES_DEPART = (
    ", and the minutes it came back with depart from the service's baseline - a "
    "finding of their own, which this verdict does not judge"
)

# What a wait a person ended - resolved or withdrawn - settles as, wherever in a
# pass it is asked.
_ENDED_DURING_THE_WAIT = Settled(
    Verdict.STOPPED,
    "a person ended the incident before the verification wait reached a verdict"
)

# What a wait on the rule that paged settles as where the rule was read and every
# evaluation read still spanned minutes from before the change. `ESCALATED`, not
# `REFUTED`: none of them judged anything the change did, so refuting would put
# back a change that may have worked, on a measurement nobody took.
_NO_EVALUATION_SINCE_THE_CHANGE = Settled(
    Verdict.ESCALATED,
    "no evaluation of the rule that fired covered only the time since the change "
    "before the time allowed ran out - so nothing was measured either way"
)

# What a wait settles as where the service was read before the deadline and
# could not be read from it on, for as long as a read may go unanswered.
# `ESCALATED`, not `REFUTED`: a look that landed before the deadline could have
# confirmed a recovery, but none was late enough to rule one out.
_NOT_READ_SINCE_THE_DEADLINE = Settled(
    Verdict.ESCALATED,
    "the service could not be read once the time allowed had run out, and every "
    "look before then was too early to rule a recovery out - so nothing was "
    "measured either way"
)

# The same, on the rule's path: an evaluation since the change was read before
# the deadline, and the rule could not be read from it on.
_RULE_NOT_READ_SINCE_THE_DEADLINE = Settled(
    Verdict.ESCALATED,
    "the rule that fired could not be read once the time it allows had run out, "
    "and every evaluation before then was too early to rule its stopping out - "
    "so nothing was measured either way"
)

# The rule was read, and went on answering by an evaluation from before the one its
# deadline waits for: that can confirm the change and never refute it, whatever the rule
# last measured of a service that has gone since.
_NOT_EVALUATED_BY_THE_DEADLINE = Settled(
    Verdict.ESCALATED,
    "the rule that fired was not evaluated again by the end of the time it allows, and "
    "every evaluation before then was too early to rule its stopping out - so nothing "
    "was measured either way"
)

# The rule measured the service normal since the change, on what a minute of the service
# would have made a confirmation, and was firing again by its deadline. `ESCALATED`, not
# `REFUTED`: the change may have worked and something else gone wrong since.
_FIRED_AGAIN_WITH_NO_MINUTE_READ_WHILE_QUIET = Settled(
    Verdict.ESCALATED,
    "the rule that fired stopped firing after the change and then fired again, and no "
    "minute of the service could be read while it was quiet - so whether the change "
    "helped could not be told"
)

# The same of a rule that found no data, where minutes of the service were read and not
# the last it would have reported by then: the change may have taken away what the rule
# counts, or the service may have been away.
_FIRED_AGAIN_AFTER_FINDING_NO_DATA = Settled(
    Verdict.ESCALATED,
    "the rule that fired found no data after the change and then fired again, and "
    "whether the service was still reporting when it found none could not be told - so "
    "neither could whether the change helped"
)

# Where the rule was read and measured nothing of the service, which to say it could not
# be read would deny. The first is of the whole time since the change, whatever the rule
# measured from before it; the second, of a rule that measured the service since.
_NOTHING_MEASURED_BY_THE_RULE = Settled(
    Verdict.ESCALATED,
    "the rule that fired measured nothing of the service since the change before the "
    "time allowed ran out - so nothing was measured either way"
)
_NOTHING_MEASURED_BY_THE_RULE_SINCE_THE_DEADLINE = Settled(
    Verdict.ESCALATED,
    "the rule that fired measured nothing of the service once the time it allows had "
    "run out, and every evaluation before then was too early to rule its stopping out "
    "- so nothing was measured either way"
)

# The rule stopped firing for want of data, or on what it may have measured before the
# change, and no minute of the service was read either: it says the same of a service
# that came back and of one that stopped reporting.
_NO_MINUTE_SINCE_THE_CHANGE = Settled(
    Verdict.ESCALATED,
    "the rule that fired stopped firing, but no minute of the service could be read "
    "since the change - so whether it recovered or only stopped reporting could not "
    "be told"
)

# The same of a rule that found no data, where minutes of the service were read and not
# the last it would have reported by then.
_NOT_KNOWN_TO_BE_REPORTING_WHEN_THE_RULE_FOUND_NO_DATA = Settled(
    Verdict.ESCALATED,
    "the rule that fired found no data after the change, and whether the service was "
    "still reporting when it was last evaluated could not be told - so neither could "
    "whether it had recovered"
)

# What a wait settles as where the metrics cannot say what the change did, though
# the service was read throughout. `ESCALATED`, not `REFUTED`, in each: refuting
# strikes the explanation off and puts the change back, and none of these windows
# holds the evidence that would take.
#
# Too little of the window is from before the incident to say what is usual, and
# the incident is half of it or more: it has pushed the calm out, or the metrics
# began not long before it did.
_NOTHING_LEFT_TO_COMPARE_WITH = Settled(
    Verdict.ESCALATED,
    "the metrics hold too few minutes from before the incident began to say what "
    "is usual for this service - so whether the change helped could not be told"
)

# The metrics showed the incident when it was dated, and no longer do.
_THE_INCIDENT_IS_LOST_FROM_THE_WINDOW = Settled(
    Verdict.ESCALATED,
    "the metrics showed this incident when it was investigated, and nothing in "
    "the minutes read now stands out from the rest - so whether the change "
    "helped could not be told"
)

# Something moved, and none of it above where the service stood before the
# incident: that stretch was itself unsettled.
_AS_UNSETTLED_BEFORE_THE_INCIDENT = Settled(
    Verdict.ESCALATED,
    "the service was as unsettled in the minutes before the incident as it has "
    "been during it, so there was no usual level to compare with - and whether "
    "the change helped could not be told"
)

# Nothing departed, on a service whose error rate moves so far by itself - for want of
# requests, mostly - that a fault need not have.
_AN_INCIDENT_COULD_BE_HIDDEN = Settled(
    Verdict.ESCALATED,
    "the service's error rate moves too far by itself, from one minute to the next, "
    "to show whether it was failing - so whether the change helped could not be told"
)

# Every minute since the change was clear, and an incident still going on this
# service would show as many by luck.
_CLEAR_FOR_TOO_FEW_MINUTES = Settled(
    Verdict.ESCALATED,
    "every minute since the change was clear, but there were too few of them to "
    "tell a recovery from luck when the verification wait ran out - so whether "
    "the change ended the incident could not be told"
)

# Part of what was wrong went with the change, and part has not. What has not may
# be the incident going on or the level this service now runs at, and the two look
# the same in a window.
_ONLY_PART_CAME_BACK = Settled(
    Verdict.ESCALATED,
    "part of what was wrong cleared once the change was made, and part was still "
    "above its usual level when the verification wait ran out - so whether the "
    "change ended the incident could not be told"
)

# More of the service's requests fail since the change than before it, whatever else came
# back. `REFUTED`, not `ESCALATED`: what the change left is worse than what it found, and
# putting it back is what ends that.
_MORE_REQUESTS_FAIL_SINCE = Settled(
    Verdict.REFUTED,
    "more of the service's requests have been failing since the change than before it"
)

# How many minutes a new process may fail more requests than the one before it did - its
# pools empty, its caches cold - before that is taken for what the change did. A choice and
# not a measurement: as far back as most paging rules look, so a start that fails for
# longer pages by itself.
_A_NEW_PROCESS_MAY_FAIL_FOR: Final = 5

# The longest a rule that paged is given to say whether a change helped. A rule may look
# back for days, or go on firing for as long once it clears, and a change that did not help
# stays in place, with nothing else tried, until something says so. A choice and not a
# measurement: a rule over a quarter of an hour, evaluated every minute, has its time
# within it, and so has the longest wait the levels ask for.
LONGEST_WATCHED_BY_A_RULE: Final = timedelta(minutes=20)

# What a verdict of the levels adds where they judged in the rule's place.
_THE_RULE_NEEDED_LONGER: Final = (
    f" - judged by the service's own metrics, since the rule that fired could still be "
    f"firing {LONGEST_WATCHED_BY_A_RULE // timedelta(minutes=1)} minutes after a change "
    f"that worked"
)


def what_watching_the_service_settled(fetch_metrics: Callable[[], list[MetricBucket]],
                                      has_arrived: HasArrived,
                                      *,
                                      now: Now,
                                      sleep: Sleep,
                                      still_wanted: StillWanted,
                                      settings: MitigationSettings,
                                      reporting_lag_minutes: int,
                                      thresholds: AnomalyThresholds,
                                      action_type: ActionType,
                                      a_dependency_was_restarted: bool,
                                      acted_from: datetime,
                                      narrator: Narrator,
                                      onset: datetime | None,
                                      read_the_rule: (
                                          Callable[[], AlertRuleStanding] | None
                                      ),
                                      incident_began: EstablishedOnset | None) -> Settled:
    """What the service did once the change was in force, within the time the
    recovery it is waiting for needs.

    Two questions rather than one, and which of them decides is read off the
    window rather than off the incident's mode. Where the minutes an incident is
    about were never published, the action was taken to restore the *sight* of the
    service, and what answers it is readings existing again - not readings sitting
    at a baseline, because a window nobody could read has no baseline to return to.
    Everywhere else the levels decide - except where `read_the_rule` is given,
    and then the rule that paged decides before either question is asked, and
    the window dates the recovery and says that the service still reports.

    The distinction is drawn over the span between the onset and the action, which
    is historical and settled by the time this runs. Asked of the minutes *after*
    the action instead it would answer the same for every incident on the first
    pass - no minute has finished yet - and asked of the window as a whole it would
    be overturned by the readings the action itself brought back, which arrive
    within the minute.

    Where that span ends is `acted_from`, when the action's claim was written:
    the latest moment known to come before the write was sent, on the walk's own
    clock as the arrival and the deadlines are - never the moment its answer
    came back. The call can straddle a minute, and the service restores its rows
    from its own minute of the change: dated by the answer, that minute counted
    as before the action, the rows the action brought back read as the sight
    having been there all along, and a blind spot was refuted on its first look
    for a window that never departed. Everything after the action - the first
    minute a verdict is read from, the deadlines - is still dated by the change
    arriving.

    An onset of `None` is every incident whose onset was measured rather than
    stated, and a measured onset means the window held a departure to measure it
    from. So the question does not arise there, and it is vacuous wherever an
    incident was dated and watched - silent data corruption among them, whose
    window carries every minute and merely holds them flat.

    An onset nobody handed over would read exactly as that `None` does, and a
    blind spot would then be judged on levels it does not have with nothing
    anywhere saying so. So it is required here and in what the Mitigator is
    asked with (`IncidentWaitedOn`): `None` is said by a caller that knows the
    incident, never by one that forgot.

    How long it is given is read off the service's own window rather than
    configured - `_when_a_recovery_would_have_shown` - or, where the rule that
    paged judges, off the rule - `_when_the_rule_would_have_resolved`. A picked
    figure is wrong in both directions at once. The one that is picked is the most a
    rule is given, `LONGEST_WATCHED_BY_A_RULE`: a rule that asks for longer may still
    confirm the change before then, and never refutes it; from then on the levels judge,
    as they do for an alert that names no rule, and the verdict says that they did.

    Whether that time has run out is asked of when each look was asked for, not
    of when it answered. A look carries the service as it stood when it was
    asked, so one asked in time and answered late is a look the wait was owed.
    Judged by its arrival, a shop slow to answer settled the wait on a window
    from before the minute the verdict is read from had begun, and a rollback
    that worked was put back.

    `REFUTED` on expiry rather than an error, because that is a real answer
    about the world: the action was taken, the service was looked at, and it did
    not visibly help in the time it was given. Calling it an error would route an
    incident to a human over what is ordinary evidence against a hypothesis.

    `ESCALATED` where the window ran out with the service never once read. That
    is the same expiry and the opposite finding: the first is a measurement that
    went against the hypothesis, this is no measurement at all, and only one of
    them is evidence.

    And where the service was read and its window cannot say: a recovery is
    measured from the calm before `incident_began`, and an incident that has
    pushed that calm out of the window, or was never above it, leaves nothing to
    measure one from. Nor can a window say of a service only part of which came
    back, at the deadline, whether the rest is the incident or its new normal.

    `REFUTED` too where more of the service's requests fail since the change than
    before it, by the rule and by the levels alike and whatever else came back:
    a change that ended a slowdown and left most requests failing made it worse.

    And a look is owed at the deadline, not only before it. The deadline is where
    the minutes a recovery would show in have all been reported, so a look before
    it can confirm one but is too early to rule one out - and a refutation read
    off the last of them, because the look at the deadline timed out, put back
    a change whose recovery the next look would have read. So a look that fails
    from the deadline on is taken again, for as long as a read may go unanswered
    (`mitigation_verification_timeout_seconds`); the look that lands decides, and
    where none does it is `ESCALATED`, since nothing measured what the change
    did. The rule's path owes the same look: its deadline is the evaluation from
    which a rule still firing rules its stopping out, and an evaluation before
    it can confirm the change but not refute it. So where the evaluation read is one
    the rule should have replaced by then, it is read again for as long, and one it
    never replaced is `ESCALATED`. An evaluation that measured nothing of the service
    is a look that failed. So is one that may be saying what it measured before the
    change, while no minute of the service has been read since, and one that is normal
    for want of data, unless the service was still reporting when it was evaluated: it
    may have gone, or have been away. And a rule that measured it normal so and is
    firing by its deadline is `ESCALATED`: the change may have worked, and something
    else gone wrong since. So is one that was normal for want of data so, where any
    minute since the change had been read. With none read it measured nothing then, so
    its firing is the first it measured since the change, and refutes.

    Nor does a read of whether the change has arrived end the walk where it
    fails: it costs its pass, as a read of the service does, and the wait for the
    change still ends at the configured bound.

    `STOPPED` where a person ended the incident while this was waiting. The
    loop already wakes every ten seconds to re-read the metrics, so asking here
    costs nothing and ends the wait within one interval of the ending rather than
    at the end of a window nobody is waiting for.

    Each look is said through `narrator`. This is the one stretch of an incident
    where Argus is doing something and has nothing to show for it yet, and a
    page that went quiet here would read as a page that had stopped.
    """
    started_at = now()
    # What bounds the stretch where nothing has been measured: the change still
    # arriving, or a service that will not answer a read. How long to *watch* is
    # read off the window below, and until a window has come back there is
    # nothing to read it off - the only facts are that an action was taken and
    # that nothing has answered, and a configured figure is all either of them
    # supports. The same figure bounds the looks owed at the deadline: a look
    # that fails there is a service that will not answer a read, again.
    a_read_may_go_unanswered_for = timedelta(
        seconds=settings.mitigation_verification_timeout_seconds
    )
    nothing_measured_by = started_at + a_read_may_go_unanswered_for

    arrived_at = _when_the_change_reached_the_service(
        has_arrived, now, sleep, still_wanted, started_at, nothing_measured_by
    )

    if isinstance(arrived_at, Settled):
        return arrived_at

    # The first minute that wholly followed the change being in force. Dated from the
    # arrival rather than from the call, because the minutes before a change reaches the
    # last replica are minutes the code it replaced was serving - and the minute the
    # action itself fell inside is aggregated over seconds either side of it, which can
    # only blur the two states together.
    first_minute_begins = (arrived_at + timedelta(minutes=1)).replace(
        second=0, microsecond=0
    )

    wait = _Wait(
        still_wanted=still_wanted,
        thresholds=thresholds,
        narrator=narrator,
        incident_began=incident_began,
        acted_from=acted_from,
        arrived_at=arrived_at,
        first_minute_begins=first_minute_begins,
        a_read_may_go_unanswered_for=a_read_may_go_unanswered_for,
        reporting_lag_minutes=reporting_lag_minutes,
        watch_until=nothing_measured_by,
        judged_from=first_minute_begins,
        a_dependency_was_restarted=a_dependency_was_restarted
    )
    # An incident paged by a rule watching a series is judged by that rule. It
    # defines what is acceptable for the service, and it sees what one window of
    # minutes cannot: a flap with no rhythm hands the levels a clear minute, and a
    # rule looking back far enough goes on firing. So an action the rule judges in
    # the time it may have gets no verdict from the levels, and the window is read on
    # that path only to date the recovery, and to see that the service still reports.
    by_the_window = _ByTheWindow(wait, action_type, onset)
    judge: _Judge = (
        _ByTheRule(wait, read_the_rule, by_the_window)
        if read_the_rule is not None else
        by_the_window
    )

    while True:
        # Asked before each look rather than only after it. A walk somebody
        # stopped has been answered, and a look taken after that - announced on
        # the first pass, and posted to Slack - tells them Argus is still at it.
        if not still_wanted():
            return _ENDED_DURING_THE_WAIT

        # What every deadline below is held to, read once for the whole look and
        # before any of it is asked.
        asked_at = now()

        # A read that cannot be taken costs this pass and nothing more. The loop
        # is already a poll against a deadline, so a reading that did not arrive
        # is the one kind of failure it is built to absorb - and the alternative
        # was the whole incident: nothing above this catches it, so the walk
        # stopped mid-action, no verdict was recorded, and the incident kept
        # whatever status it was walking under.
        buckets: list[MetricBucket] | None
        unanswered: Exception | None = None
        try:
            buckets = fetch_metrics()
        except Exception as error:
            logger.warning("metrics could not be read", exc_info=True)
            buckets = None
            unanswered = error

        # And asked again once the read is back, before anything is said. A read
        # on a fast clock is long enough for the stop to land inside it, and
        # whatever this pass says next - that the read went unanswered, the
        # wait, what the look found - would be said after the person was
        # answered.
        if not still_wanted():
            return _ENDED_DURING_THE_WAIT

        if unanswered is not None:
            narrator.say(
                RetrievalUnanswered,
                incident_id=narrator.incident_id,
                what_was_asked="the service's metrics",
                because=said_in_its_words(unanswered),
                minute=to_iso(first_minute_begins)
            )

        settled = judge.a_look(asked_at, buckets)

        if settled is not None:
            return settled

        sleep(_SECONDS_BETWEEN_METRIC_READS)


@dataclass(frozen=True)
class _AnEvaluationOfTheRule:
    """What one evaluation of the rule that paged says of the change."""

    standing: AlertRuleStanding
    stopped_firing: bool
    # Only an evaluation whose whole range followed the change says
    # anything about it; one that began before may have caught a lull the
    # action had no part in. So a look at one that began before has judged
    # nothing yet, firing or quiet. Said as still at the incident's level,
    # a look a second after a revert was read as the verdict.
    followed_the_change: bool
    # Quiet, on what a minute of the service is still needed to confirm.
    a_minute_is_owed: bool

    @property
    def resolved(self) -> bool:
        """The rule stopped firing for what the change did, which confirms it."""
        return self.followed_the_change and self.stopped_firing and not self.a_minute_is_owed

    @property
    def went_unconfirmed(self) -> bool:
        """Quiet since the change, and nothing read to confirm it with."""
        return self.followed_the_change and self.a_minute_is_owed

    @property
    def the_next_is_due_at(self) -> datetime:
        """When the evaluation after this one is due."""
        return self.standing.evaluated_at + timedelta(seconds=self.standing.interval_seconds)


@dataclass
class _Wait:
    """One wait for the service to answer a change in force, as both judges use it: what
    it was handed, which stays as it was, and the two moments its judge moves on.

    Whether to look again is the front's loop's; what a look settles is the judge's,
    which holds this. It does not know which of the two that is.
    """

    still_wanted: StillWanted
    thresholds: AnomalyThresholds
    narrator: Narrator
    incident_began: EstablishedOnset | None
    acted_from: datetime
    arrived_at: datetime
    first_minute_begins: datetime
    a_read_may_go_unanswered_for: timedelta
    # How long after a minute ends the metrics source reports it.
    reporting_lag_minutes: int
    # When to stop watching: the configured bound while nothing has been
    # measured, and the judge's own answer from the first reading that comes
    # back.
    watch_until: datetime
    # The first minute a recovery is looked for in: the first that wholly followed the
    # change, or the one after the last a new process failed more in as it started, which
    # is over in `_A_NEW_PROCESS_MAY_FAIL_FOR`.
    judged_from: datetime
    # Whether the change was a restart of another service than the one watched, whose
    # own process it leaves as it was - and which its minutes say nothing about.
    a_dependency_was_restarted: bool

    @property
    def began(self) -> datetime | None:
        """The minute the incident is dated from, however it is known - what
        its calm is read from before, and no recovery is dated before."""
        return self.incident_began.minute if self.incident_began is not None else None

    @property
    def acted_in(self) -> datetime:
        """The minute the change was made in, which its answer may follow by one."""
        return the_minute(self.acted_from)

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
            buckets, self.first_minute_begins, self.thresholds,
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
            return _ENDED_DURING_THE_WAIT

        a_state = self.thresholds.persistence_minutes
        may_fail_for = a_state
        the_next_minute = buckets[-1].bucket_id + timedelta(minutes=1)

        if self.a_dependency_was_restarted or a_new_process_serves_since(
            buckets, self.first_minute_begins, self.acted_in
        ):
            may_fail_for = _A_NEW_PROCESS_MAY_FAIL_FOR
            its_start_is_over = self.first_minute_begins + timedelta(minutes=may_fail_for)
            self.judged_from = min(the_next_minute, its_start_is_over)

        it_has_lasted_at = max(
            self.first_minute_begins + timedelta(minutes=may_fail_for),
            the_next_minute + timedelta(minutes=a_state - failing_more_for)
        ) + timedelta(minutes=self.reporting_lag_minutes)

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


class _Judge(Protocol):
    """What a wait is judged by: the rule that paged, or a window of minutes. Picked once
    for a wait, and holding what its looks have found so far."""

    def a_look(self,
               asked_at: datetime,
               buckets: list[MetricBucket] | None, /) -> Settled | None:
        """What one look settles, or `None` where another is needed. `buckets` is `None`
        where the window could not be read."""
        ...


@dataclass
class _ByTheRule:
    """Judges a change by whether the rule that paged stopped firing for what the change
    did."""

    wait: _Wait
    read_the_rule: Callable[[], AlertRuleStanding]
    # What judges in the rule's place once it has had the longest it may have.
    by_the_window: _ByTheWindow
    # Whether a rule still firing at the deadline rules nothing out, because the
    # deadline is that longest and not the rule's own.
    the_rule_needs_longer: bool = False
    # Whether the rule that paged was ever read, and whether any evaluation read
    # covered only the time since the change. The second is what decides what
    # running out of time means: an evaluation over minutes from before the change
    # judged nothing the change did, so a wait that read only those measured nothing.
    the_rule_was_read: bool = False
    an_evaluation_since_the_change_was_read: bool = False
    # The minutes that wholly followed the change, of those any look read. With none, a
    # rule gone quiet on what it may have measured before the change confirms nothing.
    # One quiet for want of data confirms only with the last the service would have
    # reported by its evaluation among them.
    the_minutes_read_since_the_change: set[datetime] = field(default_factory=set)
    # Whether the rule ever measured the service normal over the time since the change
    # with no such minute read, which confirmed nothing then and keeps a rule firing
    # afterwards from refuting the change.
    a_measured_normal_went_unconfirmed: bool = False
    # The same of a rule that found no data, where minutes had been read and not the last
    # the service would have reported by then.
    finding_no_data_went_unconfirmed: bool = False
    # When a look last read the rule and found it measured nothing of the service, which
    # a wait that settles nothing says in place of a rule that could not be read.
    the_rule_measured_nothing_at: datetime | None = None
    # What the rule last answered, and when the look that read it was asked for: what a
    # wait whose last reads of the rule failed settles by.
    the_rule_last_answered: tuple[datetime, AlertRuleStanding] | None = None

    def a_look(self,
               asked_at: datetime,
               buckets: list[MetricBucket] | None, /) -> Settled | None:
        """What one look settles where the rule that paged judges: a verdict,
        or `None` while the rule is still to be read again.

        The window dates the recovery on this path, and says that the service still
        reports where the rule's having stopped firing does not. One that could not be
        read costs what it would have said: the rule is still asked, and its deadline
        still decides.

        A rule that needs longer than it may have is asked until then, and the levels
        after."""
        if buckets is not None:
            self.by_the_window.is_read_beside_the_rule(buckets)

        if self.the_rule_needs_longer and asked_at >= self.wait.deadline:
            return self.judged_in_the_rules_place(asked_at, buckets)

        return self.judged_by_the_rule(asked_at, buckets if buckets is not None else [])

    def judged_in_the_rules_place(self,
                                  asked_at: datetime,
                                  buckets: list[MetricBucket] | None) -> Settled | None:
        """What the levels settle once the rule has had the longest it may have, saying
        that they did - or `None` while a look is still owed."""
        settled = self.by_the_window.a_look(asked_at, buckets)

        if settled is None or settled.verdict is Verdict.STOPPED:
            return settled

        return settled._replace(because=settled.because + _THE_RULE_NEEDED_LONGER)

    def judged_by_the_rule(self,
                           asked_at: datetime,
                           buckets: list[MetricBucket]) -> Settled | None:
        """What one look settles where the rule that paged judges: a
        verdict, or `None` while the rule is still to be read again.

        More requests failing since the change outranks the rule, read or not: it
        may watch another series, and says nothing of that."""
        failing_more_for = self.wait.minutes_failing_more(buckets)
        self.the_minutes_read_since_the_change.update(
            bucket.bucket_id for bucket in buckets
            if bucket.bucket_id >= self.wait.first_minute_begins
        )

        try:
            standing = self.read_the_rule()
        except Exception as rule_unanswered:
            logger.warning("alert rule could not be read", exc_info=True)

            return self.after_the_rule_went_unread(
                asked_at, buckets, failing_more_for,
                what_was_asked="the alert rule that fired",
                because=said_in_its_words(rule_unanswered)
            )

        self.the_rule_last_answered = asked_at, standing
        evaluation = self.what_the_rule_says(standing)

        if evaluation is None:
            logger.warning("alert rule measured nothing of the service",
                           extra={"rule": standing.rule})
            self.the_rule_measured_nothing_at = asked_at

            return self.after_the_rule_went_unread(
                asked_at, buckets, failing_more_for,
                what_was_asked="what the alert rule that fired says of the service",
                because=standing.unmeasured_because
            )

        if not self.wait.still_wanted():
            return _ENDED_DURING_THE_WAIT

        if not self.the_rule_was_read:
            # Read off the rule once, as the metrics' deadline is read off
            # the first window: how far back it looks, plus one evaluation or
            # as long as it may say what it last measured of a service gone,
            # plus how long it keeps firing, plus the source's lag. And no longer
            # than a rule may have.
            it_would_have_resolved_by = _when_the_rule_would_have_resolved(
                self.wait.arrived_at, standing,
                reporting_lag_minutes=self.wait.reporting_lag_minutes
            )
            the_longest_it_may_have = self.wait.arrived_at + LONGEST_WATCHED_BY_A_RULE
            self.the_rule_needs_longer = it_would_have_resolved_by > the_longest_it_may_have
            self.wait.watch_until = min(it_would_have_resolved_by, the_longest_it_may_have)

            self.wait.say_the_wait(until_read_again=False)

        self.keep_what_the_rule_said(evaluation)

        if failing_more_for:
            return self.wait.judged_by_what_fails_since(asked_at, buckets, failing_more_for)

        came_back_at = (
            find_recovery(buckets, self.wait.thresholds, since=self.wait.began)
            if evaluation.resolved else None
        )

        self.wait.narrator.say(
            RecoveryChecked,
            incident_id=self.wait.narrator.incident_id,
            minute=to_iso(self.wait.first_minute_begins),
            recovered=evaluation.resolved,
            recovered_minute=to_iso(came_back_at) if came_back_at is not None else None,
            saw_no_minute=not evaluation.followed_the_change or evaluation.a_minute_is_owed
        )

        if not self.wait.still_wanted():
            return _ENDED_DURING_THE_WAIT

        if evaluation.resolved:
            return Settled(Verdict.CONFIRMED, "the rule that fired stopped firing")

        return self.settled_at_the_rules_deadline(asked_at, evaluation)

    def what_the_rule_says(self, standing: AlertRuleStanding) -> _AnEvaluationOfTheRule | None:
        """What this evaluation says of the change - `None` where the rule measured
        nothing of the service, which is a look that failed."""
        # Matched rather than compared: another answer taken for a rule still firing
        # would put back a change that may have worked.
        match standing.service_is:
            case ServiceUnderRule.NORMAL:
                # Quiet it may have measured before the change is not yet a recovery: the
                # service may have stopped reporting since. Any minute since will do, not
                # the last by its evaluation: a wrong answer here needs a rule already
                # quiet as the change arrived, and such a rule is taken at its word
                # whatever the service does, so asking for that one would not make the
                # verdict reliable.
                stopped_firing = True
                a_minute_is_owed = (
                    not self.the_minutes_read_since_the_change
                    and _may_have_been_measured_before(self.wait.arrived_at, standing)
                )
            case ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA:
                # Quiet over a service not known to be still reporting is not yet a
                # recovery: it may have gone, or have been away and come back as it was.
                stopped_firing = True
                a_minute_is_owed = not self.the_service_still_reported_at(
                    standing.evaluated_at
                )
            case ServiceUnderRule.NOT_NORMAL:
                stopped_firing, a_minute_is_owed = False, False
            case ServiceUnderRule.NOT_MEASURED:
                return None
            case _:
                assert_never(standing.service_is)

        # Where what it looked at began.
        its_range_began = standing.evaluated_at - timedelta(seconds=standing.range_seconds)

        return _AnEvaluationOfTheRule(
            standing=standing,
            stopped_firing=stopped_firing,
            followed_the_change=its_range_began >= self.wait.arrived_at,
            a_minute_is_owed=a_minute_is_owed
        )

    def keep_what_the_rule_said(self, evaluation: _AnEvaluationOfTheRule) -> None:
        """Moves on what the wait remembers of the rule, which is what its deadline
        settles by where no evaluation confirmed the change."""
        self.the_rule_was_read = True

        if evaluation.followed_the_change:
            self.an_evaluation_since_the_change_was_read = True

        if not evaluation.went_unconfirmed:
            return

        if evaluation.standing.service_is is ServiceUnderRule.NORMAL:
            self.a_measured_normal_went_unconfirmed = True
        elif (evaluation.standing.service_is is ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA
                and self.the_minutes_read_since_the_change):
            self.finding_no_data_went_unconfirmed = True

    def settled_at_the_rules_deadline(self,
                                      asked_at: datetime,
                                      evaluation: _AnEvaluationOfTheRule) -> Settled | None:
        """What a look that confirmed nothing settles once the rule's time has run
        out - `None` before that, and while the look owed at the deadline still is. And
        `None` of a rule that needs longer than it may have, which rules nothing out."""
        if asked_at < self.wait.deadline or self.the_rule_needs_longer:
            return None

        # The evaluation the deadline waits for may still be on its way as the look at
        # the deadline is taken, and the one before it rules nothing out. Asked first:
        # the one on its way may be the first since the change.
        another_was_due = evaluation.the_next_is_due_at <= self.wait.deadline
        a_look_is_still_owed = self.wait.a_look_is_still_owed_at(asked_at)

        if another_was_due and a_look_is_still_owed:
            return None

        if not self.an_evaluation_since_the_change_was_read:
            logger.warning("nothing was measured before the deadline",
                           extra={_MISSING: _THE_RULE})
            return _NO_EVALUATION_SINCE_THE_CHANGE

        # The look owed at the deadline, still owed: the minute may be late.
        if evaluation.went_unconfirmed:
            if a_look_is_still_owed:
                return None

            return self.unconfirmed_to_the_end(evaluation)

        if another_was_due:
            return self.not_evaluated_by_the_deadline()

        # Asked first: a minute was read by then, which the other says there was not.
        if self.finding_no_data_went_unconfirmed:
            return _FIRED_AGAIN_AFTER_FINDING_NO_DATA

        if self.a_measured_normal_went_unconfirmed:
            return _FIRED_AGAIN_WITH_NO_MINUTE_READ_WHILE_QUIET

        return Settled(
            Verdict.REFUTED,
            "the rule that fired was still firing when the time it "
            "allows ran out"
        )

    def unconfirmed_to_the_end(self, evaluation: _AnEvaluationOfTheRule) -> Settled:
        """What a rule that went quiet, last read by `evaluation`, settles where nothing was
        read to confirm it with."""
        # The metrics where no minute since the change was read, or where the rule
        # was evaluated as late as its deadline waits for: what is missing then is
        # a minute of the service.
        another_was_due = evaluation.the_next_is_due_at <= self.wait.deadline
        the_rule_is_missing = another_was_due and bool(self.the_minutes_read_since_the_change)
        logger.warning(
            "nothing was measured after the deadline",
            extra={_MISSING: _THE_RULE if the_rule_is_missing else _THE_METRICS}
        )

        return (
            _NOT_KNOWN_TO_BE_REPORTING_WHEN_THE_RULE_FOUND_NO_DATA
            if self.the_minutes_read_since_the_change else
            _NO_MINUTE_SINCE_THE_CHANGE
        )

    def not_evaluated_by_the_deadline(self) -> Settled:
        """What a rule still read by an evaluation before the one its deadline waits for
        settles."""
        logger.warning("nothing was measured after the deadline", extra={_MISSING: _THE_RULE})

        return _NOT_EVALUATED_BY_THE_DEADLINE

    def settled_by_the_rules_last_answer(self) -> Settled | None:
        """What a wait whose last reads of the rule failed settles by what the rule answered
        since the deadline: a person's to judge, in the words the same answer has where the
        last read is it - or `None` where the rule answered at no such look, or its answer
        does not say what was missing.

        Never the deadline's own judgement: a quiet answer whose minute was read only after
        it would be taken there for a rule still firing, and the change refuted."""
        evaluation = self.the_rule_since_the_deadline()

        if evaluation is None or evaluation.resolved:
            return None

        if evaluation.went_unconfirmed:
            return self.unconfirmed_to_the_end(evaluation)

        if (self.an_evaluation_since_the_change_was_read
                and evaluation.the_next_is_due_at <= self.wait.deadline):
            return self.not_evaluated_by_the_deadline()

        return None

    def the_rule_since_the_deadline(self) -> _AnEvaluationOfTheRule | None:
        """What the rule last answered at a look from the deadline on, held against every
        minute read by now - `None` where it answered at none, or measured nothing."""
        if self.the_rule_last_answered is None:
            return None

        answered_at, standing = self.the_rule_last_answered

        return self.what_the_rule_says(standing) if answered_at >= self.wait.deadline else None

    def the_service_still_reported_at(self, evaluated_at: datetime) -> bool:
        """Whether the last minute that was over and reported at `evaluated_at` wholly
        followed the change and is among those any look read.

        An earlier one says only that the service reported once, and a later one may have
        begun before a service that was away came back."""
        # A minute is named by its beginning, so it is over a minute after that.
        the_last_one_began = evaluated_at - timedelta(
            minutes=1 + self.wait.reporting_lag_minutes
        )

        return the_minute(the_last_one_began) in self.the_minutes_read_since_the_change

    def after_the_rule_went_unread(self,
                                   asked_at: datetime,
                                   buckets: list[MetricBucket],
                                   failing_more_for: int,
                                   *,
                                   what_was_asked: str,
                                   because: str) -> Settled | None:
        """What one look settles that learned nothing from the rule of the service -
        the read failed, or the rule measured nothing of it, `what_was_asked` and
        `because` saying which: a verdict, or `None` while a look is still owed."""
        # Asked after the rule's read for the reason it is asked after
        # the window's.
        if not self.wait.still_wanted():
            return _ENDED_DURING_THE_WAIT

        self.wait.narrator.say(
            RetrievalUnanswered,
            incident_id=self.wait.narrator.incident_id,
            what_was_asked=what_was_asked,
            because=because,
            minute=to_iso(self.wait.first_minute_begins)
        )

        if failing_more_for:
            return self.wait.judged_by_what_fails_since(asked_at, buckets, failing_more_for)

        # Never refuted on a failed read. An evaluation read before the
        # deadline could have confirmed the change, but one still firing
        # was too early to rule its stopping out - and refuting on it
        # puts the change back on a measurement nobody took.
        # The look owed is one from the deadline on, asked again as the
        # levels' is.
        if asked_at >= self.wait.deadline and not self.the_rule_was_read:
            logger.warning("nothing was measured before the deadline",
                           extra={_MISSING: _THE_RULE})

            if self.the_rule_measured_nothing_at is not None:
                return _NOTHING_MEASURED_BY_THE_RULE

            return Settled(
                Verdict.ESCALATED,
                "the rule that fired could not be read once before "
                "the time allowed ran out - so nothing was measured "
                "either way"
            )

        if not self.wait.a_look_is_still_owed_at(asked_at):
            # Asked first: a rule that answered since the deadline was read, and the
            # read that failed last is not what was missing.
            settled = self.settled_by_the_rules_last_answer()

            if settled is not None:
                return settled

            logger.warning("nothing was measured after the deadline",
                           extra={_MISSING: _THE_RULE})

            if not self.an_evaluation_since_the_change_was_read:
                # Asked first: an evaluation that measured nothing may well have
                # covered only the time since the change.
                return (
                    _NOTHING_MEASURED_BY_THE_RULE
                    if self.the_rule_measured_nothing_at is not None else
                    _NO_EVALUATION_SINCE_THE_CHANGE
                )

            return (
                _NOTHING_MEASURED_BY_THE_RULE_SINCE_THE_DEADLINE
                if (self.the_rule_measured_nothing_at is not None
                    and self.the_rule_measured_nothing_at >= self.wait.deadline) else
                _RULE_NOT_READ_SINCE_THE_DEADLINE
            )

        return None


@dataclass
class _ByTheWindow:
    """Judges a change by the service's own minutes: whether the readings came back, the
    action's receipt answers, or the service left the incident's level."""

    wait: _Wait
    action_type: ActionType
    onset: datetime | None
    # Whether the service was ever actually looked at. What running out of time
    # means depends entirely on it: a window that ran out having read the shop
    # and found it still bad is a refutation, and a window that ran out having
    # read nothing is not a verdict at all.
    anything_was_read: bool = False
    # Whether this incident's own minutes were ever published, which decides whether
    # their coming back is the answer, or the level they came back at. `None` until a
    # read answers, because it is measured from a window rather than declared by a
    # caller.
    the_sight_was_absent: bool | None = None
    # Whether the wait, measured off the first window that answered, is still to
    # be said - which it is before the first verdict read off the minutes it
    # names, and not at all where that look settles on no minute.
    the_wait_is_owed: bool = False

    @property
    def the_metrics_dated_it(self) -> bool:
        """Whether the incident's minute was measured, and so whether a level
        moved in it: the other grades say no judged series did."""
        return (self.wait.incident_began is not None
                and self.wait.incident_began.how_known.is_from_the_metrics)

    def a_look(self,
               asked_at: datetime,
               buckets: list[MetricBucket] | None, /) -> Settled | None:
        """What one look settles where the levels judge - a window that never
        departed, a receipt, readings returning: a verdict, or `None` while a
        look is still owed. `buckets` is `None` where the window could not be
        read."""
        if buckets is None:
            return self.after_an_unanswered_read(asked_at)

        if not self.anything_was_read:
            self.measure_the_first_window(buckets)

        self.anything_was_read = True

        return self.judged_by_the_window(asked_at, buckets)

    def is_read_beside_the_rule(self, buckets: list[MetricBucket]) -> None:
        """Keeps what a window read while the rule judges says once and for all: that the
        service was read, and whether its minutes were. The wait's length and its line
        are the rule's, so neither is measured off it."""
        self.anything_was_read = True
        self.measure_the_sight(buckets)

    def after_an_unanswered_read(self, asked_at: datetime) -> Settled | None:
        """What a look whose window could not be read settles, where the
        levels judge: no verdict, or `None` while a look is still owed.

        The deadline still decides, and it is held to the moment this look was
        asked, as an answered one is. A failure asked for in time is owed the
        look after it, as a late answer would have been."""
        # What it decides, though, is not `REFUTED` where nothing was ever
        # read. That word means the explanation was tested and did not hold,
        # and acting on it undoes the change and strikes the candidate off -
        # so a mitigation that worked would be reversed, the service broken
        # again, and the cause that was right removed from the list, on a
        # measurement nobody took. Both times this was seen against the real
        # stack the service had in fact recovered. `ESCALATED` is the member
        # that already means no verdict was reached at all, and the one this
        # is: Argus cannot say, so a person is asked.
        if asked_at >= self.wait.deadline and not self.anything_was_read:
            logger.warning("nothing was measured before the deadline",
                           extra={_MISSING: _THE_METRICS})

            return Settled(
                Verdict.ESCALATED,
                "the service could not be read once before the time "
                "allowed ran out - so nothing was measured either way"
            )

        # Nor where the service was read, but only before the deadline. Each
        # of those looks could have confirmed a recovery, and none that did
        # not was late enough to rule one out - so refuting on the last of
        # them judged the change on minutes it had not had. The look owed is one
        # from the deadline on, and it is asked again until one lands or a
        # read has gone unanswered as long as one may.
        if not self.wait.a_look_is_still_owed_at(asked_at):
            logger.warning("nothing was measured after the deadline",
                           extra={_MISSING: _THE_METRICS})

            return _NOT_READ_SINCE_THE_DEADLINE

        return None

    def measure_the_first_window(self, buckets: list[MetricBucket]) -> None:
        """How long the wait lasts, read off the first window to come back,
        and that the wait is owed its line - settling nothing, so the same
        look goes on to be judged."""
        # The first window to come back is what says how long this wait
        # lasts, and it says it once. Re-derived on every pass it would be a
        # moving deadline: a service still flapping extends the rhythm it is
        # being judged by, so the wait would grow for exactly as long as the
        # service kept misbehaving and the verdict would never be reached.
        self.wait.watch_until = _when_a_recovery_would_have_shown(
            self.wait.first_minute_begins, buckets, self.wait.thresholds,
            reporting_lag_minutes=self.wait.reporting_lag_minutes,
            onset=self.wait.began
        )

        # Measured here rather than before the first read, because the
        # figure is measured off that window: said earlier it would be a
        # guess, and the page and the Slack line both say it aloud. A wait
        # whose reads never answer therefore announces nothing - what the
        # page carries then is a line per unanswered read, which is the same
        # thing this was there to prevent.
        #
        # Owed rather than said, and said before the first verdict read off
        # the minutes it names. The receipt and a window that never departed
        # settle this same pass on no minute at all, and announced before
        # them the page said "Waiting ... up to 104s" and gave the verdict
        # 44 ms later.
        self.the_wait_is_owed = True

    def say_the_wait_if_owed(self) -> None:
        """The wait's line, said before the first verdict read off the minutes it names,
        and once."""
        if not self.the_wait_is_owed:
            return

        self.wait.say_the_wait(until_read_again=self.the_sight_was_absent is True)
        self.the_wait_is_owed = False

    def judged_by_the_window(self,
                             asked_at: datetime,
                             buckets: list[MetricBucket]) -> Settled | None:
        """What one look settles where the window judges: a verdict, or
        `None` while the service is still to be read again."""
        self.measure_the_sight(buckets)

        if self.the_sight_was_absent and has_a_reading_since(
            buckets, self.wait.first_minute_begins
        ):
            return self.the_sight_came_back(buckets)

        # Asked ahead of everything the window says of the incident, since none of it
        # is about this: a failure that began with the change has no level the incident
        # held, and a window that lost the incident still holds the failure.
        failing_more_for = self.wait.minutes_failing_more(buckets)

        if failing_more_for:
            self.say_the_wait_if_owed()

            return self.wait.judged_by_what_fails_since(asked_at, buckets, failing_more_for)

        settled = self.settled_without_a_level_to_judge(buckets)

        if settled is not None:
            return settled

        return self.judged_by_the_level(asked_at, buckets)

    def measure_the_sight(self, buckets: list[MetricBucket]) -> None:
        """Whether this incident's own minutes were published, off the first window that
        answered.

        Measured once and not revisited: the span it asks about ended when the action was
        taken, so a later pass would be answering about a window the action itself has
        already changed. Ended at the minute the action is dated from rather than the one
        it arrived in: a write's answer can come back in the minute after the service
        acted, and the service restores its rows from its own minute."""
        if self.the_sight_was_absent is None:
            self.the_sight_was_absent = _nothing_was_seen_between(
                buckets, self.onset, self.wait.acted_in
            )

    def the_sight_came_back(self, buckets: list[MetricBucket]) -> Settled:
        """What the look that saw a blind spot's rows return settles."""
        self.say_the_wait_if_owed()

        # The look that saw the rows back, said as every other look is: left
        # unsaid, the page went from "no new minute read yet" straight to the
        # verdict, and nothing recorded which minute came back. Dated by the
        # first row after the onset rather than by the minute the verdict is
        # read from - the rows returning is a fact about the service, and
        # where the action restored them that is the minute it fell inside.
        if self.onset is not None:
            self.wait.narrator.say(
                RecoveryChecked,
                incident_id=self.wait.narrator.incident_id,
                minute=to_iso(self.wait.first_minute_begins),
                recovered=True,
                recovered_minute=to_iso(min(
                    bucket.bucket_id for bucket in buckets
                    if bucket.bucket_id >= the_minute(self.onset)
                )),
                read_again=True
            )

        # Confirmed whatever level the minutes came back at, since what was
        # mitigated was the blindness - but a departure among them is said
        # beside the verdict rather than swallowed. Nobody could see those
        # minutes before, so this walk is the first to, and a verdict silent
        # about them would close the incident on a service still unwell.
        # Asked of the departure's own minute, so a wobble before the
        # incident began is not reported as what the sight came back to.
        departed_at = find_onset(buckets, self.wait.thresholds)
        returned_unwell = (departed_at is not None and self.onset is not None
                           and departed_at >= the_minute(self.onset))

        return Settled(
            Verdict.CONFIRMED,
            "the service could be read again"
            + (_THE_RETURNED_MINUTES_DEPART if returned_unwell else "")
        )

    def settled_without_a_level_to_judge(self,
                                         buckets: list[MetricBucket]) -> Settled | None:
        """What a window settles that holds no level to judge the change by - or `None`
        where it holds one, or where the rows are still to return.

        Too little calm to compare with is asked whether or not a level departed. Where one
        did and none is above its calm, that is "as unsettled before" of a figure whose calm
        was read, and too little of it otherwise. The rest is asked only where none did."""
        # What the rules below are measured against, and asked once because it
        # is one fact about one window. A departure is what makes a recovery
        # measurable at all: `has_recovered_since` reports every minute of a
        # window without one as recovered - true of the minutes, and silent about
        # whether anything was ever wrong - so acting on that alone confirms
        # whatever was just done on the strength of a window that was never
        # evidence of anything.
        #
        # Asked by the onset's rule and of the calm before the incident, since
        # each misses what the other sees: the first takes its calm from the
        # whole window and finds nothing in one the incident fills, and the
        # second counts no run still too short to be a state.
        departed_by_the_onsets_rule = has_a_departure_in_it(buckets, self.wait.thresholds)
        departed = (departed_by_the_onsets_rule
                    or persists_above_its_calm(buckets, self.wait.thresholds, self.wait.began))

        # An action that answers with what it changed is settled by its own
        # answer wherever the window holds no departure to judge it by - and it
        # holds none whether the series were flat or nobody published them at
        # all. The two are one state as far as a receipt is concerned: there is
        # no level to come back down, so a count of what is gone from the store
        # is the only evidence there will ever be.
        #
        # Asked without regard to `the_sight_was_absent`, which is what this
        # answers for. That measurement exists to keep a blind spot from being
        # refuted before its rows return, and it is the right question for a kind
        # whose verdict a level has to carry. For a kind carrying its own, it
        # withheld the one confirmation available: an incident moving no series
        # publishes no minutes between its onset and the action, so the sight
        # reads as absent for a fully observed service and the receipt was never
        # reached. Not asked where a series *did* depart, though - a discard that
        # left the service failing is an explanation the evidence has not borne
        # out, like any other. That one goes past the refutation below as well,
        # whose question is also whether anything departed, and is judged on
        # levels by the recovery check and the deadline: confirmed if the level
        # came down, refuted when the time runs out, exactly as every other kind
        # is.
        #
        # Nor for an incident the metrics dated: a level moved in that one, and a
        # receipt says nothing about a level - so a window that no longer shows
        # the move has lost it, which is asked below.
        if (not departed and not self.the_metrics_dated_it
                and the_kind(self.action_type).reports_what_it_changed):
            return Settled(
                Verdict.CONFIRMED,
                "the store reported what it removed, which is the whole of "
                "what was wrong"
            )

        # An incident whose sight was absent is asked nothing below: its rows returning
        # are what answer it, and until they do there is no level to compare. A blind spot
        # holds no departure for the same reason it holds no readings, and refuting it on
        # that would refute the one incident whose window is legitimately empty, one pass
        # before the rows return and confirm it.
        if self.the_sight_was_absent:
            return None

        # Whether the window can say anything, asked at every look and not only the
        # first: it slides while the wait goes on, and the calm is what leaves it.
        if (self.wait.began is not None
                and has_too_little_calm_before(buckets, self.wait.began,
                                               self.wait.acted_in)):
            return _NOTHING_LEFT_TO_COMPARE_WITH

        if (departed_by_the_onsets_rule
                and not rises_above_its_calm(buckets, self.wait.thresholds, self.wait.began)):
            return (_AS_UNSETTLED_BEFORE_THE_INCIDENT
                    if its_calm_was_read(buckets, self.wait.thresholds, self.wait.began)
                    else _NOTHING_LEFT_TO_COMPARE_WITH)

        if departed:
            return None

        if self.the_metrics_dated_it:
            return _THE_INCIDENT_IS_LOST_FROM_THE_WINDOW

        # What reaches this point is an incident whose minutes were published,
        # never moved, and whose action does not answer for itself. For that one
        # there is no evidence left to wait for: no level departed, so none can
        # come back, and nothing the action did says otherwise. Unless the error rate
        # moves so far by itself that a fault need not have departed from it, which is
        # a person's to judge rather than a reason to undo the change.
        if could_hide_an_incident(buckets, self.wait.thresholds):
            return _AN_INCIDENT_COULD_BE_HIDDEN

        return Settled(
            Verdict.REFUTED,
            "nothing in this window ever departed, so there was no "
            "improvement for it to show"
            + ("" if memory_was_read_throughout(buckets) else f" - {THE_MEMORY_WENT_UNREAD}")
        )

    def judged_by_the_level(self,
                            asked_at: datetime,
                            buckets: list[MetricBucket]) -> Settled | None:
        """What one look settles by the levels of a window: that the service came back,
        what the deadline makes of it where it did not, or `None` before that. Asked of
        a window a level departed in, and of a blind spot whose rows are still to return."""
        recovered = has_recovered_since(
            buckets, self.wait.judged_from, self.wait.thresholds,
            onset=self.wait.began
        )
        # Which minute the service came back at, asked only where it has come
        # back - and asked of the whole window rather than of the minutes since
        # the action. The two questions are different and only one of them is
        # about Argus: whether this action worked is judged from the action, so
        # a relapse after it refutes the action, where when the service recovered
        # is a fact about the service and is true whenever it happened. Bounding
        # the second question at the action would answer the action's own minute
        # for every service that had already come back before Argus got there,
        # which is the attribution this is recorded to make visible.
        #
        # `None` where nothing can be dated: the verdict is reached on a window
        # whose departure need not have persisted, and a window with no incident
        # in it has no recovery to report. The postmortem computes its own
        # answer where this is absent, so an undatable confirmation costs the
        # document nothing.
        came_back_at = (
            find_recovery(buckets, self.wait.thresholds, since=self.wait.began)
            if recovered else None
        )

        self.say_the_wait_if_owed()

        self.wait.narrator.say(
            RecoveryChecked,
            incident_id=self.wait.narrator.incident_id,
            minute=to_iso(self.wait.first_minute_begins),
            recovered=recovered,
            recovered_minute=to_iso(came_back_at) if came_back_at is not None else None,
            # Not recovered, and not still failing either: nothing since the
            # change has been read to say which.
            saw_no_minute=not any(bucket.bucket_id >= self.wait.first_minute_begins
                                  for bucket in buckets)
        )

        # Asked before the recovery is acted on, and it outranks it: an incident
        # somebody withdrew is over whichever way this minute reads, and
        # claiming a confirmation on the pass the walk was stopped would credit
        # Argus with an ending it did not reach.
        if not self.wait.still_wanted():
            return _ENDED_DURING_THE_WAIT

        # What the looks judge, in their words: whether the service left the
        # incident's level - never whether it was back at a baseline, which no
        # look measures.
        if recovered:
            return Settled(
                Verdict.CONFIRMED, "the service was no longer at the incident's level"
            )

        return (
            self.settled_at_the_windows_deadline(buckets)
            if asked_at >= self.wait.deadline else None
        )

    def settled_at_the_windows_deadline(self, buckets: list[MetricBucket]) -> Settled:
        """What a level that had not come back by the deadline says of the change."""
        judged_from = self.wait.judged_from

        if has_been_clear_since(buckets, judged_from, self.wait.thresholds, onset=self.wait.began):
            return _CLEAR_FOR_TOO_FEW_MINUTES

        if not self.nothing_was_restarted(buckets) and has_recovered_in_part_since(
            buckets, judged_from, self.wait.thresholds,
            onset=self.wait.began, acted_in=self.wait.acted_in
        ):
            return _ONLY_PART_CAME_BACK

        return Settled(
            Verdict.REFUTED,
            "the service was still at the incident's level when the verification "
            "wait ran out"
        )

    def nothing_was_restarted(self, buckets: list[MetricBucket]) -> bool:
        """Whether the change was a restart of this service and the process from before it
        is known to serve still: what came back since came back by itself. Never of a
        dependency restarted, whose process is not the one these minutes name: that it
        was replaced was seen where it was restarted."""
        return (self.action_type == RESTART_SERVICE
                and not self.wait.a_dependency_was_restarted
                and not a_new_process_serves_since(
                    buckets, self.wait.first_minute_begins, self.wait.acted_in
                ))


def _when_the_change_reached_the_service(has_arrived: HasArrived,
                                         now: Now,
                                         sleep: Sleep,
                                         still_wanted: StillWanted,
                                         started_at: datetime,
                                         no_later_than: datetime
                                         ) -> datetime | Settled:
    """The moment the change took effect on the service, or why nothing about it
    can be measured.

    Asked before anything is read, because until the change is in force the
    minutes describe the code it was meant to replace - so a verdict taken from
    them is a verdict about the wrong deployment, which is how a mitigation that
    worked comes to be refuted and put back.

    `ESCALATED` for every wait that ran its course and never `REFUTED`, because
    nothing about the hypothesis was tested: the change never reached the service.
    Refuting would mark it tested, put it back and strike the explanation off, on no
    measurement at all - and the explanation may have been the right one. The
    sentences differ because the states do: a platform that has given up is something
    a person can act on, a count somebody took back is something else's doing, a wait
    that ran out may still be converging, and a platform nobody could ask is not a
    change that had not arrived. Only a count is ever taken back so, and the sentence
    says so.
    """
    ended = when_it_arrived(has_arrived, now=now, sleep=sleep, still_wanted=still_wanted,
                            started_at=started_at, no_later_than=no_later_than)

    if not isinstance(ended, NotArrived):
        return ended

    match ended:
        case NotArrived.STOPPED:
            logger.warning("change will not arrive")

            return Settled(
                Verdict.ESCALATED,
                "the platform stopped applying the change, so it never applied "
                "and nothing about it was measured"
            )
        case NotArrived.TAKEN_BACK:
            logger.warning("change taken back")

            return Settled(
                Verdict.ESCALATED,
                "the number of replicas asked for was taken back before they were all "
                "serving, so nothing about the change was measured",
                taken_back=True
            )
        case NotArrived.NOT_READ:
            logger.warning("nothing was measured before the deadline",
                           extra={_MISSING: _THE_ARRIVAL})

            return Settled(
                Verdict.ESCALATED,
                "whether the change had reached the service could not be read "
                "before the time allowed ran out - so nothing about it was measured"
            )
        case NotArrived.RAN_OUT:
            logger.warning("change did not arrive in time")

            return Settled(
                Verdict.ESCALATED,
                "the change had not reached the service before the time "
                "allowed ran out - so nothing about it was measured"
            )
        case NotArrived.NOBODY_WANTS_IT:
            return _ENDED_DURING_THE_WAIT
        case _:
            assert_never(ended)


def _when_a_recovery_would_have_shown(first_minute_begins: datetime,
                                      buckets: Sequence[MetricBucket],
                                      thresholds: AnomalyThresholds,
                                      reporting_lag_minutes: int,
                                      onset: datetime | None) -> datetime:
    """The moment past which there is nothing left to wait for.

    The clear minutes a recovery has to show, counted from the first minute that
    could be one of them, ending when the last of them has finished - and then
    reported. After that instant no further waiting can change the answer: the
    minutes that would have carried the recovery are all in the past and judged.

    Reported is the metrics source's own lag. A source that reports a minute
    only once it has ended hands over the last of them a minute after it
    finished, and a wait that stopped as it finished would refute the action
    that worked for want of a reading still on its way - which is what a
    rollback met the first time the walk read such a source.

    How many is the window's own answer rather than a setting -
    `minutes_to_wait_for_a_recovery`. The figure it replaces was a flat three
    minutes, which is wrong in both directions at once: longer than a step
    incident needs, and far short of the six clear minutes a service failing one
    minute in five has to hold still for. The second direction is the one that
    cost something, because a wait that ends before the evidence could exist
    refutes the mitigation that worked and puts it back.

    From the *beginning* of the first whole minute and not from the arrival, which
    is the one place a minute of arithmetic matters. A change in force at 11:11:00
    exactly has 11:12 as its first whole minute, and a deadline set an arrival
    plus one minute later falls at 11:12:00 - the instant that minute begins, with
    no seconds elapsed in it, which is no reading rather than a quiet one. Every
    action taken on a minute boundary would then be refuted for want of a bucket
    that could not exist yet.

    This module's arithmetic rather than `core`'s, because `core` has
    no clock: it answers in minutes, which is what a window is made of, and
    turning that into an instant needs the moment the wait started from.
    """
    return first_minute_begins + timedelta(
        minutes=(minutes_to_wait_for_a_recovery(buckets, thresholds, onset)
                 + reporting_lag_minutes)
    )


def _may_have_been_measured_before(arrived_at: datetime, standing: AlertRuleStanding) -> bool:
    """Whether what the rule says of the service may be left from an evaluation over minutes
    from before the change arrived: the service went missing since, and the rule has not
    dropped it yet. From the first evaluation this is not true of, it was measured since."""
    measured_at = standing.evaluated_at - timedelta(seconds=standing.held_over_for_seconds)

    return measured_at - timedelta(seconds=standing.range_seconds) < arrived_at


def _when_the_rule_would_have_resolved(arrived_at: datetime,
                                       standing: AlertRuleStanding,
                                       reporting_lag_minutes: int) -> datetime:
    """The moment past which a rule still firing is an answer.

    A change that worked has left the rule's range once the range has passed
    since it arrived, and the next evaluation sees that. Where the service left what
    the rule reads instead, the rule may say it is firing for as long as it holds
    such an answer over, so the longer of the two is waited for. A rule that keeps
    firing for a while after its condition clears says so that much later, and in whole
    evaluations: it stops at one. The source's lag is added for the reason the metrics'
    deadline adds it: the minutes the rule reads arrive `reporting_lag_minutes` late
    from a source that reports them once they end.

    The sum is then carried to the rule's next evaluation after it, because the
    rule evaluates on its own ticks and not on the change's: a change arriving a
    tenth of a second after a minute turned is first judged a whole interval
    after its range has passed, and a deadline ending a tenth of a second after
    that evaluation left one look to read it, which read the evaluation before -
    and a revert that had worked was put back.

    Every term but the lag is the rule's own; the lag is the one setting, and
    the levels' deadline adds the same one.
    """
    interval = timedelta(seconds=standing.interval_seconds)
    held_over_for = timedelta(seconds=standing.held_over_for_seconds)
    keeps_firing_for = timedelta(seconds=standing.keep_firing_for_seconds)
    out_of_its_range = arrived_at + timedelta(seconds=standing.range_seconds,
                                              minutes=reporting_lag_minutes)

    # A rule with no interval has no evaluations to count in, and no next one to carry the
    # wait to.
    if not interval:
        return out_of_its_range + held_over_for + keeps_firing_for

    evaluations_it_keeps_firing_through = -(-keeps_firing_for // interval)
    unrounded = (
        out_of_its_range
        + max(interval, held_over_for)
        + evaluations_it_keeps_firing_through * interval
    )

    return standing.evaluated_at + ((unrounded - standing.evaluated_at) // interval + 1) * interval


def _nothing_was_seen_between(buckets: Sequence[MetricBucket],
                              onset: datetime | None,
                              acted_in_minute: datetime) -> bool:
    """Whether the incident ran its course with none of it published.

    The minutes from the onset up to the action, asked of the readings that
    describe them. An incident anybody could watch has those minutes - they are
    what its onset was measured from - and one nobody could watch has none of
    them, which is the whole of what a monitoring blind spot is.

    `acted_in_minute` is the minute the action itself fell inside - dated from
    a moment known to come before the write was sent, never from its answer -
    and the slice stops strictly before it. That minute is aggregated over
    seconds either side of the change, so it describes neither the service
    that was failing nor the one that was fixed - and where an action restores
    the sight, it is the first minute the rows come back in. Counted as
    evidence the sight was there, it answers this question with the very thing
    the action did about it, and the incident is then judged on levels whose
    absence was the incident.

    One minute later - the first that wholly followed the change - is the
    watching window's own start, and it is the wrong end of this span for the
    same reason it is the right start of that one.

    False for an undated incident rather than unknown. An onset arrives here only
    where an alert stated one, and a stated onset is the only kind this question
    can be asked about: a measured one was derived from minutes that therefore
    exist.
    """
    if onset is None:
        return False

    return not has_a_reading_since(
        [bucket for bucket in buckets if bucket.bucket_id < acted_in_minute],
        onset
    )
