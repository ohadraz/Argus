"""What the deployment platform's suites stand the platform up with."""

from __future__ import annotations

from deployment_platform_test.framework.argocd_in_process import (
    argo_cd_holding,
    argo_cd_read_settings,
    argo_cd_settings,
)

__all__ = ["argo_cd_holding", "argo_cd_read_settings", "argo_cd_settings"]
