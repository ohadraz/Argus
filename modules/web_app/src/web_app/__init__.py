"""The web application (spec §7.9): what Argus hears over HTTP, and the pages an
incident is read on.

Two applications, each built over what its root hands it and each a process of its
own: `web_app.webhooks.a_webhook_app`, which answers what the vendors deliver, and
`web_app.pages.a_page_app`, where an incident is read and ended.

This file offers neither. Importing any module of a package runs its front first, so
one that offered both would load every page into the process that hears alerts, and
a page that failed to import would keep that process from starting. Each root names
the module of its own application instead.
"""

from __future__ import annotations

__all__: list[str] = []
