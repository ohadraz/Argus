"""Where the worker supplies what a walk is supplied with.

`orchestrator.walk.collaborators` says what a walk takes; this builds the real
ones, for a process that has a database, a model and two tiers - and is the
one place in the worker that builds what a walk reaches a vendor through: the
model provider, the on-call platform, the payment provider, the rate provider,
the HR source and the store long-term memory is searched in. Every one of them
is built here and handed to the agents and the postmortem's sources as its port;
the vendor of each that another process reaches too is chosen in `apps.adapters`.
The backends telemetry sends to are the process's, not the walk's, and are
handed over where it starts (`apps.worker.process`).

Part of the worker's root rather than of the Orchestrator, because choosing
what a process runs against is the root's: a library that built its own
adapters is a library nobody can install without its vendors.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Generator
from contextlib import AbstractContextManager, closing, contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from agent_runtime import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    LLMClient,
    ModelProvider,
    build_llm_client,
    conversations_through,
)
from anomaly import AnomalySettings, AnomalyThresholds
from codefix_agent import FixSettings, explanation_judge_over
from core import DeclaredSettings, Holding, Sleep
from core.embedding import collection_for
from core.replay import Recorder, Replay
from core.vector_store import VectorSearch
from evidence_contract import EvidenceWindows, MetricBucket
from exchange_rate_source import ExchangeRateSource
from exchange_rate_source.frankfurter import Frankfurter, FrankfurterSettings
from executive_synopsis import SynopsisWriter, synopsis_policy
from incident_events import Publisher
from incident_memory import IncidentMemorySettings, recalling_what_it_can
from incident_record import (
    CHAT_RELAY,
    AttemptsOnRecord,
    HistoryOnRecord,
    calls_into,
    ended_by_a_person_via,
    events_into,
    events_into_connection,
    has_passed,
    still_held_via,
    waiting_for_people_via,
)
from investigation_agent import (
    EvidenceReads,
    InvestigationSettings,
    Investigator,
    changes_from,
)
from mitigation import (
    Attempts,
    MitigationSettings,
    Mitigator,
    Resuming,
    arrival_of,
    fetch_recent_deployments,
    fetch_recent_flag_changes,
    has_come_back,
    kind_of_where_a_flag_takes,
    put_back_arrival_of,
    undo_change,
    undoing_kind_where_a_flag_takes,
    what_else_changed,
)
from mitigation.autonomy import admit
from narration import ArgusAddressSettings, the_incident_page
from orchestrator import (
    ClosingPorts,
    Collaborators,
    FixPorts,
    InvestigationPorts,
    MitigationPorts,
    Records,
    WalkPorts,
    waiting_to_have_told,
)
from pay_band_source import PayBandSource
from pay_band_source.bamboohr_adapter import BambooHr
from pay_band_source.bamboohr_settings import BambooHrSettings
from postgres import (
    CheckpointPool,
    Connections,
    DatabaseSettings,
    Pool,
    open_checkpoint_pool,
    open_pool,
)
from postmortem_sources import (
    CostSettings,
    Lookups,
    bands_filed,
    on_call_filed,
    rates_filed,
    takings_filed,
    the_real_sources,
)
from postmortem_writing import (
    PostmortemSettings,
    PostmortemWriter,
    Sources,
    judge_policy,
    postmortem_policy,
)
from read_mcp_client import ReadTier
from revenue_source import RevenueSource
from revenue_source.stripe_adapter import StripeCharges
from revenue_source.stripe_settings import StripeSettings
from target_repository import RepositorySettings
from write_mcp_client import WriteTier

from apps.adapters.embedding import the_embedder_for
from apps.adapters.model_provider import (
    ModelSettings,
    the_context_window_of,
    the_model_provider_at,
)
from apps.adapters.oncall import OnCallSettings, the_oncall_platform_read
from apps.starting.database import once_the_database_answers
from apps.worker.tiers import fixes_over

logger = logging.getLogger(__name__)


class Reading(Protocol):
    """Which class a settings class is read through: itself, reading this
    process's environment and `.env`, where the process starts - and in a test,
    one reading what the case hands it and nothing else."""

    def __call__[S: DeclaredSettings](self, settings_class: type[S], /) -> type[S]: ...


def _as_declared[S: DeclaredSettings](settings_class: type[S]) -> type[S]:
    """Each settings class as its package declares it, reading this process's
    environment."""
    return settings_class


@dataclass(frozen=True)
class Vendors:
    """Every vendor's settings a walk is built from, beside the modules' own
    (`Configuration`): the model provider's, and those of the four sources a
    postmortem reads.
    Telemetry's backends are the process's and are read where it starts.

    Read once, where the process starts (`read`), and handed to `against`
    beside them - so a test hands over the ones it means, and nothing below
    reads the environment. The vector store's is read only where memory is on
    (`the_store_for`).
    """

    model_settings: ModelSettings
    oncall: OnCallSettings
    revenue: StripeSettings
    rates: FrankfurterSettings
    pay_bands: BambooHrSettings

    @classmethod
    def read(cls, reading: Reading = _as_declared) -> Vendors:
        """Each vendor's settings, as this process's environment says them - or,
        read through another class (`reading`), as that class reads them: a
        test's reads what the case hands it alone."""
        return cls(model_settings=reading(ModelSettings)(),
                   oncall=reading(OnCallSettings)(),
                   revenue=reading(StripeSettings)(),
                   rates=reading(FrankfurterSettings)(),
                   pay_bands=reading(BambooHrSettings)())


