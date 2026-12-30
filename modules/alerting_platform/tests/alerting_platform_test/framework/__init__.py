"""Test support shared across `alerting_platform`'s own suites."""

from __future__ import annotations

from grafana_double import FIRING, NO_DATA

from alerting_platform_test.framework.grafana_in_process import grafana_holding, grafana_settings
from alerting_platform_test.framework.grafana_over_http import (
    Answers,
    a_grafana_answering,
    a_grafana_nothing_reaches,
)

__all__ = [
    "FIRING",
    "NO_DATA",
    "Answers",
    "a_grafana_answering",
    "a_grafana_nothing_reaches",
    "grafana_holding",
    "grafana_settings"
]
