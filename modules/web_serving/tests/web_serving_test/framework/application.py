"""The application this suite drives: what both of Argus's web applications are built
on, and nothing else of either.

It hears its alerts from a stand-in, at the stand-in's own route and with no name. A
bare one rather than either of the two, which install this package.
"""

from __future__ import annotations

from typing import Final

from fastapi import FastAPI
from postgres import DatabaseSettings
from web_serving import hear_alerts_from, holding_a_pool

from web_serving_test.framework.senders import AlertsAsArgusWritesThem

# The route the suite's sender of alerts is heard at.
SOME_SENDER: Final = "some-sender"

app = FastAPI(lifespan=holding_a_pool(DatabaseSettings()))
hear_alerts_from(app, {SOME_SENDER: AlertsAsArgusWritesThem()})