@dataclass(frozen=True)
class Configuration:
    """Every module's settings a walk is built from, each as the package that
    owns it declares it: the target repository's, the evidence windows', the
    investigation's, Mitigation's, Code-Fix's, long-term memory's, the anomaly
    rules', the postmortem's, its sources' and where Argus's pages are reached.

    Read once, where the process starts (`read`), and handed to `against` -
    so a test hands over the ones it means, and nothing below reads the
    environment. Each part reaches only what reads it: a value one package owns
    and another uses is handed to the user as a parameter, here.
    """

    repository: RepositorySettings
    windows: EvidenceWindows
    investigation: InvestigationSettings
    mitigation: MitigationSettings
    fixes: FixSettings
    memory: IncidentMemorySettings
    anomaly: AnomalySettings
    postmortem: PostmortemSettings
    costs: CostSettings
    address: ArgusAddressSettings

    @classmethod
    def read(cls, reading: Reading = _as_declared) -> Configuration:
        """Each module's settings, as this process's environment says them - or,
        read through another class (`reading`), as that class reads them: a
        test's reads what the case hands it alone."""
        return cls(repository=reading(RepositorySettings)(),
                   windows=reading(EvidenceWindows)(),
                   investigation=reading(InvestigationSettings)(),
                   mitigation=reading(MitigationSettings)(),
                   fixes=reading(FixSettings)(),
                   memory=reading(IncidentMemorySettings)(),
                   anomaly=reading(AnomalySettings)(),
                   postmortem=reading(PostmortemSettings)(),
                   costs=reading(CostSettings)(),
                   address=reading(ArgusAddressSettings)())


def bounds_within_their_windows(investigation: InvestigationSettings,
                                fixes: FixSettings,
                                models: ModelSettings) -> None:
    """Refuses to start where an agent's token bound and its room for an answer
    reach past its model's context window.

    Each agent keeps its next request and that request's answer inside its token
    bound (`agent_runtime.within_room`), so a bound that fits the window, with the
    answer's room on top, keeps every request inside it too - whether or not the
    provider counts the answer against the window. Checked where the process
    starts, since a deployment that set either too high should learn it before
    an incident rather than from a request refused in the middle of one.
    """
    for agent, model, bound, room in (
        ("the investigation", models.investigation_model, investigation.investigation_max_tokens,
         DEFAULT_MAX_OUTPUT_TOKENS),
        ("Code-Fix", models.codefix_model, fixes.codefix_max_tokens,
         fixes.codefix_max_output_tokens)
    ):
        window = the_context_window_of(model)

        if bound + room > window:
            raise ValueError(
                f"{agent} may spend {bound} tokens with {room} more for an answer, past "
                f"the {window} tokens {model} reads in one request - lower its token bound"
            )


