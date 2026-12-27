"""Test support shared across `alerting_platform`'s own suites."""

from __future__ import annotations

from grafana_double import FIRING, NO_DATA

from alerting_platform_test.framework.grafana_in_process import grafana_holding, grafana_settings

__all__ = [
    "FIRING",
    "NO_DATA",
    "grafana_holding",
    "grafana_settings"
]
