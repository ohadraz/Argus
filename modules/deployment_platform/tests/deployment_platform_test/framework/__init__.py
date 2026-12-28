"""What the deployment platform's suites stand the platform up with: the seed
it holds, and Argo CD serving it in-process."""

from __future__ import annotations

from deployment_platform_test.framework.argocd_in_process import (
    argo_cd_holding,
    argo_cd_read_settings,
    argo_cd_settings,
)
from deployment_platform_test.framework.seed import (
    ApplicationState,
    AutoscalerState,
    Container,
    HistoryEntry,
    Node,
    PlatformState,
    Pod,
    PodGeneration,
    Rendering,
)

__all__ = [
    "ApplicationState",
    "AutoscalerState",
    "Container",
    "HistoryEntry",
    "Node",
    "PlatformState",
    "Pod",
    "PodGeneration",
    "Rendering",
    "argo_cd_holding",
    "argo_cd_read_settings",
    "argo_cd_settings"
]
