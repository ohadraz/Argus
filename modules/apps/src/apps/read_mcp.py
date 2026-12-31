"""The read tier's root: `argus-read-mcp` (spec §12.1, §13).

`python -m apps.read_mcp`. Which tools there are and what each answers is
`read_mcp_server`'s; this decides what they read through - every platform's
adapter, each holding a read credential alone, the service's logs and its
register, the metrics source and the store passages are searched in - and
serves them.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from typing import Final

from alerting_platform.grafana import Grafana, GrafanaSettings
from core import TelemetrySettings, the_clock
from deployment_platform import DeployedServiceSettings
from deployment_platform.argocd import ArgoCdReads, ArgoCdReadSettings
from evidence_contract import EvidenceWindows
from log_source.target_service import TargetServiceLogs, TargetServiceLogSettings
from mcp_transport import ReadMcpEndpoint
from metrics_source.prometheus_adapter import Prometheus
from metrics_source.prometheus_settings import PrometheusSettings
from postgres import DatabaseSettings, open_pool
from read_mcp_server import build_server
from repository_index import IndexSettings
from service_register.target_service import TargetServiceRegister, TargetServiceRegisterSettings
from target_repository import RepositorySettings
from telemetry import start_telemetry

from apps.adapters.code_host import (
    CodeHostReadSettings,
    the_code_host_read,
)
from apps.adapters.embedding import the_embedder_for
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.adapters.vector_search import VectorStoreSettings, a_search_opened_on_first_use
from apps.starting.database import BETWEEN_ASKS, once_the_database_answers
from apps.starting.deployed import the_undeclared_named
from apps.starting.floors import the_floor_is_its_models
from apps.starting.services import each_service_read_alone
from apps.starting.told import what_a_process_was_told

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-read-mcp"


def the_one_service_declared(settings: RepositorySettings) -> str | None:
    """The service this deployment declares, where it declares exactly one.

    What a source serving one service's data is told it holds, so that asked about
    another it can refuse. `None` for a declaration of none or of several, which
    says of no one service that the data is its.
    """
    declared = [entry.service for entry in settings.target_repositories]

    return declared[0] if len(declared) == 1 else None


@dataclass(frozen=True)
class DeclaredForTheTier:
    """What a deployment declares that this tier may be refused for: its services,
    the sources that read them, and the index searched by meaning."""

    repository: RepositorySettings
    logs: TargetServiceLogSettings
    prometheus: PrometheusSettings
    index: IndexSettings


def fit_to_start_on(declared: DeclaredForTheTier) -> DeclaredForTheTier:
    """`declared` as it was handed over, once every start-up check has passed it.

    Refused where it declares several services that a source here would read as one
    (`each_service_read_alone`), and where it searches by meaning with another
    embedding model than its floor was measured for (`the_floor_is_its_models`).

    Handed back rather than only looked at, so that `main` has its settings from
    here: a check it did not ask for would leave it with none.
    """
    each_service_read_alone(declared.repository,
                            declared.logs.why_it_tells_no_services_apart,
                            declared.prometheus.why_it_tells_no_services_apart)

    if declared.repository.code_search.keeps_an_index:
        the_floor_is_its_models(declared.index, model="repository_index_embedding_model",
                                floor="repository_index_similarity_floor")

    return declared


def main() -> None:
    """The process: the environment read where it starts, then serve until killed.

    The only place in this tier that reads the environment - every module's
    settings and each vendor's, every adapter's from its own. Everything below is
    handed the part of the answer it reads, which is what makes the tier a
    property of the types rather than of what the deployment happened to put in
    the environment.

    A pool rather than a connection, and held open for the life of the process:
    the index's watermark is read on every search by meaning, and a handshake
    per question is one a model waits through. It reads one row and writes
    none - a database arriving in the read tier does not make the read tier
    capable of writing (§13). A database out of reach is waited for, and nothing is
    served until it answers.

    A deployment this tier may not start on is refused before anything is opened
    (`fit_to_start_on`).

    Its telemetry is started first and closed last, so what it collected in its
    final seconds is on disk.
    """

    the_clock()
    declared = fit_to_start_on(DeclaredForTheTier(repository=RepositorySettings(),
                                                  logs=TargetServiceLogSettings(),
                                                  prometheus=PrometheusSettings(),
                                                  index=IndexSettings()))
    the_one_service = the_one_service_declared(declared.repository)
    database = DatabaseSettings()
    windows = EvidenceWindows()
    deployed = DeployedServiceSettings()

    with (
        start_telemetry(TelemetrySettings(), _SERVICE,
                        also=to_the_trace_backend(TraceBackendSettings())),
        once_the_database_answers(lambda: open_pool(database, holding=None),
                                  pause=BETWEEN_ASKS) as pool,
        # Every platform's adapter, built here and handed on as its port, so that no tool
        # names an address, and closed on the way out: each keeps its connections, which
        # every tool's thread shares.
        #
        # The service's logs. What is at that address is one service's, and the
        # declaration says whose.
        closing(TargetServiceLogs(declared.logs, written_by=the_one_service)) as logs,
        # The metrics source, which is also what says what a rule's series measures: the
        # one adapter that may read a query.
        closing(Prometheus(declared.prometheus, reported_by=the_one_service)) as metrics,
        # The deployment platform's reads, under the read credential alone, since its
        # settings have nowhere to put the one that rolls back. What the platform calls
        # each service is this deployment's to declare, and the worker holds the write
        # tier to the same.
        closing(ArgoCdReads(
            ArgoCdReadSettings(), the_undeclared_named(deployed, beside=declared.repository).of
        )) as deployments,
        # The code host's reading side, under the read credential alone for the same reason.
        the_code_host_read(CodeHostReadSettings()) as code_host,
        # The service register, which has no credential to give.
        closing(TargetServiceRegister(TargetServiceRegisterSettings())) as register,
        closing(Grafana(GrafanaSettings())) as alerting
    ):
        store = VectorStoreSettings()
        # The store's reading side, one for each repository's collection - the one
        # the catch-up loop fills, which pairs a repository with its collection the
        # same way, from the same settings. Each opens on first use, so a tier that
        # never searches by meaning - or offers no such tool - reaches no store.
        searches = declared.index.opened_for_each(
            declared.repository.repositories,
            lambda collection: a_search_opened_on_first_use(store, collection=collection)
        )

        build_server(
            ReadMcpEndpoint(),
            # The windows a read derives and is bounded by.
            windows,
            logs,
            metrics,
            deployments,
            code_host,
            register,
            # The repository that holds a service, as this deployment declares it,
            # and which ways code is searched.
            declared.repository.of,
            declared.repository.code_search,
            declared.index,
            # Where a repository's passages are searched, handed on as the port,
            # which can only search.
            lambda searched: searches[searched],
            # The model a question is embedded with, handed on as the port - the
            # one the index was built with. It loads on first use, so a tier that
            # never searches by meaning loads no model.
            the_embedder_for(declared.index.repository_index_embedding_model),
            alerting,
            metrics.classify,
            pool.connection,
            told=what_a_process_was_told(declared.repository, windows, deployed)
        ).serve()


if __name__ == "__main__":
    main()
