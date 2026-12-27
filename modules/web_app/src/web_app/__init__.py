"""The web application (spec §7.9): what Argus hears over HTTP, and the pages an
incident is read on.

Offered here are its two applications, each built over what its root hands it:
`a_webhook_app`, which answers what the vendors deliver,
and `a_page_app`, where an incident is read and ended.
The repositories whose pushes the first is told of are `WatchedRepositories`. For
whoever drives it from outside, `oncall_platform_of`, the dependency its routes get the
on-call platform by, and `BRANCH_REF_PREFIX`, the prefix a push names a branch under.
"""

from __future__ import annotations

from web_app.pages import a_page_app
from web_app.pushes import BRANCH_REF_PREFIX, WatchedRepositories
from web_app.webhooks import a_webhook_app, oncall_platform_of

__all__ = [
    "BRANCH_REF_PREFIX",
    "WatchedRepositories",
    "a_page_app",
    "a_webhook_app",
    "oncall_platform_of"
]
