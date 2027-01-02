"""`argus-read-mcp` - the tools that only look (spec §12.1, §13).

Built rather than declared. Every tool below needs configuration, and the
process that reads configuration is the process that starts: a server assembled
at import would have bound its windows and its credential before anything could
say which deployment it was in. The process that serves it - its telemetry, its
pool, its adapters - is `apps.read_mcp`.

What the tools close over is the whole of what this tier may know - the windows
it serves, the repositories it reads and the index it searches, none of which has
a field that could hold a credential capable of changing anything. That is the
read tier stated as a type rather than promised in a comment.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Annotated, Final

from alerting_platform import AlertingPlatform, AlertRuleUnreadable
from code_host import CodeHostReads, RepositoryUnreadable
from core import Moment
from core.embedding import Embedder
from deployment_platform import DeploymentPlatformReads
from evidence_contract import (
    READ_TIER_CONTRACT,
    AlertRuleStanding,
    ChangeEvent,
    DeploymentChanges,
    EvidenceWindows,
    LogsRead,
    MetricsRead,
    PodPlacement,
    RolloutAccount,
    RolloutProgress,
    RuleSeries,
    ServiceDependency,
    ServiceScaling,
    Window,
)
from fix_contract import CodeOutsideThePatch, SourceSearched
from log_source import LogSource, LogSourceUnavailable
from mcp_transport import ReadMcpEndpoint, TracedMCPServer
from metrics_source import MetricsSource, MetricsSourceUnavailable, SeriesClassifier
from postgres import Connections
from pydantic import Field
from repository_index import IndexSettings
from service_register import ServiceRegister, ServiceRegisterUnavailable
from target_repository import (
    CodeSearch,
    NoRepositoryDeclared,
    RepositoryOf,
    TargetRepository,
    the_repository_holding,
)

from read_mcp_server import (
    alert_rules,
    deployments,
    descriptions,
    meaning,
    placements,
    repository,
    retrieval,
    rollouts,
    scaling,
)
from read_mcp_server.change_source import ChangeSource, ChangeSourceUnavailable
from read_mcp_server.deploy_history import fetch_deploys
from read_mcp_server.meaning import IndexUnreachable, PassagesOf
from read_mcp_server.placements import PlacementUnreadable
from read_mcp_server.rollouts import RolloutUnreadable
from read_mcp_server.scaling import ScalingUnreadable

logger = logging.getLogger(__name__)

# The failures this tier's tools raise on purpose, each in words written for
# whoever reads them, and so said without their type: a source that would not
# answer, or answered in a way its tool could not read. Anything else a tool
# raises is a failure nobody foresaw, and is said with its type beside it.
_ANTICIPATED: Final[tuple[type[Exception], ...]] = (
    LogSourceUnavailable,
    MetricsSourceUnavailable,
    ChangeSourceUnavailable,
    RepositoryUnreadable,
    RolloutUnreadable,
    ScalingUnreadable,
    AlertRuleUnreadable,
    ServiceRegisterUnavailable,
    PlacementUnreadable,
    IndexUnreachable,
    NoRepositoryDeclared
)


def build_server(endpoint: ReadMcpEndpoint,
                 retrieval_settings: EvidenceWindows,
                 logs: LogSource,
                 metrics: MetricsSource,
                 platform: DeploymentPlatformReads,
                 code: CodeHostReads,
                 register: ServiceRegister,
                 repository_of: RepositoryOf,
                 code_search: CodeSearch,
                 index_settings: IndexSettings,
                 passages_of: PassagesOf,
                 embed: Embedder,
                 rules: AlertingPlatform,
                 classify: SeriesClassifier,
                 connections: Connections,
                 *,
                 told: Mapping[str, str]) -> TracedMCPServer:
    """Registers every read tool against one deployment's configuration.

    A function rather than module-level code, so that importing this module -
    which the tests do - binds no address and builds no server. The settings
    arrive here and are closed over by the registrations below; nothing beneath
    this module reads configuration for itself. Every vendor this tier reads -
    the service's logs, the metrics source, the service register, the store
    passages are searched in, the model a question is embedded with, the
    platforms - arrives already built, as its port, from the process's root
    (`apps.read_mcp`), so nothing here names one.

    A tool that reads source is asked about a service, and `repository_of` says
    which repository holds it: a caller knows what its incident is on, and which
    repository that is is this tier's to say, from what its root declared. Where
    that is none, every such tool refuses, but for the one asked what a deployment
    changed, where it is an answer.

    `told` is what this process was told of what it shares with the others, which
    the server says to whoever asks.

    The tool bodies stay one-line delegations. What they delegate to is where
    the behaviour lives, and where an injection seam a decorated function
    cannot have - a `Callable`-typed default breaks the MCP SDK's schema
    generation - is available to a test.
    """
    mcp = TracedMCPServer(
        "argus-read-mcp",
        host=endpoint.read_mcp_host,
        port=endpoint.read_mcp_port,
        anticipated=_ANTICIPATED,
        contract=READ_TIER_CONTRACT,
        told=told
    )

    _register_telemetry(mcp, retrieval_settings, logs, metrics, platform, code, rules)
    _register_repository(mcp, repository_of, platform, code)
    _register_rollouts_and_code(mcp, platform, code, repository_of, rules, classify,
                                register)

    # Everything below this line exists only where the deployment keeps an
    # index. Not a tool that answers "no" when asked: a tool that is offered
    # will be called, and one backed by an index nobody builds answers nothing
    # for every description - which a model reads as a fact about the code.
    # Skipping the registration also skips the store client and the model.
    if code_search is CodeSearch.GREP:
        logger.info("search by meaning not offered",
                    extra={"code_search": code_search})

        return mcp

    _register_meaning(mcp, index_settings, repository_of, passages_of, embed, code,
                      connections)

    return mcp


def _register_telemetry(mcp: TracedMCPServer,
                        retrieval_settings: EvidenceWindows,
                        logs: LogSource,
                        metrics: MetricsSource,
                        platform: DeploymentPlatformReads,
                        code: CodeHostReads,
                        rules: AlertingPlatform) -> None:
    """Registers the tools that read what the service did and what changed
    around it: its logs, its metrics and its changes."""
    # The deploy history for a window, as the change channel asks for it. The other
    # channels that read the platform are handed it as well, so one object decides where
    # it is for all of them - and the code host likewise, which says where each revision
    # can be read.
    def deploys(service: str,
                *,
                window: Window,
                excluding_argus_s_own: bool) -> list[ChangeEvent]:
        return fetch_deploys(
            service,
            window=window,
            platform=platform,
            code=code,
            excluding_argus_s_own=excluding_argus_s_own
        )

    changes: ChangeSource = deploys

    # Which series a rule watches, read off its definition on the same platform
    # the rule's standing is read from.
    def series_the_rule_watches(rule: str) -> RuleSeries | None:
        return rules.series_of(rule)

    @mcp.tool()
    def get_log_lines(service: str,
                      alert_time: Moment | None = None,
                      window_start: Moment | None = None,
                      window_end: Moment | None = None,
                      containing: str | None = None) -> LogsRead:
        """Returns what `service` logged over one window of an incident.

        Phase two of the Two-phase retrieval:
        1. call `get_metrics_summary` first, to find the minute the incident
           started,
        2. then ask for a window anchored on that onset - reaching back before
           it, since the cause lands in a minute that still looks healthy.

        `alert_time` is the incident's `T0` and derives the window from
        configured lookback/lookahead;
        `window_start`/`window_end` override it and are cut to the configured
        maximum span, keeping the end. The answer says the window it served, and in
        `remarks` how many lines were left out for having no time.
        All times are ISO-8601 strings, since an `@mcp.tool()` parameter must be
        JSON-schema-representable. Naming neither an alert nor a window reads
        the configured maximum span up to now; `investigation_agent` always
        names a window.
        One entry holds every line of it, its time apart from them.
        `containing` keeps only the entries holding that text, matched without
        regard to case. The behavior itself - and the `fetch` injection
        seam a `Callable` default cannot have on a decorated function - lives in
        `retrieval.get_log_lines`; this is registration only."""
        return retrieval.get_log_lines(
            service,
            alert_time,
            window_start,
            window_end,
            containing,
            settings=retrieval_settings,
            fetch=logs
        )

    @mcp.tool()
    def get_metrics_summary(service: str,
                            alert_time: Moment | None = None,
                            window_start: Moment | None = None,
                            window_end: Moment | None = None,
                            rule: str | None = None) -> MetricsRead:
        """Returns one service's per-minute aggregated metrics for one window of an
        incident.

        Phase one of Two-phase retrieval: cheap enough to read whole, it shows
        the incident's shape - which minutes are anomalous, and whether error
        rate or latency moved - so a caller can locate the onset and anchor a
        log window on it.
        Naming an alert or no window works as in `get_log_lines`. An explicit
        window is cut to the configured maximum span too, keeping its start, and
        the answer says the window it served. `rule` is the uid of the
        alert rule that paged: its own series is read beside the fixed ones and
        carried on each minute as `rule_reading`, with the direction the rule
        fires in. The behavior lives in `retrieval.get_metrics_summary`."""
        return retrieval.get_metrics_summary(
            service,
            alert_time,
            window_start,
            window_end,
            rule,
            settings=retrieval_settings,
            source=metrics,
            series_of=series_the_rule_watches
        )

    @mcp.tool()
    def get_change_events(service: str,
                          window_start: Moment,
                          window_end: Moment,
                          *,
                          excluding_argus_s_own: bool = False) -> list[ChangeEvent]:
        """Returns what changed on a service within one window.

        The third retrieval channel. Metrics locate the minute an incident
        started and logs say what the service said about it; this answers "what
        changed" - which is what a cause is. Ask over a window far wider than
        any log window: a change can precede the symptoms it causes by an
        unbounded lag, and changes are sparse where log lines are not.

        The window is explicit and required - unlike the other two tools, there
        is no alert-time default, because how far back a cause may lie is the
        caller's judgement and not retrieval's.

        Raises rather than returning nothing when the change source cannot be
        reached: "nothing changed" is a conclusion, and an outage is not
        evidence for it. `excluding_argus_s_own` leaves out the changes the
        source says Argus made. The behavior, and the source injection seam,
        live in `retrieval.get_change_events`; this is registration only."""
        return retrieval.get_change_events(
            service, Window(start=window_start, end=window_end), source=changes,
            excluding_argus_s_own=excluding_argus_s_own
        )


def _register_repository(mcp: TracedMCPServer,
                         repository_of: RepositoryOf,
                         platform: DeploymentPlatformReads,
                         code: CodeHostReads) -> None:
    """Registers the tools that read the service's source: searched, listed,
    read, and what a deployment of it changed."""
    @mcp.tool(description=descriptions.SEARCH_REPOSITORY)
    def search_repository(
        service: Annotated[str, Field(description=descriptions.THE_SERVICE)],
        query: Annotated[str, Field(description=descriptions.SEARCH_REPOSITORY_QUERY)],
        ref: Annotated[str, Field(description=descriptions.THE_REF)]
    ) -> SourceSearched:
        """Returns every line in the service's repository at `ref` that
        contains `query` - a substring, not a pattern - as `path:line: text`, and
        beside them what has to be said of the search: that there are more, or that
        they match only once case is ignored.

        Raises rather than answering emptily when the source could not be read:
        "no matches" and "could not look" must not arrive looking alike. What a
        model is told of it is `descriptions.SEARCH_REPOSITORY`. The behavior
        lives in `repository.search_repository`; this is registration only."""
        return repository.search_repository(
            query, ref, the_repository_holding(service, repository_of), code=code
        )

    @mcp.tool(description=descriptions.LIST_REPOSITORY_FILES)
    def list_repository_files(
        service: Annotated[str, Field(description=descriptions.THE_SERVICE)],
        ref: Annotated[str, Field(description=descriptions.THE_REF)]
    ) -> list[str]:
        """Returns every file in the service's repository at `ref`, as
        paths from its root - directories left out.

        Raises rather than returning a short list when the repository could not
        be listed in full, the API truncating its own answer included: a
        listing missing files reads as a repository without them. What a model
        is told of it is `descriptions.LIST_REPOSITORY_FILES`. The behavior
        lives in `repository.list_repository_files`; this is registration
        only."""
        return repository.list_repository_files(
            ref, the_repository_holding(service, repository_of), code=code
        )

    @mcp.tool(description=descriptions.READ_REPOSITORY_FILE)
    def read_repository_file(
        service: Annotated[str, Field(description=descriptions.THE_SERVICE)],
        path: Annotated[str, Field(description=descriptions.READ_REPOSITORY_FILE_PATH)],
        ref: Annotated[str, Field(description=descriptions.THE_REF)]
    ) -> str:
        """Returns what one file in the service's repository says, as
        text, at `ref`.

        Reading is all it does: this process holds no credential that could
        change what it reads (§13). Raises for a path that is not there rather
        than answering emptily - an empty file is a real thing. What a model is
        told of it is `descriptions.READ_REPOSITORY_FILE`. The behavior lives
        behind the code host's reads port; this is registration only."""
        return code.file_at(path, ref,
                            repository=the_repository_holding(service, repository_of).name)

    @mcp.tool(description=descriptions.WHAT_A_DEPLOYMENT_CHANGED)
    def get_what_a_deployment_changed(
        service: Annotated[str, Field(description=descriptions.THE_SERVICE)],
        revision: Annotated[
            str, Field(description=descriptions.WHAT_A_DEPLOYMENT_CHANGED_REVISION)
        ]
    ) -> DeploymentChanges:
        """Returns what one deployment of a service changed - the files that
        differ from the revision deployed before it, and the change made to each
        - and whether the answer names every one of them.

        `revision` is the deploy's own reference; the base is read from the
        deployment history rather than asked for, since a caller naming it
        would be naming a guess. No path is labelled code or configuration -
        that is the repository's business. The answer is bounded and says so
        where it was.

        Six answers are facts rather than failures: a revision no deployment
        has, a deployment of the settings alone, a deployment with nothing before
        it, a service Argus was given no repository for, two revisions not known as
        commits of one repository, and a deployment that changed nothing. A
        repository that could not be compared raises instead, because that last
        answer rules a deployment out. What a model is told of it is
        `descriptions.WHAT_A_DEPLOYMENT_CHANGED`. The behavior lives in
        `deployments.what_a_deployment_changed`; this is registration only."""
        return deployments.what_a_deployment_changed(
            service, revision, platform=platform, code=code,
            repository=repository_of(service)
        )


