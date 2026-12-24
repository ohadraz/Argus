"""What more than one of narration's suites passes in, or looks for in a line."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from core import to_iso
from core.models import Reference

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

# The minute most lines here are about, and the one before it: a window from
# the one to the other spans the minutes between them.
SOME_MINUTE_AT = datetime(2026, 8, 30, 10, 14, tzinfo=UTC)
MINUTES_BETWEEN_THEM = 1
AN_EARLIER_MINUTE_AT = SOME_MINUTE_AT - timedelta(minutes=MINUTES_BETWEEN_THEM)
SOME_MINUTE = to_iso(SOME_MINUTE_AT)
AN_EARLIER_MINUTE = to_iso(AN_EARLIER_MINUTE_AT)
SOME_MINUTE_A_WEEK_EARLIER_AT = SOME_MINUTE_AT - timedelta(weeks=1)

OPENED_AT = SOME_MINUTE_AT + timedelta(minutes=1)

# The onset the placements are read against, at the earlier of the two minutes.
SOME_ONSET = AN_EARLIER_MINUTE_AT
SOME_TIME_LONG_BEFORE_THE_ONSET = SOME_ONSET - timedelta(hours=2)

# How a reader is shown a moment: by the clock, to the second where it has one,
# and with its day where that is not the day of the line it is said on.
BY_THE_CLOCK = "%H:%M"
TO_THE_SECOND = "%H:%M:%S"
WITH_ITS_DAY = "%b %d %H:%M"
WITH_ITS_DAY_TO_THE_SECOND = "%b %d %H:%M:%S"
SOME_MINUTE_BY_THE_CLOCK = f"{SOME_MINUTE_AT:{BY_THE_CLOCK}}"
AN_EARLIER_MINUTE_BY_THE_CLOCK = f"{AN_EARLIER_MINUTE_AT:{BY_THE_CLOCK}}"

# A window an alarm was judged over: its first minute, how many it holds, and
# the last, which those minutes put it at.
SOME_MINUTES_JUDGED = 30
SOME_FIRST_MINUTE_JUDGED_AT = SOME_MINUTE_AT
SOME_LAST_MINUTE_JUDGED_AT = (SOME_FIRST_MINUTE_JUDGED_AT
                              + timedelta(minutes=SOME_MINUTES_JUDGED - 1))

# Taken from the demo app (Argus-Demo-Target-App): its service, the alert rule
# it fires, two of its flags, the dependency its register names and that
# dependency's owner, and the card its replicas run on. They must not change
# unless the demo app does.
SOME_SERVICE = "io-shop"
SOME_ALERT_NAME = "HighErrorRate"
SOME_FALLBACK_FLAG = "legacy-checkout-fallback"
SOME_SPEND_FLAG = "monthly-spend-feature"
SOME_DEPENDENCY = "io-pricing"
SOME_DEPENDENCY_OWNER = "checkout-platform"
SOME_CARD = "Tesla-V100-SXM2-16GB"

SOME_FLAG = "some-ramped-flag"
ANOTHER_CARD = "Tesla-T4"
SOME_POD = f"{SOME_SERVICE}-a"
ANOTHER_POD = f"{SOME_SERVICE}-b"
YET_ANOTHER_POD = f"{SOME_SERVICE}-c"
SOME_REVISION = "9c1f0ab2d4e6"
AN_EARLIER_REVISION = "544cef36a8ea"
SOME_PR_NUMBER = 7
SOME_PR_URL = f"https://example.invalid/pull/{SOME_PR_NUMBER}"
SOME_BRANCH = "argus/fix-abc"
SOME_PERSON = "some person"
SOME_MESSAGE = Reference(source="some-chat", kind="some-kind", value="some-message")
DONT_CARE_SECONDS_ALLOWED = 180.0

# A candidate cause by the number the line that formed it gave it, and as every
# line acting for it says it.
SOME_CANDIDATE_NUMBER = 3
SOME_CANDIDATE_SAID_AS = f"candidate cause #{SOME_CANDIDATE_NUMBER}"

# Where the ranking of a round's candidates starts, every round.
THE_LEADING_RANK = 1

# A flag's two positions, as every line says them.
SAID_ON = "ON"
SAID_OFF = "OFF"

# Whom each line is credited to, as every destination names them.
ARGUS = "Argus"
INVESTIGATOR_AGENT = "Investigator Agent"
INTENT_READER = "Intent Reader"
CODE_FIX_AGENT = "Code-Fix Agent"
POSTMORTEM_WRITER = "Postmortem Writer"
COMMUNICATOR = "Communicator"
UNNAMED_PERSON = "A person"

# What Code-Fix said of the code it read, where a fix is no pull request.
SOME_EXPLANATION = ("The scrape selects the metrics port by its old name, so "
                    "scrape.yaml would have to name http-metrics instead.")
