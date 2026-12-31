"""The write tier's root: `argus-write-mcp` (spec §12.1, §13).

`python -m apps.write_mcp`. Which tools there are and what each may change is
`write_mcp_server`'s; this decides what they change it through - the flag
provider, the code host and the deployment platform's adapters, each holding
this tier's credential, and the cache store's - and serves them.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import AbstractContextManager, closing
from dataclasses import dataclass
from typing import Final

from cache_store.redis import RedisSettings, RedisStore
from code_host.github import GitHub, GitHubSettings
from core import Sleep, TelemetrySettings, the_clock
from deployment_platform import DeployedServiceSettings
from deployment_platform.argocd import ArgoCd, ArgoCdSettings
from flag_provider.unleash import Unleash, UnleashSettings
from mcp_transport import WriteMcpEndpoint
from postgres import DatabaseSettings, require_schema_at
from target_repository import RepositorySettings
from telemetry import start_telemetry
from write_mcp_server import HoldForAChange, OpensHolds, build_server, holds_in_the_database

from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.starting.database import BETWEEN_ASKS, once_the_database_answers
from apps.starting.deployed import the_undeclared_named
from apps.starting.services import each_service_read_alone, no_service_left_out
from apps.starting.told import what_a_process_was_told

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-write-mcp"


@dataclass(frozen=True)
class DeclaredForTheTier:
    """What a deployment declares that this tier may be refused for: its services, and
    the flags and the cache it changes for them."""

    repository: RepositorySettings
    flags: UnleashSettings
    cache: RedisSettings


def fit_to_start_on(declared: DeclaredForTheTier) -> DeclaredForTheTier:
    """`declared` as it was handed over, once every start-up check has passed it.

    Refused where it declares a service whose flags or cache are looked for nowhere,
    the places being declared for others (`no_service_left_out`), and where it declares
    several whose flags or cache are taken for one (`each_service_read_alone`).

    Handed back rather than only looked at, so that `main` has its settings from
    here: a check it did not ask for would leave it with none.
    """
    no_service_left_out(declared.repository,
                        declared.flags.why_it_leaves_a_service_out,
                        declared.cache.why_it_leaves_a_service_out)
    each_service_read_alone(declared.repository,
                            declared.flags.why_it_tells_no_services_apart,
                            declared.cache.why_it_tells_no_services_apart)

    return declared


def holds_once_the_database_answers(
    settings: DatabaseSettings,
    *,
    asks: Callable[[DatabaseSettings], None] = require_schema_at,
    pause: float = BETWEEN_ASKS,
    sleep: Sleep = time.sleep
) -> AbstractContextManager[HoldForAChange]:
    """The database's own holds, opened once it has answered `asks`, asked again
    every `pause` seconds while it is out of reach. Nothing else is waited for: a
    database with no schema ends the process as it starts.

    Only as the holds are opened. A change asked for while the database is out of
    reach is not waited for: it is refused, by a hold that could not be asked for.
    """
    return holds_in_the_database(
        settings,
        required=lambda asked: once_the_database_answers(
            lambda: asks(asked),
            pause=pause,
            called="asking the database for its schema",
            sleep=sleep
        )
    )


def main(holds: OpensHolds = holds_once_the_database_answers) -> None:
    """The process: the environment read where it starts, then serve until killed.

    The only place in this tier that reads the environment - every module's
    settings and each vendor's, every adapter's from its own - and the one that
    starts its telemetry - closed on the way out, so what it collected last is
    on disk. So are the holds a change is made under, which are the database's
    own runs: `holds` defaults to them, and a suite that serves the real tools
    over a run it stands in for hands its own.

    A deployment this tier may not start on is refused before anything is opened
    (`fit_to_start_on`).
    """

    the_clock()
    declared = fit_to_start_on(DeclaredForTheTier(repository=RepositorySettings(),
                                                  flags=UnleashSettings(),
                                                  cache=RedisSettings()))
    deployed = DeployedServiceSettings()

    with (
        start_telemetry(TelemetrySettings(), _SERVICE,
                        also=to_the_trace_backend(TraceBackendSettings())),
        holds(DatabaseSettings()) as hold_for_a_change,
        # The flag provider's adapter, built here and nowhere else in this tier and
        # handed on as the writes port. Each adapter that keeps connections is closed
        # on the way out, as everything opened here is.
        closing(Unleash(declared.flags)) as flags,
        # The code host's adapter, built here for the same reason and handed on as the
        # writes port: it holds the credential that pushes, and no tool names a route.
        closing(GitHub(GitHubSettings())) as code_host,
        # The deployment platform's, for the same reason: no action names a route. How
        # each service is deployed is this deployment's to declare.
        closing(ArgoCd(
            ArgoCdSettings(), the_undeclared_named(deployed, beside=declared.repository).of
        )) as deployments
    ):
        build_server(
            WriteMcpEndpoint(),
            flags,
            code_host,
            # The repository that holds the service a fix is for, as this
            # deployment declares it.
            declared.repository.of,
            deployments,
            # The cache store's adapter, built here for the same reason and
            # handed on as its port: no action names a command or a client.
            RedisStore(declared.cache),
            hold_for_a_change,
            told=what_a_process_was_told(declared.repository, deployed)
        ).serve()


if __name__ == "__main__":
    main()