@dataclass(frozen=True)
class Pools:
    """What this process writes the record through: the pool every node, every
    agent and the run itself take a connection from, and the checkpointer's."""

    record: Pool
    checkpoints: CheckpointPool


class OpensAPool[P](Protocol):
    """How a pool is opened over a database for a process that walks runs:
    fenced with what the process is `holding`, which is never `None` here."""

    def __call__(self,
                 settings: DatabaseSettings,
                 /,
                 *,
                 holding: Holding) -> AbstractContextManager[P]: ...


@contextmanager
def the_pools_for(database: DatabaseSettings,
                  holding: Holding,
                  *,
                  pause: float,
                  opens_the_record: OpensAPool[Pool] = open_pool,
                  opens_the_checkpoints: OpensAPool[CheckpointPool] = open_checkpoint_pool,
                  sleep: Sleep = time.sleep) -> Generator[Pools]:
    """This process's pools onto `database`, both fenced by what it is
    `holding`, for as long as it runs - each closed when they are let go.

    Opened here rather than at the root's own line because `open_pool` takes a
    `holding` of `None`, for a process that walks no run, and a `None` from this
    process would be silent everywhere: its connections would not be named a
    worker's, so the database would let by a write naming no run, and what a
    lost run wrote would land. Here the type refuses it, for both.

    Each refuses a database with no schema, which is before anything is claimed:
    a worker that took a run and then found no table to record it in would have
    marked an incident as being worked on by a process that is about to die.

    Each waits for a database out of reach, asking again every `pause` seconds,
    so that an outage does not end the process before it has begun.

    The openers are parameters so that a case can say what each was handed
    without a database.
    """
    with (once_the_database_answers(lambda: opens_the_record(database, holding=holding),
                                    pause=pause, sleep=sleep) as record,
          once_the_database_answers(lambda: opens_the_checkpoints(database, holding=holding),
                                    called="opening the checkpoints' database",
                                    pause=pause, sleep=sleep) as checkpoints):
        yield Pools(record=record, checkpoints=checkpoints)


@contextmanager
def the_store_for(settings: IncidentMemorySettings) -> Generator[VectorSearch | None]:
    """The one vector store a process holds, for as long as it runs. Or none.

    Opened where a process starts and closed when it stops, beside the pool and
    the two MCP sessions - because that is what it is: a session to a server,
    and a resource with two openers and no closer is the one nobody owns.

    `None` where this deployment searches no long-term memory, which is a real
    configuration rather than a switched-off feature (§21 asks what memory is
    worth, and two runs differing in exactly one thing are how that is asked).
    Read here rather than by the factory below, so that whether there is a
    store to speak of is settled once, by the process, before a graph exists.

    Opened through the store's reading side, which is the only side a walk may
    know, and yielded as the port, which can only search: the walk searches what
    is there and files the rest. Where that side is chosen
    (`apps.adapters.vector_search`) is imported here, and only once memory is on -
    a worker with memory off loads no store's client. So are the store's settings,
    which come from there: importing them imports the client.
    """
    if not settings.incident_memory_enabled:
        logger.info("incident memory disabled")

        yield None

        return

    from apps.adapters.vector_search import VectorStoreSettings, the_search_of

    # The collection the model recall embeds its question with builds, so a
    # question is only ever compared with that model's vectors.
    with the_search_of(VectorStoreSettings(),
                       collection=collection_for(
                           settings.incident_memory_collection,
                           settings.incident_memory_embedding_model)) as store:
        yield store


@dataclass(frozen=True)
class Models:
    """Whoever answers this process's model calls: every agent's provider, and
    the grounding judge's, which both writers are read by.

    Two, because the grounding judge is reached at an address of its own, and
    an SDK client is bound to one address. The agents' provider also answers
    Code-Fix's explanation judge, in the incident's own series - which is why
    the grounding judge alone has an address of its own.
    """

    agents: ModelProvider
    grounding_judge: ModelProvider


