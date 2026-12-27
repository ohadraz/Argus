"""The app that answers a pay-bands document where BambooHR publishes it.

Left out on purpose: credentials. No key is looked at here, where BambooHR
refuses one that may not read pay bands; that the key is sent, and how, is
`pay_band_source_test/test_bamboohr_adapter.py`'s.
"""

from __future__ import annotations

from typing import Any, Final

from fastapi import FastAPI

# The published bands. `/job-titles` under it is the setup wizard's view, which
# answers with a draft wherever somebody has one, and is not answered here.
_PUBLISHED_PAY_BANDS: Final = "/api/v1/pay-grades-and-bands"


def serving(document: dict[str, Any]) -> FastAPI:
    """The app answering `document`, and a 404 anywhere else."""
    app = FastAPI()

    @app.get(_PUBLISHED_PAY_BANDS)
    def the_published_pay_bands() -> dict[str, Any]:
        return document

    return app
