"""The application this suite drives: the one an incident is read on.

Built as its process's root builds it (`apps.web`), on the database the suite's
environment names. It hears no alerts: the one case about one builds an application of
its own. Which vendor's alerts are heard is the root's to choose and each adapter's
suite's to test; the suite cannot import a root, which installs this module.
"""

from __future__ import annotations

from postgres import DatabaseSettings
from web_pages import a_page_app

app = a_page_app(database=DatabaseSettings(), alert_sources={})