@contextmanager
def the_models_for(settings: ModelSettings) -> Generator[Models]:
    """This process's providers, reached where `settings` say, for as long as
    it runs - each SDK client its provider holds closed when they are let go.

    Opened here and handed to every agent as the port, so that which provider
    answers is decided once, where the process is assembled, rather than by a
    default inside each agent. Which vendor that is, is chosen in
    `apps.adapters.model_provider`.

    The grounding judge's address is settled here, where the process starts,
    so that what a binding was given - the address each provider reaches, above
    all - can be told apart in a test that names two. And so one pointed at the
    agents' stand-in and at nothing for the grounding judge refuses to start
    rather than judging out of the writer's recordings.
    """
    with (the_model_provider_at(settings) as agents,
          the_model_provider_at(settings.for_the_grounding_judge()) as grounding_judge):
        yield Models(agents=agents, grounding_judge=grounding_judge)


@dataclass(frozen=True)
class MoneyProviders:
    """The three sources of money a postmortem reads that are outside Argus: what the
    service took, the day's rates and what a title is paid."""

    charges: RevenueSource
    rates: ExchangeRateSource
    pay_bands: PayBandSource


@contextmanager
def the_money_for(vendors: Vendors, costs: CostSettings) -> Generator[MoneyProviders]:
    """This process's sources of money, each answered by the provider this deployment is
    configured for, for as long as it runs - the clients they keep closed when they are let
    go.

    Each provider is handed only its own vendor's settings. A provider that
    never learns a credential's name cannot leak it into a postmortem, and one
    holding every vendor's would be able to read every credential Argus has in
    order to ask about money. Opening them reaches nothing; each asks only when a
    postmortem does.
    """
    with (closing(Frankfurter(vendors.rates)) as rates,
          # The working year the bands are divided by, handed to what turns a level paid
          # by the hour into a year: one figure, so the two cancel out.
          closing(BambooHr(vendors.pay_bands,
                           working_hours_a_year=costs.working_hours_a_year)) as pay_bands):
        yield MoneyProviders(charges=StripeCharges(vendors.revenue), rates=rates,
                             pay_bands=pay_bands)


def against(connections: Connections,
            read: ReadTier,
            write: WriteTier,
            store: VectorSearch | None,
            holding: Holding,
            *,
            settings: Configuration,
            vendors: Vendors,
            models: Models,
            money: MoneyProviders) -> Collaborators:
    """The real ones, for a process that has a database, a model and two tiers.

    Built once where the process starts. Everything derived from `connections`
    is a closure over it rather than an open connection, so assembling a graph
    reaches nothing - a walk is what opens one, when a node actually runs. The
    two tiers are the same bargain: each is one session to one server, opened
    by the process that owns it and handed here rather than dialled per call -
    and typed apart, so the two cannot be handed over in each other's place.
    So is the store, which recall is handed rather than opening one: `None`
    there says this process searches no memory. Filing is not handed it - what
    the incident tried is a row, written through `connections` like every other.

    Being handed the store is what keeps a test off the network, and not only
    tidy. Opening the store's client starts a daemon thread that asks the
    configured address for its version, and every failure of that thread is
    swallowed into a warning - so a unit test that built one reached out, and
    reached out silently. Passing `None`, or a double, is the only way that
    does not happen, and it is available only because nothing here constructs
    a client.

    `money` is where a postmortem reads what an incident cost, opened by the process
    as `models` are.

    `holding` is the run the process is walking, which is all a walk asking
    whether its run is still its own needs to be answered.

    `settings` is each module's configuration and `vendors` each vendor's,
    handed in by whoever started the process rather than read here. `models` is
    whoever answers the agents and the grounding judge, opened by the process
    and handed here rather than built per binding, as the tiers and the store
    are.

    Which tier answers which question is decided here and nowhere else. A seam
    that is one tool's call is bound to the tier's own method for it; one that
    is more than a call - the change channel, the wait for a change to arrive,
    the way back - to a function of the agent's own over it. The read tier serves
    every retrieval channel and the verification metrics; the write tier serves
    the writes Argus makes and the provider's own history of who made a flag
    change - which lives on the write tier because the provider serves that
    history to admin credentials alone (spec §12.1). A method looked up on the
    wrong tier is not there, which the type checker says before anything runs.

    What takes more than its caller asks with is bound by a lambda rather than a
    `partial`: the type checker holds a lambda to every argument the call needs,
    and says nothing of a `partial` missing one.

    What more than one of the five records is bound to is built here, once, and
    handed to the builder of each that takes it, so that one object stays one
    object however many bindings hold it. What one of them alone is bound to,
    its own builder builds.
    """
    # Where the algorithm draws its lines, read from the deployment and
    # handed to both agents that measure against them. A domain value
    # rather than the settings: `anomaly` decides what counts as an
    # incident starting, and that rule has no business reading config.
    thresholds = AnomalyThresholds(
        deviations_from_baseline=settings.anomaly.anomaly_deviations_from_baseline,
        persistence_minutes=settings.anomaly.anomaly_persistence_minutes,
        recovery_fraction_of_the_rise=settings.anomaly.recovery_fraction_of_the_rise
    )
    records = Records(connections, events_into_connection)
    recorder = calls_into(connections)
    # Where the walk's events go, the Investigator's, and the attempt's: one
    # incident, told in one place.
    publisher = events_into(connections)

    return Collaborators(
        investigation=_the_investigation(read, write, store, thresholds, records, recorder,
                                         publisher, settings=settings, vendors=vendors,
                                         models=models),
        mitigation=_the_mitigation(connections, read, write, holding, thresholds, records,
                                   publisher, settings=settings),
        fix=_the_fix(read, write, records, recorder,
                     settings=settings, vendors=vendors, models=models),
        closing=_the_closing(connections, read, holding, thresholds, records, recorder,
                             settings=settings, vendors=vendors, models=models, money=money),
        walk=_the_walk(connections, holding, records, publisher, settings=settings)
    )


