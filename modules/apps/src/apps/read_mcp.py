"""The read tier's root: `argus-read-mcp` (spec §12.1, §13).

`python -m apps.read_mcp`. Which tools there are and what each answers is
`read_mcp_server`'s; this decides what they read through - every platform's
adapter, each holding a read credential alone, the service's logs and its
register, the metrics source and the store passages are searched in - and
serves them.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final

from alerting_platform.grafana import Grafana, GrafanaSettings
from core import TelemetrySettings, the_clock
from deployment_platform.argocd import ArgoCdReads, ArgoCdReadSettings
from evidence_contract import EvidenceWindows, MetricBucket, RuleSeries
from flag_provider.unleash import UnleashFrontend, UnleashFrontendSettings
from log_source.target_service import TargetServiceLogSettings, target_service_logs
from mcp_transport import ReadMcpEndpoint
from metrics_source import MetricsSource
from metrics_source.prometheus_adapter import buckets_between, what_the_series_is
from metrics_source.prometheus_settings import PrometheusSettings
from postgres import DatabaseSettings, open_pool
from read_mcp_server import build_server
from repository_index import IndexSettings
from service_register.target_service import TargetServiceRegister, TargetServiceRegisterSettings
from target_repository import PYTEST_COLLECTS, RepositorySettings, SuiteNaming
from telemetry import start_telemetry

from apps.adapters.code_host import (
    CodeHostReadSettings,
    the_code_host_read,
    the_repository_named_in,
)
from apps.adapters.embedding import the_embedder_for
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.adapters.vector_search import VectorStoreSettings, a_search_opened_on_first_use
from apps.starting.database import BETWEEN_ASKS, once_the_database_answers

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-read-mcp"


def the_minutes_at(settings: PrometheusSettings) -> MetricsSource:
    """The metrics port, bound to the one vendor this deployment reads metrics
    from, so that what the tool is handed names a window and nothing else."""
    def minutes(started_at: datetime,
                ended_at: datetime,
                rule_series: RuleSeries | None) -> list[MetricBucket]:
        return buckets_between(started_at, ended_at, settings, rule_series=rule_series)

    return minutes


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

    Its telemetry is started first and closed last, so what it collected in its
    final seconds is on disk.
    """

    the_clock()
    repository_settings = RepositorySettings()
    database = DatabaseSettings()

    with (
        start_telemetry(TelemetrySettings(), _SERVICE,
                        also=to_the_trace_backend(TraceBackendSettings())),
        once_the_database_answers(lambda: open_pool(database, holding=None),
                                  pause=BETWEEN_ASKS) as pool
    ):
        index = IndexSettings()
        code_host = CodeHostReadSettings()
        repository = repository_settings.the_repository(
            name=the_repository_named_in(code_host),
            suite_naming=SuiteNaming(PYTEST_COLLECTS)
        )
        store = VectorStoreSettings()
        # The store's reading side, one for each repository's collection - the one
        # the catch-up loop fills, which pairs a repository with its collection the
        # same way, from the same settings. Each opens on first use, so a tier that
        # never searches by meaning - or offers no such tool - reaches no store.
        searches = index.opened_for_each(
            (repository,),
            lambda collection: a_search_opened_on_first_use(store, collection=collection)
        )

        build_server(
            ReadMcpEndpoint(),
            # The windows a read derives and is bounded by.
            EvidenceWindows(),
            # The service's logs, built here for the same reason and handed on
            # as their port, so no tool names the address they are read from.
            target_service_logs(TargetServiceLogSettings()),
            the_minutes_at(PrometheusSettings()),
            # The flag provider's adapter, built here for the same reason and
            # handed on as its reads port - holding the evaluation credential
            # alone, since its settings have nowhere to put another.
            UnleashFrontend(UnleashFrontendSettings()),
            # The deployment platform's adapter, built here for the same reason
            # and handed on as its reads port - the read tier's own, holding the
            # read credential alone, since its settings have nowhere to put the
            # one that rolls back.
            ArgoCdReads(ArgoCdReadSettings()),
            # The code host's reading side, built here for the same reason -
            # holding the read credential alone, since its settings have nowhere
            # to put the one that pushes.
            the_code_host_read(code_host),
            # The service register's adapter, built here for the same reason and
            # handed on as its port - holding no credential, since a register of
            # what calls what has none to give.
            TargetServiceRegister(TargetServiceRegisterSettings()),
            # The repository that holds a service - the one this deployment
            # declares, whichever service is asked about - and which ways its
            # code is searched.
            lambda _: repository,
            repository_settings.code_search,
            index,
            # Where a repository's passages are searched, handed on as the port,
            # which can only search.
            lambda searched: searches[searched],
            # The model a question is embedded with, handed on as the port - the
            # one the index was built with. It loads on first use, so a tier that
            # never searches by meaning loads no model.
            the_embedder_for(index.repository_index_embedding_model),
            # The alerting platform's adapter, built here for the same reason and
            # handed on as its port, and the metrics adapter's account of what a
            # rule's series measures beside it - the one adapter that may read a
            # query.
            Grafana(GrafanaSettings()),
            what_the_series_is,
            pool.connection
        ).serve()


if __name__ == "__main__":
    main()
