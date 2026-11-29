"""What the deployment platform's suites stand the platform up with."""

from __future__ import annotations

from deployment_platform_test.framework.argo_world import (
    ArgoWorld,
    argo_cd_read_settings,
    argo_cd_settings,
)

__all__ = ["ArgoWorld", "argo_cd_read_settings", "argo_cd_settings"]