def _the_investigation(read: ReadTier,
                       write: WriteTier,
                       store: VectorSearch | None,
                       thresholds: AnomalyThresholds,
                       records: Records,
                       recorder: Recorder,
                       publisher: Publisher,
                       *,
                       settings: Configuration,
                       vendors: Vendors,
                       models: Models) -> InvestigationPorts:
    """The Investigator over the channels it reads, and what the walk reads
    beside it."""
    memory = settings.memory
    # One register, read by the model during the investigation and by the walk
    # on the gate's behalf. Bound once rather than at each of the two, because
    # two bindings are two registers as far as an incident is concerned - and
    # the failure that produces is the model defending a service the gate has
    # never heard of.
    register = read.get_service_dependencies

    # Built here because this is where a deployment's configuration meets the
    # agents it configures: an investigation that read its own budget would be a
    # default in everything but name.
    investigator = Investigator(
        settings=settings.investigation,
        # The windows the read tier serves, and the model the provider answers
        # the investigation with: neither is the agent's to declare.
        windows=settings.windows,
        model=vendors.model_settings.investigation_model,
        thresholds=thresholds,
        # The model, over the process's provider. The agent builds its
        # conversation from it per incident, under its own policy.
        conversations=conversations_through(models.agents),
        # The walk's own publisher, so the Investigator's account of what it read
        # and the walk's of what it did are one narration, and the recorder every
        # agent has, so their model calls are filed in one place.
        publisher=publisher,
        recorder=recorder,
        # What the read tier serves, as that tier declares it. Which of its
        # tools the model is offered is the agent's to say, and it asks with its
        # own list.
        read_tier_tools=read.offered,
        # The six channels, each over the tier that answers it. The change
        # channel takes both, because a deploy and a flag flip are recorded by
        # two systems and the Investigator reads one history - the flags off the
        # write tier, which the Investigator never holds.
        reads=EvidenceReads(
            # The minutes alone: it names no window, so the tier reads the whole of its own
            # span and cuts nothing.
            metrics=lambda *, service, alert_time, rule: read.get_metrics_summary(
                service=service, alert_time=alert_time, rule=rule
            ).buckets,
            logs=read.get_log_lines,
            changes=changes_from(read.get_change_events, write.get_recent_flag_changes),
            dependencies=register,
            what_a_deployment_changed=read.get_what_a_deployment_changed,
            rollout=read.get_rollout_state
        ),
        # And the one the loop reads for itself after the onset, which no model
        # is offered: where each replica runs, over the read tier.
        fetch_placements=read.get_placements
    )

    return InvestigationPorts(
        investigate=investigator.investigate,
        record_hypothesis=records.hypothesis,
        # The same channel the investigation reads, asked again by the walk -
        # this time about the service that was paged, and for the gate rather
        # than for the model.
        fetch_dependencies=register,
        # What changed for the service, which the walk reads beside the
        # Investigator, over the lookback the Investigator's own reads take: how
        # far back to look is read once, here, rather than every time the
        # question is asked.
        fetch_flag_changes=lambda *, service, onset: fetch_recent_flag_changes(
            settings.windows, write.get_recent_flag_changes, service, onset=onset
        ),
        # The other change a service has, over the same lookback and read over
        # the read tier the Investigator's change channel uses.
        fetch_deployments=lambda *, service, onset: fetch_recent_deployments(
            settings.windows, read.get_change_events, service, onset=onset
        ),
        recall_similar=recalling_what_it_can(
            memory, store, the_embedder_for(memory.incident_memory_embedding_model)
        ),
        record_weighing=records.weighing
    )


