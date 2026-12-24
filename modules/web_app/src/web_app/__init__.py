"""The web application (spec §7.9): what Argus hears over HTTP, and the pages an
incident is read on.

Offered here is the application itself, `an_app`, built over the senders and
platforms its root hands it, and the repositories whose pushes it is told of
(`WatchedRepositories`). For whoever drives it from outside, `oncall_platform_of`,
the dependency its routes get the on-call platform by, and `BRANCH_REF_PREFIX`,
the prefix a push names a branch under.
"""

from __future__ import annotations

from web_app.app import an_app, oncall_platform_of
from web_app.pushes import BRANCH_REF_PREFIX, WatchedRepositories

__all__ = [
    "BRANCH_REF_PREFIX",
    "WatchedRepositories",
    "an_app",
    "oncall_platform_of"
]