def _register_rollouts_and_code(mcp: TracedMCPServer,
                                platform: DeploymentPlatformReads,
                                code: CodeHostReads,
                                repository_of: RepositoryOf,
                                rules: AlertingPlatform,
                                classify: SeriesClassifier,
                                register: ServiceRegister) -> None:
    """Registers the tools that read where the service runs and what it
    stands on: its rollout, its placements, what it depends on, the rule that
    paged, and the code around a patch and a revision."""
    @mcp.tool()
    def get_rollout_progress(service: str) -> RolloutProgress:
        """Returns how many of a service's replicas have reached the revision
        being rolled out, and how many have not, as counts.

        The same read as `get_rollout_state` and a different reader. That one
        names the revisions too, for whoever weighs whether a deployment is the
        fault; this answers in numbers alone, for a caller that has just changed
        something and needs to know the change has arrived before it measures
        anything. Mitigation is that caller: until every replica is on the
        revision a rollback returned to, a minute of metrics is a minute the old
        code was still serving, and a recovery measured across those minutes is a
        recovery measured of the wrong deployment.

        Converged is not the same question as *stuck*. How many replicas have
        arrived is a count reaching its target; whether it has taken too long is a
        judgement on a timing this tier cannot know, and it is not made here or
        anywhere the counts are read.

        A platform that could not be reached raises rather than answering that
        the rollout arrived. The behavior lives in
        `rollouts.how_far_the_rollout_has_got`; this is registration only."""
        return rollouts.how_far_the_rollout_has_got(
            service, platform=platform
        )

    @mcp.tool()
    def get_service_scaling(service: str) -> ServiceScaling:
        """Returns how many replicas a service is asked to run now, and the most its
        autoscaler may ask for - no ceiling where no autoscaler sizes it.

        For a caller about to ask for more replicas: an autoscaler at its ceiling takes
        back any count above it. Not offered to a model.

        A platform that could not be reached raises rather than answering that nothing
        scales the service. The behavior lives in `scaling.what_scales_the_service`;
        this is registration only."""
        return scaling.what_scales_the_service(service, platform=platform)

    @mcp.tool()
    def get_code_outside_the_patch(service: str,
                                   files: dict[str, str],
                                   ref: str) -> CodeOutsideThePatch:
        """Returns how the service's own code at `ref` uses what a patch -
        `files`, each path's whole new content - changes, line by line with what
        each line does, every function and class defined outside the patch's
        files, what each file the patch replaces no longer holds, and which of
        them could not be compared: those in no language Argus reads, or that do
        not parse as theirs.

        Read by Code-Fix before its submission is asked anything: a file sent
        with its code left out is sent back with what it lost, and a sentence
        about several pieces of code outside the patch with these rows, because
        what each of those lines does is the syntax tree's to say and not the
        model's. Not offered to a model. A source that could not be
        read raises rather than answering that nothing uses what changed. The
        behavior lives in `repository.read_code_outside_the_patch`; this is
        registration only."""
        return repository.read_code_outside_the_patch(
            files, ref, the_repository_holding(service, repository_of), code=code
        )

    @mcp.tool()
    def get_alert_rule(service: str, rule: str) -> AlertRuleStanding:
        """Returns whether an alert rule has stopped firing for `service`, as of its
        last evaluation, and how the rule reads it - how far back it looks,
        how often it is evaluated, how long it keeps firing once its condition
        stops holding, how long that condition must hold before it fires, and how
        long it may go on saying what it last measured of a service gone from what
        it reads. Whether its series is a figure that service is already read by is
        said of `service`.

        Read by Mitigation, which judges an action on a series alert by the rule
        that paged: the rule defines what is acceptable for the service. And by
        the postmortem, for how long the rule waits before it fires. Not offered
        to a model. A rule that cannot be read raises, and one that measured nothing
        of the service says so, rather than answering normal, which is the answer
        that would confirm whatever was just done. The behavior lives in
        `alert_rules.how_the_rule_stands`; this is registration only."""
        return alert_rules.how_the_rule_stands(
            rule, service=service, rules=rules, classify=classify
        )

    @mcp.tool(description=descriptions.ROLLOUT_STATE)
    def get_rollout_state(
        service: Annotated[str, Field(description=descriptions.THE_SERVICE)]
    ) -> RolloutAccount:
        """Returns whether the deployment a service is running has finished
        arriving - how many replicas are on the revision being rolled out, how
        many are still on the one before it, and whether the rolling update is
        paused.

        Answered as a value - the counts, the revision going out and the one
        before it, each with when it was deployed - and said by whoever reads
        it. A split fleet is not a verdict: whether it has lasted too long is a
        judgement against an onset this tier never sees.

        A platform that could not be reached raises rather than answering that
        the deployment converged. What a model is told of it is
        `descriptions.ROLLOUT_STATE`. The behavior lives in
        `rollouts.how_the_rollout_is_going`; this is registration only."""
        return rollouts.how_the_rollout_is_going(
            service, platform=platform, code=code
        )

    @mcp.tool(description=descriptions.SERVICE_DEPENDENCIES)
    def get_service_dependencies(
        service: Annotated[str, Field(description=descriptions.THE_SERVICE)]
    ) -> list[ServiceDependency]:
        """Returns what a service calls, what each of those is for, and whose
        each is.

        An `ownership` this system does not recognise is reported as written
        and treated as not ours. A service the register holds no entry for
        depends on nothing as far as anybody here knows; a register that could
        not be reached raises rather than answering that. What a model is told
        of it is `descriptions.SERVICE_DEPENDENCIES`. The behavior lives
        behind the service register's port; this is registration only."""
        return register.dependencies_of(service)

    @mcp.tool()
    def get_placements(service: str) -> list[PodPlacement]:
        """Returns where each of a service's replicas runs - the pod, its node,
        the accelerator card that node carries, and when the pod started.

        The channel that reads what no other one holds. A replica the platform
        moved onto another card, with nothing deployed, is in no deployment
        history, no diff and no flag log; it is only in where the pods are, and
        when each began running there.

        Read by the Investigator on every incident, after the onset is found and
        before its model is asked anything - so not offered to a model. A pod
        whose node or start the platform does not say is left out, and a node
        whose card it does not say has none, never a guess at either.

        A platform that could not be reached raises rather than answering that
        the service runs nowhere. The behavior lives in
        `placements.where_the_service_runs`; this is registration only."""
        return placements.where_the_service_runs(service, platform=platform)

    @mcp.tool()
    def branch_contains_revision(service: str, ref: str, revision: str) -> bool:
        """Returns whether `revision` is in the history of `ref` - a branch,
        or a commit - in the service's repository.

        What Code-Fix is told before it reads anything: it reads one branch at
        one commit, and the revision running when the alert fired may have been
        deployed from another that was never merged - so the files it opens are
        not the files that ran. Asked at that commit rather than by the branch's
        name, so the answer is about the files read. Asked by code, never
        offered to a model.

        A repository that could not be reached raises rather than answering
        that the ref does not contain it. The behavior lives behind the code
        host's reads port; this is registration only."""
        return code.contains(ref, revision,
                             repository=the_repository_holding(service, repository_of).name)

    @mcp.tool()
    def get_branch_head(service: str, branch: str) -> str:
        """Returns the commit `branch` of the service's repository points at.

        What Code-Fix reads once, before anything else, and reads every file at
        and writes its fix on: the fix is written on this commit rather than on
        wherever the branch has moved by then, so the patch is written against
        the files it replaces and the same fix asked again writes the same tree.
        Asked by code, never offered to a model.

        A repository that could not be reached raises. The behavior lives
        behind the code host's reads port; this is registration only."""
        return code.head_of(branch,
                            repository=the_repository_holding(service, repository_of).name)