def _the_mitigation(connections: Connections,
                    read: ReadTier,
                    write: WriteTier,
                    holding: Holding,
                    thresholds: AnomalyThresholds,
                    records: Records,
                    publisher: Publisher,
                    *,
                    settings: Configuration) -> MitigationPorts:
    """The gate's policy, and the Mitigator's attempt at what it admits."""
    mitigation = settings.mitigation
    # How long the service holds the flags it read, which nothing but this deployment
    # can say.
    a_flag_takes = timedelta(seconds=mitigation.mitigation_flag_in_force_after_seconds)
    kinds_waited_for = kind_of_where_a_flag_takes(a_flag_takes)
    kinds_put_back = undoing_kind_where_a_flag_takes(a_flag_takes)

    def the_minutes(*, service: str, rule: str | None) -> list[MetricBucket]:
        """The minutes alone, for the same reason the Investigator is handed them
        alone. Read one way for the watch of a change and for whether the service
        came back before one, so that what came back looks like is one answer."""
        return read.get_metrics_summary(service=service, rule=rule).buckets

    # One object for the live walk's taking and a resumed walk's reads, watch and
    # put-back alike: two copies of its bindings is how one came to be missing a
    # collaborator the other had.
    mitigator = Mitigator(
        settings=mitigation,
        metrics_reporting_lag_minutes=settings.windows.metrics_reporting_lag_minutes,
        thresholds=thresholds,
        fetch_metrics=the_minutes,
        # Where the alert rule that paged stands, which is what an action on a
        # series alert is judged by. Over the read tier, since it is a read.
        read_rule=read.get_alert_rule,
        # Which arrival to wait for is chosen per action, so this binds the
        # choosing rather than a choice: until the change is in force the minutes
        # describe the code it was meant to replace, and a verdict read off them
        # is a verdict about the wrong deployment. Over the read tier, since it
        # is a read.
        arrivals=lambda action, left_behind, /: arrival_of(
            action, left_behind, rollouts=read.get_rollout_progress, kinds=kinds_waited_for
        ),
        # The tier itself, which every write that performs a mitigation, the plans
        # they are written from and the reads a resumed walk asks are all calls
        # of: the plan and the write it is handed back to are one collaboration,
        # and the tier that compares is the tier that is asked.
        writes=write,
        # Over the whole tier too, as the worker's undo for a withdrawal is: every
        # kind of change is put back through it, on paths a green suite does not
        # exercise. A lambda, whose call mypy checks whole.
        undo=lambda descriptor, /: undo_change(descriptor, putting_back=write),
        # The two histories the investigation's ports read, over the wait.
        what_else_changed=lambda service, /, *, since: what_else_changed(
            service, since=since, flag_changes=write.get_recent_flag_changes,
            deployments=read.get_change_events
        ),
        publisher=publisher
    )

    return MitigationPorts(
        record_outcome=records.outcome,
        # The gate's question, answered by the autonomy policy rather than by
        # any agent - the Mitigator least of all, being the one it constrains.
        # Bound here rather than imported by the gate, so that the one check
        # standing between a proposal and production is asked of something a
        # test can replace with a refusal.
        admit=admit,
        # Over the reads and the thresholds the Mitigator judges a change by, so what a
        # service that came back looks like is one answer before the change and after it.
        has_come_back=lambda alert, onset, /: has_come_back(
            alert, onset,
            fetch_metrics=the_minutes,
            read_rule=read.get_alert_rule,
            thresholds=thresholds,
            reporting_lag_minutes=settings.windows.metrics_reporting_lag_minutes
        ),
        # Over the read tier, though the write tier reads the same autoscaler: this decides
        # whether to change anything, and asks for nothing to be changed.
        what_scales=read.get_service_scaling,
        # The Mitigator's attempt, built once for the process: the ledger it
        # writes the action's rows through, over the same fenced connections
        # every write of the walk is made on, and what it asks the Mitigator -
        # to plan, to take and, of an earlier worker's claim, to carry on.
        attempts=Attempts(
            ledger=AttemptsOnRecord(connections, events_into_connection),
            take=mitigator.take,
            plan=mitigator.plan,
            estate=Resuming(
                whether_it_was_made=mitigator.whether_it_was_made,
                still_argus_s=mitigator.still_argus_s,
                watch=mitigator.watch,
                settle=mitigator.settle,
                metrics_window=timedelta(minutes=settings.windows.metrics_window_minutes)
            ),
            # Which action the changes made inside it are for, so the write
            # tier marks each with it. The process's own `Holding`, which the
            # write client reads.
            acting_for=holding.acting_for,
            publisher=publisher,
            # A refuted change is put back and waited for as the change itself was,
            # over the same read and for as long at most.
            put_back_arrivals=lambda descriptor, /: put_back_arrival_of(
                descriptor, rollouts=read.get_rollout_progress, undoing_kinds=kinds_put_back
            ),
            put_back_waited_for=timedelta(
                seconds=mitigation.mitigation_verification_timeout_seconds
            )
        )
    )


