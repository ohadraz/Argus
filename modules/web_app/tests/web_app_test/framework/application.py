"""The two applications this suite drives.

Each built as its process's root builds it (`apps.web`, `apps.webhooks`), on the
database the suite's environment names. `app` is the one an incident is read on, and
hears its alerts from a stand-in, at the stand-in's own route and with no name.
`webhook_app` is the one other systems deliver to, and hears from nobody: a case about a
sender of pushes, an on-call platform or a chat platform stands its own in through the
application's dependency seam. Which vendor answers each port is the root's to choose
and each adapter's suite's to test; the suite cannot import a root, which installs this
module.
"""

from __future__ import annotations

from typing import Final

from postgres import DatabaseSettings
from target_repository import PYTEST_COLLECTS, CodeSearch, SuiteNaming, TargetRepository
from web_app.pages import a_page_app
from web_app.pushes import WatchedRepositories
from web_app.webhooks import a_webhook_app

from web_app_test.framework.senders import AlertsAsArgusWritesThem

# The route the suite's sender of alerts is heard at.
SOME_SENDER: Final = "some-sender"

# The repository the push webhook watches - a case posting a push stands its
# own source in, so whose it is matters to none of them.
SOME_REPOSITORY: Final = "some-owner/some-repository"

app = a_page_app(
    database=DatabaseSettings(),
    alert_sources={SOME_SENDER: AlertsAsArgusWritesThem()}
)

webhook_app = a_webhook_app(
    database=DatabaseSettings(),
    watched=WatchedRepositories(
        repositories=(TargetRepository(name=SOME_REPOSITORY,
                                       deployed_branch="dont-care-branch",
                                       source_paths=(),
                                       suite_naming=SuiteNaming(PYTEST_COLLECTS)),),
        code_search=CodeSearch.BOTH
    ),
    alert_sources={},
    push_sources={},
    oncall_platform=None,
    chat_platforms={}
)