def _register_meaning(mcp: TracedMCPServer,
                      index_settings: IndexSettings,
                      repository_of: RepositoryOf,
                      passages_of: PassagesOf,
                      embed: Embedder,
                      code: CodeHostReads,
                      connections: Connections) -> None:
    """Registers the tools backed by the index of the service's source, for a
    deployment that keeps one."""
    # Bound once, like the fetchers above. The embedder and the store are the
    # odd ones: each opens on first use rather than here, so a server that is
    # started and never asked to search by meaning loads no model and reaches
    # no store. Both arrive as ports: a store's can only search. Which store it
    # is, and the two reads the index's notice is worked out from, wait for the
    # call: each is of the repository the service asked about is held in.
    def indexed_in(target: TargetRepository) -> meaning.IndexedSha:
        return meaning.the_commit_indexed_for(
            target.name, index_settings.recipe(target), connections
        )

    def heads_in(target: TargetRepository) -> meaning.HeadOf:
        return lambda branch: code.head_of(branch, repository=target.name)

    @mcp.tool()
    def get_repository_index_freshness(service: str, ref: str) -> str:
        """Returns what has to be said about the index of the service's
        source before anything it answers is acted on, or an empty string when
        there is nothing to say.

        For whoever is assembling a prompt rather than for a model mid-task:
        the same fact `search_repository_by_meaning` says beside its answers,
        available before the first one is asked for. An index is built off any
        incident's path, so it can describe an older commit than the one being
        fixed - and a model that learns that from a result it has already acted
        on has learned it a turn too late.

        The behavior lives in `meaning.the_index_notice`; this is registration
        only."""
        target = the_repository_holding(service, repository_of)

        return meaning.the_index_notice(ref=ref, head_of=heads_in(target),
                                        indexed_sha=indexed_in(target))

    @mcp.tool(description=descriptions.SEARCH_REPOSITORY_BY_MEANING)
    def search_repository_by_meaning(
        service: Annotated[str, Field(description=descriptions.THE_SERVICE)],
        description: Annotated[
            str, Field(description=descriptions.SEARCH_REPOSITORY_BY_MEANING_DESCRIPTION)
        ],
        ref: Annotated[str, Field(description=descriptions.THE_REF)]
    ) -> SourceSearched:
        """Returns the passages of the service's source nearest a
        description of what the code does, as `path:start-end` and the source
        itself.

        What is said beside them may be that the index describes an older
        commit than the one asked about, in which case code that changed
        in between may not be findable here yet. Nothing found is a real answer;
        an index nobody has built yet answers no list; and a store that could not be
        reached raises rather than answering emptily. What a model is told of
        it is `descriptions.SEARCH_REPOSITORY_BY_MEANING`. The behavior lives in
        `meaning.search_repository_by_meaning`; this is registration only."""
        target = the_repository_holding(service, repository_of)

        return meaning.search_repository_by_meaning(
            description,
            ref,
            repository=target,
            embed=embed,
            find=meaning.passages_in(passages_of(target)),
            near_enough=index_settings.repository_index_similarity_floor,
            head_of=heads_in(target),
            indexed_sha=indexed_in(target)
        )