def _the_fix(read: ReadTier,
             write: WriteTier,
             records: Records,
             recorder: Recorder,
             *,
             settings: Configuration,
             vendors: Vendors,
             models: Models) -> FixPorts:
    """Code-Fix over both tiers, and the claim its answer is kept in."""
    # Both tiers, because proposing a fix spans them: the repository is read
    # from the process that cannot write, and the branch and the draft pull
    # request come from the one that can (§13).
    #
    # Code-Fix's explanation is judged through the agents' provider, so its
    # judge's answers sit in the incident's own series, in order, at the judges'
    # model and effort.
    code_fix = fixes_over(read, write, settings.fixes,
                          conversations_through(models.agents), recorder,
                          repository_of=settings.repository.of,
                          code_search=settings.repository.code_search,
                          model=vendors.model_settings.codefix_model,
                          judge=explanation_judge_over(
                              conversations_through(models.agents),
                              model=vendors.model_settings.judge_model,
                              effort=settings.postmortem.judge_effort))

    return FixPorts(
        propose_fix=code_fix.propose_fix,
        what_argus_did=records.what_argus_did,
        claimed_fix=records.claimed_fix,
        claim_fix=records.claim_fix
    )


def _the_closing(connections: Connections,
                 read: ReadTier,
                 holding: Holding,
                 thresholds: AnomalyThresholds,
                 records: Records,
                 recorder: Recorder,
                 *,
                 settings: Configuration,
                 vendors: Vendors,
                 models: Models,
                 money: MoneyProviders) -> ClosingPorts:
    """What files an incident that is over, and the two writers of it."""
    # The record as the two write-ups read it, each through a port of its own.
    history = HistoryOnRecord(connections)
    # Built once rather than per postmortem: which provider answers which
    # question is a fact about the deployment, and the only thing that differs
    # between two incidents is which incident is being written up.
    #
    # What they are asked is filed as every other call is, in the one log and for the
    # incident whose run the process holds.
    sources = the_sources_for(settings, vendors, money, connections, read, thresholds,
                              Lookups(holding.current_incident, recorder))
    # Each policy built here, once, and not inside what builds a client under it:
    # one its own rules refuse is refused as the process starts, never in the
    # middle of an incident.
    judged_under = judge_policy(vendors.model_settings.judge_model,
                                settings.postmortem.judge_effort)
    # The postmortem's own model and effort, handed over here because this is where an
    # agent is assembled. It is cheaper to serve than the agents that explore, and the
    # clearest candidate for a lower effort: one piece of prose, every figure already
    # measured, and no tools to explore with. The brief is the agent's, and arrives
    # inside the policy it hands out.
    postmortem_written_under = postmortem_policy(vendors.model_settings.postmortem_model,
                                                 settings.postmortem.postmortem_effort)
    # The postmortem's model and effort - one short paragraph, every figure
    # already worded - under no brief of the postmortem's.
    synopsis_written_under = synopsis_policy(vendors.model_settings.postmortem_model,
                                             settings.postmortem.postmortem_effort)

    def judging(replay: Replay) -> LLMClient:
        """The grounding judge both writers are read by, at the judges' model and
        its own provider."""
        return build_llm_client(models.grounding_judge, replay, judged_under)

    postmortem_writer = PostmortemWriter(
        history=history,
        sources=sources,
        client_for=lambda replay: build_llm_client(models.agents, replay, postmortem_written_under),
        judge_for=judging,
        recorder=recorder,
        # Asked of the claim held, as `acting_for` is: on a run's last try a
        # model that cannot be reached ends the write-up rather than the run,
        # which no later try would write up.
        last_try=holding.on_its_last_try,
        # The relay is a process of its own: an incident over within seconds is
        # read before it says the first line, unless this waits.
        told_first=waiting_to_have_told(
            lambda incident_id: has_passed(connections, CHAT_RELAY, incident_id),
            settings.postmortem.postmortem_waits_for_the_relay_seconds
        )
    )
    synopsis_writer = SynopsisWriter(
        incidents=history,
        money=sources.money,
        client_for=lambda replay: build_llm_client(models.agents, replay, synopsis_written_under),
        judge_for=judging,
        address_of=lambda incident_id: the_incident_page(settings.address.argus_base_url,
                                                         incident_id),
        recorder=recorder,
        # As the postmortem's: on a run's last try only.
        last_try=holding.on_its_last_try
    )

    return ClosingPorts(
        actions_taken=records.actions_taken,
        # Filed whether or not this deployment searches memory: the store is a
        # view of the rows, and memory switched on later delivers them all.
        remember_incident=records.memory,
        write_postmortem=postmortem_writer.write,
        record_postmortem=records.postmortem,
        write_synopsis=synopsis_writer.write,
        record_synopsis=records.synopsis
    )


