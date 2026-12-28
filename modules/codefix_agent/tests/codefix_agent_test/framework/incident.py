"""One incident as Code-Fix is handed it: what the investigation concluded, what
people wrote in its thread and what Argus did about it.

Built the same way in the loop's tests and the opening message's, so that a lead
or an action named in one file is the one the other shows.
"""

from __future__ import annotations

from datetime import UTC, datetime

from conversation_contract import Meaning, ThreadMessage, Weighing
from core import new_id
from core.models import a_chat_message
from investigation_contract import Evidence, FailureMode, Hypothesis
from mitigation_contract import (
    REVERT_FEATURE_FLAG,
    ActionIdentity,
    Verdict,
    WhatArgusDid,
    what_was_done,
)

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
_THE_CHAT_PLATFORM = "Slack"

DONT_CARE_INCIDENT = "incident-41"
# The service the incident is on, whose repository every read and write is of.
SOME_SERVICE = "payments"

# What a lead nobody weighed is said to be, and what heads the actions Argus
# took, below the leads - words rather than sentences, because a test pinning the
# whole wording breaks whenever the prose is improved.
WHAT_AN_UNWEIGHED_LEAD_IS_CALLED = "never weighed"
WHAT_ARGUS_DID = "What Argus did"


def a_hypothesis(summary: str,
                 *claims: str,
                 mode: FailureMode = FailureMode.FEATURE_FLAG_TOGGLE) -> Hypothesis:
    """What the investigation concluded, as Code-Fix is handed it.

    Above the constant below rather than after it, because that constant is
    built from it and a module runs top to bottom.

    The whole finding rather than its sentence: the evidence is where the log
    line lives, and a log line from this shop names the file and the line the
    fault was raised on. A summary alone makes the agent search for what it was
    already told.
    """
    return Hypothesis(
        incident_id=DONT_CARE_INCIDENT,
        summary=summary,
        failure_mode=mode,
        confidence=0.9,
        supporting_evidence=[Evidence(claim=claim, at=None) for claim in claims]
    )


DONT_CARE_HYPOTHESIS = a_hypothesis("the monthly spend figure divides by an empty month")


def a_lead(words: str, weighing: Weighing | None = None) -> ThreadMessage:
    """Something a person told the incident, understood as information."""
    return ThreadMessage(incident_id=new_id(),
                         # A message of its own: a lead is known by the message it was.
                         message=a_chat_message(_THE_CHAT_PLATFORM, "C-some-channel", new_id()),
                         person_id="U-some-person",
                         text=words,
                         written_at=datetime(2026, 8, 20, 11, 5, tzinfo=UTC),
                         meaning=Meaning.INFORMATION,
                         weighing=weighing)


def a_flag_revert(flag: str, verdict: Verdict, standing: str) -> WhatArgusDid:
    """A flag Argus reverted, what the service's metrics made of it, and
    whether the change still stands."""
    return WhatArgusDid(identity=ActionIdentity(action_type=REVERT_FEATURE_FLAG, subject=flag),
                        verdict=verdict,
                        standing=standing)


def what_it_showed(done: WhatArgusDid) -> str:
    """An action as the opening lists it: the incident's own words for it, its
    verdict, and whether it still stands."""
    return (f"{what_was_done(done.identity.action_type, done.identity.subject)}: "
            f"{done.verdict.value}, {done.standing}")
