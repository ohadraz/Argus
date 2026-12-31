"""The investigation under test: its seams, and the call that uses them.

A builder rather than five locals per test. The loop takes three retrieval
seams, a model and a budget, and repeating their construction in every test
buried the one line each test is actually about. The `given` steps say what
each stand-in *reported*, so the arrangement still reads in the test rather
than hiding in a fixture.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import NamedTuple, TypedDict, Unpack
from unittest.mock import Mock, create_autospec

from agent_runtime import (
    Budget,
    Conversation,
    Conversations,
    CountsRejections,
    ModelPolicy,
    ToolDefinition,
    count_rejections,
)
from argus_testkit import raising, returning
from conversation_contract import Leads
from core import new_id
from core.models import Alert
from core.replay import Recorder
from core.still_wanted import StillWanted
from evidence_contract import (
    ChangeEvent,
    DatedEntry,
    MetricBucket,
    PodPlacement,
    ServiceDependency,
)
from incident_events import Publisher
from investigation_agent import Findings, Investigator, Reading
from investigation_agent.budget import InvestigationSettings
from investigation_agent.opening import OpeningMessage, the_opening_message
from investigation_agent.retrieval import (
    ChangeFetcher,
    DependencyFetcher,
    DeploymentDiffFetcher,
    EvidenceReads,
    MetricsFetcher,
    PlacementFetcher,
    RolloutFetcher,
)
from investigation_agent.tools.offer import ReadTierTools
from investigation_contract import EstablishedOnset
from mitigation_contract import Attempt

from investigation_agent_test.framework.builders.budget import a_budget
from investigation_agent_test.framework.builders.configuration import (
    SOME_MODEL,
    some_evidence_windows,
    some_investigation_settings,
    some_thresholds,
)
from investigation_agent_test.framework.builders.incident import an_alert
from investigation_agent_test.framework.builders.logs import a_log_reader_returning, a_read_of


class _AskedWith(TypedDict):
    """What an investigation is asked with, beside the alert and the incident."""

    already_read: Sequence[Reading]
    already_refuted: Sequence[Attempt]
    still_wanted: StillWanted
    leads: Leads
    established_onset: EstablishedOnset | None
    earlier_candidates: int


class _Instead(TypedDict, total=False):
    """Any of `_AskedWith`, named by a test that asks with it instead."""

    already_read: Sequence[Reading]
    already_refuted: Sequence[Attempt]
    still_wanted: StillWanted
    leads: Leads
    established_onset: EstablishedOnset | None
    earlier_candidates: int


class TimePassing:
    """The time an investigation takes, that nobody waits for: a sleep is over as it
    begins, and later by what was slept. `waited` is every sleep, in order."""

    def __init__(self) -> None:
        self.waited: list[float] = []
        self._now = 0.0

    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self.waited.append(seconds)
        self.passes(seconds)

    def passes(self, seconds: float) -> None:
        """Something took `seconds`, as a read that hangs does."""
        self._now += seconds


class Investigation(NamedTuple):
    metrics_fetcher: Mock
    log_fetcher: Mock
    change_fetcher: Mock
    dependency_fetcher: Mock
    deployment_diff_fetcher: Mock
    rollout_fetcher: Mock
    placement_fetcher: Mock
    read_tier_tools: Mock
    model: Mock
    budget: Budget

    def investigate(self,
                    alert: Alert | None = None,
                    incident_id: str | None = None,
                    publisher: Publisher | None = None,
                    recorder: Recorder | None = None,
                    settings: InvestigationSettings | None = None,
                    model: str = SOME_MODEL,
                    conversations: Conversations | None = None,
                    time: TimePassing | None = None,
                    open_with: OpeningMessage = the_opening_message,
                    rejected: CountsRejections = count_rejections,
                    **asked: Unpack[_Instead]) -> Findings:
        """The loop, run once with whatever this investigation was built around,
        and asked with whatever `asked_with` is told instead."""
        return self.investigator(
            publisher=publisher,
            recorder=recorder,
            settings=settings,
            model=model,
            conversations=conversations,
            time=time,
            open_with=open_with,
            rejected=rejected
        ).investigate(alert or an_alert(), incident_id or new_id(), **asked_with(**asked))

    def investigator(self,
                     publisher: Publisher | None = None,
                     recorder: Recorder | None = None,
                     settings: InvestigationSettings | None = None,
                     model: str = SOME_MODEL,
                     conversations: Conversations | None = None,
                     time: TimePassing | None = None,
                     open_with: OpeningMessage = the_opening_message,
                     budget_for: Callable[[InvestigationSettings], Budget] | None = None,
                     rejected: CountsRejections = count_rejections
                     ) -> Investigator:
        """The Investigator over these seams, for a test that asks one more than
        once. Left out, the account and the receipts are ones nobody reads.

        `conversations` changes what is observed rather than what it answers.
        Left out, the factory hands over the scripted model whatever it is
        asked to build - which is what every test of the loop's own decisions
        wants. Named, the factory is a double of the test's own, so what the
        loop asked to be built with is observable.

        `open_with` does the same for the opening message: left out, the model
        is opened with the real message; named, the test sees what the loop
        handed it.

        `time` left out is one nobody looks at, which passes only as it is slept.

        `budget_for` left out hands every investigation this one's own budget;
        named, each is held to what it makes.

        `rejected` left out is the process's own count, which in a test nobody
        reads.
        """
        time = time or TimePassing()

        return Investigator(
            settings=settings or some_investigation_settings(),
            windows=some_evidence_windows(),
            model=model,
            thresholds=some_thresholds(),
            conversations=conversations or a_factory_handing_over(self.model),
            publisher=publisher or create_autospec(Publisher, instance=True),
            recorder=recorder or create_autospec(Recorder, instance=True),
            read_tier_tools=self.read_tier_tools,
            reads=EvidenceReads(
                metrics=self.metrics_fetcher,
                logs=self.log_fetcher,
                changes=self.change_fetcher,
                dependencies=self.dependency_fetcher,
                what_a_deployment_changed=self.deployment_diff_fetcher,
                rollout=self.rollout_fetcher
            ),
            fetch_placements=self.placement_fetcher,
            sleep=time.sleep,
            now=time.now,
            open_with=open_with,
            budget_for=budget_for or (lambda dont_care_settings: self.budget),
            rejected=rejected
        )

    def metrics_showed(self, buckets: list[MetricBucket]) -> Callable[[], None]:
        return returning(self.metrics_fetcher, buckets)

    def metrics_showed_in_turn(self,
                               *windows: list[MetricBucket] | Exception
                               ) -> Callable[[], None]:
        """Each read of the metrics answered with the next window, in order - or
        failed, where the next is an error."""
        def step() -> None:
            self.metrics_fetcher.side_effect = list(windows)

        return step

    def logs_showed(self, entries: list[DatedEntry]) -> Callable[[], None]:
        """Every read of the logs answered with `entries`, over the window it
        asked for."""
        def step() -> None:
            self.log_fetcher.side_effect = a_read_of(entries)

        return step

    def changes_were(self, changes: list[ChangeEvent]) -> Callable[[], None]:
        return returning(self.change_fetcher, changes)

    def no_changes_were_recorded(self) -> Callable[[], None]:
        return returning(self.change_fetcher, [])

    def the_change_source_failed(self, error: Exception) -> Callable[[], None]:
        return raising(self.change_fetcher, error)

    def the_register_reported(self,
                              dependencies: list[ServiceDependency]
                              ) -> Callable[[], None]:
        return returning(self.dependency_fetcher, dependencies)

    def the_register_failed(self, error: Exception) -> Callable[[], None]:
        return raising(self.dependency_fetcher, error)

    def the_platform_placed(self, pods: list[PodPlacement]) -> Callable[[], None]:
        return returning(self.placement_fetcher, pods)

    def the_placement_could_not_be_read(self, error: Exception) -> Callable[[], None]:
        return raising(self.placement_fetcher, error)

    def the_read_tier_served(self, tools: list[ToolDefinition]) -> Callable[[], None]:
        return returning(self.read_tier_tools, tools)


def asked_with(**instead: Unpack[_Instead]) -> _AskedWith:
    """What a first round is asked with: nothing read or tried before it, no
    onset established, an incident still wanted, and a thread nobody wrote in. A
    test names what it asks with instead."""
    built = _AskedWith(
        already_read=[],
        already_refuted=[],
        still_wanted=create_autospec(StillWanted, instance=True, return_value=True),
        leads=create_autospec(Leads, instance=True, return_value=[]),
        established_onset=None,
        earlier_candidates=0
    )
    built.update(instead)

    return built


def a_factory_handing_over(model: Conversation) -> Conversations:
    """A `Conversations` that hands back the scripted model, whatever it is
    asked to build - the incident, the recorder and the policy are the subject
    of the tests that name a factory of their own."""
    def conversations(incident_id: str,
                      recorder: Recorder,
                      *,
                      policy: ModelPolicy) -> Conversation:
        return model

    return conversations


def an_investigation(model: Mock, budget: Budget | None = None) -> Investigation:
    """The loop, with a scripted model and every channel answering emptily.

    The model is the one collaborator with no useful default: what it says is
    the whole subject of a loop test. The channels answer with nothing unless a
    test says otherwise, so a test about the model's choices cannot pass
    because of evidence it never mentioned.
    """
    return Investigation(
        metrics_fetcher=create_autospec(MetricsFetcher, instance=True, return_value=[]),
        log_fetcher=a_log_reader_returning(),
        change_fetcher=create_autospec(ChangeFetcher, instance=True, return_value=[]),
        dependency_fetcher=create_autospec(
            DependencyFetcher, instance=True, return_value=[]
        ),
        deployment_diff_fetcher=create_autospec(
            DeploymentDiffFetcher, instance=True, return_value=[]
        ),
        rollout_fetcher=create_autospec(
            RolloutFetcher, instance=True, return_value=[]
        ),
        placement_fetcher=create_autospec(
            PlacementFetcher, instance=True, return_value=[]
        ),
        read_tier_tools=create_autospec(ReadTierTools, instance=True, return_value=[]),
        model=model,
        budget=budget or a_budget()
    )