def _the_walk(connections: Connections,
              holding: Holding,
              records: Records,
              publisher: Publisher,
              *,
              settings: Configuration) -> WalkPorts:
    """What every step runs inside, and what several of them share."""
    return WalkPorts(
        transition_incident=records.transition,
        discard_the_interrupted_step=records.discard_the_interrupted_step,
        publisher=publisher,
        ended_by_a_person=ended_by_a_person_via(connections),
        still_held=still_held_via(connections, holding),
        last_try=holding.on_its_last_try,
        wait_for_people=waiting_for_people_via(connections, events_into_connection),
        leads_of=records.leads,
        max_rounds=settings.investigation.investigation_max_rounds
    )


def the_sources_for(settings: Configuration,
                    vendors: Vendors,
                    money: MoneyProviders,
                    connections: Connections,
                    read: ReadTier,
                    thresholds: AnomalyThresholds,
                    lookups: Lookups) -> Sources:
    """Every source a postmortem reads, each answered by the provider this
    deployment is configured for, and each of the four the worker asks itself filed
    through `lookups`. What the read tier answers is filed by its client.
    """
    return the_real_sources(
        settings.costs, connections, thresholds,
        metrics_between=read.get_metrics_summary,
        rule_as_defined=read.get_alert_rule,
        # How late the metrics source reports a minute.
        metrics_reporting_lag_minutes=settings.windows.metrics_reporting_lag_minutes,
        # The worker reads the platform and never hears from it, so it holds
        # no webhook secret.
        oncall=on_call_filed(the_oncall_platform_read(vendors.oncall), lookups),
        charges=takings_filed(money.charges, lookups),
        published=rates_filed(money.rates, lookups),
        bands=bands_filed(money.pay_bands, lookups,
                          working_hours_a_year=settings.costs.working_hours_a_year)
    )
