"""Where Prometheus answers, and how it tells one service's series from another's."""

from __future__ import annotations

from core import AdapterSettings
from pydantic import Field


class PrometheusSettings(AdapterSettings):
    """Where Prometheus answers, and how it tells one service's series from another's.

    A base URL rather than a host, so that the path after it is always
    Prometheus's own: a real Prometheus at its root, or a stand-in mounted under
    a prefix, are the same adapter aimed differently. The default is the Target
    Environment's stand-in, mounted under the shop's prefix.

    A module of its own beside the adapter, as each source's settings are, so
    that the port names no vendor and a composition root naming what the source
    needs does not import the client that talks to it.
    """

    prometheus_base_url: str = "http://localhost:8080/prometheus"

    # The label whose value is a service's name on every series Argus reads. Every
    # exporter asked has to carry it, and not the service's own client alone: the
    # memory limit and the CPU come from the platform's exporters, and a minute with
    # no CPU reading is not reported at all. `namespace` is one where each service
    # has a namespace named after it. Empty reads every series there is, which is
    # right only where this Prometheus watches one service.
    prometheus_service_label: str = Field(default="", pattern=r"^([a-zA-Z_][a-zA-Z0-9_]*)?$")

    @property
    def why_it_tells_no_services_apart(self) -> str | None:
        """Why this source reads several services as one, as whoever is refused a
        start by it is told, or `None` where a label tells them apart."""
        if self.prometheus_service_label:
            return None

        return ("PROMETHEUS_SERVICE_LABEL is empty, so every service's metrics are added "
                "together")
