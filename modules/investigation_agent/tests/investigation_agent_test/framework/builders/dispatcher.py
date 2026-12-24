"""The dispatcher under test, and the calls the model makes to it.

Shared because every tool test needs both, and each names only the channel it
is about. The incident these are built around is one incident: the same onset
and the same alert everywhere, so that a window in one test file means what it
means in the next.
"""

from __future__ import annotations

from unittest.mock import Mock, create_autospec

from agent_runtime import ToolCall
from core import new_id
from core.replay import Recorder, Replay
from incident_events import Narrator, Publisher
from investigation_agent.retrieval import (
    ChangeFetcher,
    DependencyFetcher,
    DeploymentDiffFetcher,
    LogFetcher,
    MetricsFetcher,
    RolloutFetcher,
)
from investigation_agent.tools import Dispatcher

from investigation_agent_test.framework.builders.configuration import (
    some_evidence_windows,
    some_investigation_settings,
)

# The incident every tool test is about. The onset sits five minutes before
# the alert, which is the ordinary shape: something started, and a rule
# noticed it afterwards.
AN_ONSET = "2026-08-29T22:15:00Z"
AN_ALERT_TIME = "2026-08-29T22:20:00Z"
A_SERVICE = "io-shop"


def a_dispatcher(reads_metrics: Mock | None = None,
                 reads_logs: Mock | None = None,
                 reads_changes: Mock | None = None,
                 reads_dependencies: Mock | None = None,
                 reads_a_deployment: Mock | None = None,
                 reads_the_rollout: Mock | None = None,
                 alert_time: str | None = AN_ALERT_TIME,
                 *, readings_cover_the_incident: bool = True,
                 rule: str | None = None,
                 narrator: Narrator | None = None,
                 replay: Replay | None = None) -> Dispatcher:
    """A dispatcher whose unnamed channels answer with nothing.

    Each test names the one channel it is about; the others must not be the
    reason it passes, and a real reader would reach for a server that is not
    running.

    The parameters are named for what the channel does rather than for the
    function they replace, so they cannot shadow the imports they are specced
    against.

    `alert_time` is a parameter rather than a constant because its absence is a
    real case - an alert that never said when it started - and it changes where
    a default log window ends.

    `readings_cover_the_incident` is a parameter for the same reason: a window
    that stops before the incident's own minutes dates the onset off the last
    reading there was, and it changes where a default change window ends.

    `rule` is absent by default because most tool tests are about a channel the
    rule has nothing to do with. It is a parameter because the metrics channel
    reads the paging rule's series as well as the five, and has to be handed
    which rule that is.

    `narrator` and `replay` are named by a test about what a call says or what
    it leaves behind. Left out, each is one nobody reads.
    """
    dont_care_incident_id = new_id()

    return Dispatcher(
        service=A_SERVICE,
        onset=AN_ONSET,
        alert_time=alert_time,
        rule=rule,
        readings_cover_the_incident=readings_cover_the_incident,
        settings=some_investigation_settings(),
        windows=some_evidence_windows(),
        fetch_metrics=reads_metrics or create_autospec(
            MetricsFetcher, instance=True, return_value=[]
        ),
        fetch_logs=reads_logs or create_autospec(
            LogFetcher, instance=True, return_value=[]
        ),
        fetch_change_events=reads_changes or create_autospec(
            ChangeFetcher, instance=True, return_value=[]
        ),
        fetch_dependencies=reads_dependencies or create_autospec(
            DependencyFetcher, instance=True, return_value=[]
        ),
        fetch_what_a_deployment_changed=reads_a_deployment or create_autospec(
            DeploymentDiffFetcher, instance=True, return_value=[]
        ),
        fetch_rollout=reads_the_rollout or create_autospec(
            RolloutFetcher, instance=True, return_value=[]
        ),
        narrator=narrator or Narrator(dont_care_incident_id,
                                      create_autospec(Publisher, instance=True)),
        replay=replay or Replay(dont_care_incident_id, create_autospec(Recorder, instance=True)),
        having_read=[]
    )


def a_call_to(name: str, call_id: str = "toolu_dont_care", **arguments: str) -> ToolCall:
    """One call the model made, with whatever arguments the test is about.

    The id defaults because most tests do not care what it is - only that
    whatever it was comes back on the result.
    """
    return ToolCall(id=call_id, name=name, arguments=dict(arguments))
