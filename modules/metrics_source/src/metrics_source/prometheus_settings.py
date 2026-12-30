"""Where Prometheus answers, how it tells one service's series from another's, and
what each figure is asked for by where a deployment names its metrics otherwise."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Final, Self

from core import AdapterSettings, AddressStr
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# Where a declared query says which service it asks about: the place of the label's
# matcher in a selector. It is no PromQL, so nothing real is taken for it.
THE_SERVICES_MATCHER: Final = "<service>"

type _Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DeclaredQueries(BaseModel):
    """What a deployment asks for a figure by, in place of the adapter's own query.

    A whole query and not a metric's name, since a latency read off a histogram is
    another expression. Each is named for the bucket's field it fills and is in that
    field's unit, which nothing checks. One left out is asked for as it is by
    default, and any other name is refused: passed over, the figure it was meant for
    would go on being asked for by the default.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    request_volume: _Query | None = None
    error_rate: _Query | None = None
    # The requests a minute answered without failing, which is how a service that has
    # never failed is told from one whose failures are out of sight.
    answered_without_failing: _Query | None = None
    p50_ms: _Query | None = None
    p95_ms: _Query | None = None
    p99_ms: _Query | None = None
    memory_used_bytes: _Query | None = None
    memory_limit_bytes: _Query | None = None
    process_start_time_seconds: _Query | None = None
    cpu_used_cores: _Query | None = None
    cpu_limit_cores: _Query | None = None
    cache_hit_ratio: _Query | None = None

    @model_validator(mode="after")
    def _failures_and_the_rest_are_counted_alike(self) -> Self:
        """Refuses an error rate declared alone. What was answered without failing
        would still be asked for by the default's metric, and every minute before a
        service's first failure would go unread."""
        if self.error_rate is not None and self.answered_without_failing is None:
            raise ValueError("error_rate is declared and answered_without_failing is not, so "
                             "no minute before a service's first failure could be read")

        return self

    def as_declared(self) -> Mapping[str, str]:
        """The queries declared, each by its figure, and none that was left out."""
        return self.model_dump(exclude_none=True)


class PrometheusSettings(AdapterSettings):
    """Where Prometheus answers, and how it tells one service's series from another's.

    A base URL rather than a host, so that the path after it is always
    Prometheus's own: a real Prometheus at its root, or a stand-in mounted under
    a prefix, are the same adapter aimed differently.

    A module of its own beside the adapter, as each source's settings are, so
    that the port names no vendor and a composition root naming what the source
    needs does not import the client that talks to it.
    """

    prometheus_base_url: AddressStr = Field(default=..., min_length=1)

    # The label whose value is a service's name on every series Argus reads. Every
    # exporter asked has to carry it, and not the service's own client alone: the
    # memory limit and the CPU come from the platform's exporters, and are read as not
    # reported where they do not. `namespace` is one where each service has a
    # namespace named after it. Empty reads every series there is, which is
    # right only where this Prometheus watches one service.
    prometheus_service_label: str = Field(default="", pattern=r"^([a-zA-Z_][a-zA-Z0-9_]*)?$")

    # The figures this Prometheus holds under another name or in another shape, as a
    # JSON object of queries. Empty asks for every figure as the adapter does.
    prometheus_queries: DeclaredQueries = DeclaredQueries()

    def why_it_tells_no_services_apart(self, services: Sequence[str]) -> str | None:
        """Why this source reads several services as one, as whoever is refused a
        start by it is told, or `None` where a label tells them apart in every
        query. A label tells any service from any other, so which `services` there
        are is not looked at."""
        if not self.prometheus_service_label:
            return ("PROMETHEUS_SERVICE_LABEL is empty, so every service's metrics are added "
                    "together")

        unmarked = [figure for figure, query in self.prometheus_queries.as_declared().items()
                    if THE_SERVICES_MATCHER not in query]

        if unmarked:
            return (f"PROMETHEUS_QUERIES declares {', '.join(unmarked)} without "
                    f"{THE_SERVICES_MATCHER}, so every service's are read as one")

        return None
