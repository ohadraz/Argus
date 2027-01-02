"""The wait itself: until the change is in force, and then look by look until its judge
settles it.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from functools import partial
from typing import Final, assert_never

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
_SECONDS_BETWEEN_METRIC_READS: Final = 10.0


def what_watching_the_service_settled(watched: Watched, using: WatchingWith, /) -> Settled:
    """What the service did once the change was in force, within the time the recovery it
    is waiting for needs (spec §7.3, §16).

    The rule that paged decides, where the incident names one. Otherwise the levels do, or,
    where no minute between the onset and `watched.acted_from` was ever published, the
    readings coming back: such a window has no level to return to.

    - `CONFIRMED`: the service recovered.
    - `REFUTED`: its time ran out and it had not, or more of its requests fail since the
      change than before it. An answer about the world, not an error.
    - `ESCALATED`: nothing measured could say which.
    - `STOPPED`: a person ended the incident during the wait.

    A look is owed at the deadline, since one before it can confirm a recovery and cannot
    rule one out. One that fails there is taken again, for as long as a read may go
    unanswered. A look counts by when it was asked for, not by when it answered: one asked
    in time and answered late is still a look the wait was owed.

    Each look is said to `using.publisher`, or the page would read as one that had stopped.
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
