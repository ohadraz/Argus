"""The dispatcher under test, and the calls the model makes to it.

Shared because every tool test needs both, and each names only the channel it
is about. The incident these are built around is one incident: the same onset
and the same alert everywhere, so that a window in one test file means what it
means in the next.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock, create_autospec

from agent_runtime import ToolCall
from core import new_id, to_iso
from incident_events import Narrator, Publisher
from investigation_agent.retrieval import (
    ChangeFetcher,
    DependencyFetcher,
    DeploymentDiffFetcher,
    EvidenceReads,
    MetricsFetcher,
    RolloutFetcher,
)
from investigation_agent.tools import Dispatcher
from investigation_contract import MinutesSinceTheOnset

from investigation_agent_test.framework.builders.configuration import (
    some_evidence_windows,
    some_investigation_settings,
)
from investigation_agent_test.framework.builders.logs import a_log_reader_returning

# The incident every tool test is about. The onset sits five minutes before
# the alert, which is the ordinary shape: something started, and a rule
# noticed it afterwards.
AN_ONSET = datetime(2026, 8, 29, 22, 15, tzinfo=UTC)
AN_ALERT_MOMENT = datetime(2026, 8, 29, 22, 20, tzinfo=UTC)
# As a window says it, asked for by the model or asked of a port.
AN_ALERT_TIME = to_iso(AN_ALERT_MOMENT)
A_SERVICE = "io-shop"


def a_dispatcher(reads_metrics: Mock | None = None,
                 reads_logs: Mock | None = None,
                 reads_changes: Mock | None = None,
                 reads_dependencies: Mock | None = None,
                 reads_a_deployment: Mock | None = None,
                 reads_the_rollout: Mock | None = None,
                 alert_time: datetime | None = AN_ALERT_MOMENT,
                 *,
                 minutes_since_the_onset: MinutesSinceTheOnset = MinutesSinceTheOnset.READ,
                 rule: str | None = None,
                 narrator: Narrator | None = None) -> Dispatcher:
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

    `minutes_since_the_onset` is a parameter for the same reason: a service that
    published none of the incident's own minutes has its onset dated off the last
    reading there was, and it changes where a default change window ends. It is
    about `AN_ONSET`, and so is what a later read of the metrics says instead.

    `rule` is absent by default because most tool tests are about a channel the
    rule has nothing to do with. It is a parameter because the metrics channel
    reads the paging rule's series as well as the five, and has to be handed
    which rule that is.

    `narrator` is named by a test about what a call says. Left out, it is one
    nobody reads.
    """
    return Dispatcher(
        service=A_SERVICE,
        onset=AN_ONSET,
        alert_time=alert_time,
        rule=rule,
        minutes_since_the_onset=minutes_since_the_onset,
        asked_since=AN_ONSET,
        settings=some_investigation_settings(),
        windows=some_evidence_windows(),
        reads=EvidenceReads(
            metrics=reads_metrics or create_autospec(
                MetricsFetcher, instance=True, return_value=[]
            ),
            logs=reads_logs or a_log_reader_returning(),
            changes=reads_changes or create_autospec(
                ChangeFetcher, instance=True, return_value=[]
            ),
            dependencies=reads_dependencies or create_autospec(
                DependencyFetcher, instance=True, return_value=[]
            ),
            what_a_deployment_changed=reads_a_deployment or create_autospec(
                DeploymentDiffFetcher, instance=True, return_value=[]
            ),
            rollout=reads_the_rollout or create_autospec(
                RolloutFetcher, instance=True, return_value=[]
            )
        ),
        narrator=narrator or Narrator(new_id(),
                                      create_autospec(Publisher, instance=True)),
        having_read=[]
    )


def a_call_to(name: str, call_id: str = "toolu_dont_care", **arguments: str) -> ToolCall:
    """One call the model made, with whatever arguments the test is about.

    The id defaults because most tests do not care what it is - only that
    whatever it was comes back on the result.
    """
    return ToolCall(id=call_id, name=name, arguments=dict(arguments))
