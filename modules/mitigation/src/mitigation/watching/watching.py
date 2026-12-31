"""The wait itself: until the change is in force, and then look by look until its judge
settles it.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from functools import partial
from typing import assert_never

from core import Now, Sleep, said_in_its_words, to_iso
from core.still_wanted import StillWanted
from evidence_contract import MetricBucket
from incident_events import RetrievalUnanswered

from mitigation.actions import Verdict
from mitigation.arriving import HasArrived, NotArrived, when_it_arrived
from mitigation.watching.by_the_rule import ByTheRule
from mitigation.watching.by_the_window import ByTheWindow
from mitigation.watching.settled import ENDED_DURING_THE_WAIT, MISSING, THE_ARRIVAL, Settled
from mitigation.watching.wait import Judge, Wait
from mitigation.watching.watched import Watched, WatchingWith

logger = logging.getLogger(__name__)

# How often the service is re-read while waiting for it to answer an action.
# Metrics are aggregated per minute, so a tighter interval only re-reads the
# same minutes; a looser one spends the verification budget waiting.
_SECONDS_BETWEEN_METRIC_READS = 10.0


def what_watching_the_service_settled(watched: Watched, using: WatchingWith, /) -> Settled:
    """What the service did once the change was in force, within the time the
    recovery it is waiting for needs.

    Two questions rather than one, and which of them decides is read off the
    window rather than off the incident's mode. Where the minutes an incident is
    about were never published, the action was taken to restore the *sight* of the
    service, and what answers it is readings existing again - not readings sitting
    at a baseline, because a window nobody could read has no baseline to return to.
    Everywhere else the levels decide - except where the incident names the rule
    that paged, and then that rule decides before either question is asked, and
    the window dates the recovery and says that the service still reports.

    The distinction is drawn over the span between the onset and the action, which
    is historical and settled by the time this runs. Asked of the minutes *after*
    the action instead it would answer the same for every incident on the first
    pass - no minute has finished yet - and asked of the window as a whole it would
    be overturned by the readings the action itself brought back, which arrive
    within the minute.

    Where that span ends is `watched.acted_from`, when the action's claim was written:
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
    anywhere saying so. So it is required of whoever asks the Mitigator
    (`IncidentWaitedOn`): `None` is said by a caller that knows the incident,
    never by one that forgot.

    How long it is given is read off the service's own window rather than
    configured - `_when_a_recovery_would_have_shown` - or, where the rule that
    paged judges, off the rule - `AlertRuleStanding.when_it_would_have_resolved`. A picked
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
    measured from the calm before the incident began, and an incident that has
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

    Each look is said to `using.publisher`. This is the one stretch of an incident
    where Argus is doing something and has nothing to show for it yet, and a
    page that went quiet here would read as a page that had stopped.
    """
    waiting_on, now, sleep = watched.waiting_on, using.now, using.sleep
    # Read for the rule that paged, so the recovery is dated on its series.
    fetch_metrics = partial(using.fetch_metrics, service=waiting_on.service, rule=waiting_on.rule)
    started_at = now()
    # What bounds the stretch where nothing has been measured: the change still
    # arriving, or a service that will not answer a read. How long to *watch* is
    # read off the window below, and until a window has come back there is
    # nothing to read it off - the only facts are that an action was taken and
    # that nothing has answered, and a configured figure is all either of them
    # supports. The same figure bounds the looks owed at the deadline: a look
    # that fails there is a service that will not answer a read, again.
    a_read_may_go_unanswered_for = timedelta(
        seconds=using.settings.mitigation_verification_timeout_seconds
    )
    nothing_measured_by = started_at + a_read_may_go_unanswered_for

    arrived_at = _when_the_change_reached_the_service(
        using.has_arrived, now, sleep, waiting_on.still_wanted, started_at, nothing_measured_by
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

    wait = Wait(
        watched=watched,
        using=using,
        arrived_at=arrived_at,
        first_minute_begins=first_minute_begins,
        a_read_may_go_unanswered_for=a_read_may_go_unanswered_for,
        watch_until=nothing_measured_by,
        judged_from=first_minute_begins
    )
    # An incident paged by a rule watching a series is judged by that rule. It
    # defines what is acceptable for the service, and it sees what one window of
    # minutes cannot: a flap with no rhythm hands the levels a clear minute, and a
    # rule looking back far enough goes on firing. So an action the rule judges in
    # the time it may have gets no verdict from the levels, and the window is read on
    # that path only to date the recovery, and to see that the service still reports.
    by_the_window = ByTheWindow(wait)
    judge: Judge = (
        ByTheRule(wait, partial(using.read_rule, waiting_on.rule, service=waiting_on.service),
                  by_the_window)
        if waiting_on.rule is not None else
        by_the_window
    )

    while True:
        # Asked before each look rather than only after it. A walk somebody
        # stopped has been answered, and a look taken after that - announced on
        # the first pass, and posted to Slack - tells them Argus is still at it.
        if not waiting_on.still_wanted():
            return ENDED_DURING_THE_WAIT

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
        if not waiting_on.still_wanted():
            return ENDED_DURING_THE_WAIT

        if unanswered is not None:
            wait.narrator.say(
                RetrievalUnanswered,
                incident_id=waiting_on.incident_id,
                what_was_asked="the service's metrics",
                because=said_in_its_words(unanswered),
                minute=to_iso(first_minute_begins)
            )

        settled = judge.a_look(asked_at, buckets)

        if settled is not None:
            return settled

        sleep(_SECONDS_BETWEEN_METRIC_READS)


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
                           extra={MISSING: THE_ARRIVAL})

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
            return ENDED_DURING_THE_WAIT
        case _:
            assert_never(ended)
