"""The application other systems deliver to (spec §7.9): the webhooks that alerts, pushes,
on-call deliveries and the chat arrive at, and whether it is up.

`a_webhook_app` builds it over the senders and platforms its process's root hands it,
each typed as its port. Nothing an incident is read on is here - a page is
`web_pages`'s, and another process's - so this one installs no page and no PDF.
"""

from web_deliveries.chat import HeardChat
from web_deliveries.oncall import HeardOnCall
from web_deliveries.pushes import BRANCH_REF_PREFIX, WatchedRepositories
from web_deliveries.webhooks import a_webhook_app, oncall_platform_of

__all__ = [
    "BRANCH_REF_PREFIX",
    "HeardChat",
    "HeardOnCall",
    "WatchedRepositories",
    "a_webhook_app",
    "oncall_platform_of"
]
