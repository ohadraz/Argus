"""Whether the rules that joined an incident still fire, asked before its run settles.

An alert of another rule on a service with an incident going on is kept with that
incident, taken for the same fault. Once the incident is over its rule says whether it was:
a rule that stopped firing was this incident's, and one that still fires is not over.

A rule goes on firing after a repair for as long as it looks back. So where the incident
ended with the service well again, a rule that still fires is given the time it would have
taken to stop, counted from that end - by putting the run back in line until then, so that
the worker takes other runs meanwhile. Where nothing was repaired there is nothing to wait
for, and what a rule says at once is its answer.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Protocol

from core import Now, Sleep, said_in_its_words, utc_now
from core.models import IncidentStatus
from core.stored import NewerShape, Unreadable
from evidence_contract import AlertRuleStanding, ServiceUnderRule
from incident_events import JoinedAlertOutcome
from incident_record import IncidentReads, IncidentStanding, JoinedAlert, RuleAnswer
from mitigation import LONGEST_WATCHED_BY_A_RULE, RuleReader

logger = logging.getLogger(__name__)

# How a rule that did not answer is asked again before it is taken for one that cannot be
# asked: for a minute, inside the claim. The alerting platform being started again takes
# about as long, and an incident opened for want of an answer is walked, and paid for.
_READS_OF_A_RULE: Final = 7
_SECONDS_BETWEEN_READS: Final = 10.0

# The endings that say the service was well again, which a rule still firing may only be
# late to say.
_ENDED_WITH_THE_SERVICE_WELL: Final = frozenset({IncidentStatus.MITIGATED,
                                                 IncidentStatus.RESOLVED})


@dataclass(frozen=True)
class WhatWasAnswered:
    """What the rules that joined an incident answered, before its run settles.

    `wait` is how long the run is to wait before they are asked again, and `None` where it
    settles now. `unasked_because` is why none of them was asked, where the asking itself
    failed.
    """

    answers: Sequence[RuleAnswer] = ()
    wait: timedelta | None = None
    unasked_because: str | None = None


class AskAfter(Protocol):
    """Asks after the alerts that joined an incident. `last_try` is whether the run has no
    later try to leave one to that only a newer Argus can read; raises `NewerShape` for it
    where there is one."""

    def __call__(self, incident_id: str, /, *, last_try: bool) -> WhatWasAnswered: ...


@dataclass(frozen=True, kw_only=True)
class JoinedRules:
    """The rules that joined an incident, asked over what the process holds.

    `reporting_lag_minutes` is how late the minutes a rule reads arrive, as the
    Mitigator's wait for a rule counts it.
    """

    reads: IncidentReads
    read_rule: RuleReader
    reporting_lag_minutes: int
    now: Now = utc_now
    sleep: Sleep = time.sleep

    def __call__(self, incident_id: str, /, *, last_try: bool) -> WhatWasAnswered:
        """What each rule that joined the incident says, and how long to wait where one
        still has time left.

        An alert nobody can read is left out: there is no service to ask its rule about,
        and the settling says so. A rule that cannot be asked within a minute is one that
        could not be, never one that stopped.
        """
        joined = self.reads.joined_alerts_to_ask_after(incident_id)

        if not joined:
            return WhatWasAnswered()

        for each in joined:
            if isinstance(each.alert, Unreadable) and each.alert.newer and not last_try:
                raise NewerShape(f"an alert of rule [{each.rule}] that joined the incident: "
                                 f"{each.alert.why}")

        ended = self.reads.standing(incident_id)
        answers: list[RuleAnswer] = []
        still_have_until: list[datetime] = []

        for each in joined:
            if isinstance(each.alert, Unreadable):
                continue

            answer, has_until = self._asked(each, each.alert.service, ended)
            answers.append(answer)

            if has_until is not None:
                still_have_until.append(has_until)

        # The latest of them: the run settles once, with every rule having had its time.
        wait = max(still_have_until) - self.now() if still_have_until else None

        return WhatWasAnswered(answers, wait=wait)

    def _asked(self,
               joined: JoinedAlert,
               service: str,
               ended: IncidentStanding | None) -> tuple[RuleAnswer, datetime | None]:
        """What the rule of one joined alert says, and the moment until which it still has
        time to stop, where it has any."""
        try:
            standing = self._read(joined.rule, service)
        except Exception as unanswered:
            logger.warning("rule that joined the incident could not be asked", exc_info=True,
                           extra={"rule": joined.rule, "service": service})

            return RuleAnswer(joined, JoinedAlertOutcome.COULD_NOT_BE_ASKED,
                              because=said_in_its_words(unanswered)), None

        if standing.has_stopped_firing:
            return RuleAnswer(joined, JoinedAlertOutcome.STOPPED), None

        # A rule that says nothing of the service is none of the two: read as stopped, an
        # alert nobody answered would be closed.
        answer = (RuleAnswer(joined, JoinedAlertOutcome.COULD_NOT_BE_ASKED,
                             because=standing.unmeasured_because)
                  if standing.service_is is ServiceUnderRule.NOT_MEASURED
                  else RuleAnswer(joined, JoinedAlertOutcome.STILL_FIRING))

        return answer, self._has_until(standing, ended)

    def _read(self, rule: str, service: str) -> AlertRuleStanding:
        """Where the rule stands, asked again for a minute while it does not answer.
        Raises what the last read failed with."""
        for _ in range(_READS_OF_A_RULE - 1):
            try:
                return self.read_rule(rule, service=service)
            except Exception:
                logger.info("rule that joined the incident did not answer, asking again",
                            exc_info=True, extra={"rule": rule, "service": service})
                self.sleep(_SECONDS_BETWEEN_READS)

        return self.read_rule(rule, service=service)

    def _has_until(self,
                   standing: AlertRuleStanding,
                   ended: IncidentStanding | None) -> datetime | None:
        """The moment past which the rule still firing is its answer, for an incident that
        ended with its service well again: when the rule would have stopped, and no longer
        than one is ever given to say whether a change helped. `None` where that is over,
        and after any other ending or none."""
        if (ended is None or ended.ended_at is None
                or ended.status not in _ENDED_WITH_THE_SERVICE_WELL):
            return None

        it_has_until = min(
            standing.when_it_would_have_resolved(ended.ended_at, self.reporting_lag_minutes),
            ended.ended_at + LONGEST_WATCHED_BY_A_RULE
        )

        return it_has_until if it_has_until > self.now() else None
