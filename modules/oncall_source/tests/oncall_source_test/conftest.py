"""The PagerDuty double, and nothing else.

A case of the adapter on its wire runs it entire - the client PagerDuty's SDK builds,
the requests it makes, the answers it unwraps - and stands in for only what it
cannot be: PagerDuty. The double is what every stack already points at, so
what is exercised here is the same adapter the demo runs, reached the same way.

In a thread rather than a container (`serving_testkit`), because it is a Python
app and not a service; over TLS, with a certificate minted for this suite,
because the SDK will address nothing else. Emptied after each case that names it,
so that incidents staged by one case do not read back as another's.

Started only for a case that names it, so the suite's unit cases start
nothing.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
from pagerduty_double import app as pagerduty_double_app
from pagerduty_double.certificate import a_self_signed_certificate
from serving_testkit import served


@pytest.fixture(scope="session")
def pagerduty_serving() -> Iterator[str]:
    """The double's address, listening for the whole suite and stopped after
    it."""
    with tempfile.TemporaryDirectory(prefix="pagerduty-double-tls-",
                                     ignore_cleanup_errors=True) as written_to:
        certificate, key = a_self_signed_certificate(Path(written_to))

        with served(pagerduty_double_app,
                    ssl_certfile=certificate, ssl_keyfile=key) as base_url:
            yield base_url


@pytest.fixture
def pagerduty(pagerduty_serving: str) -> Iterator[str]:
    """The double's address, for a case that names it, and the double
    emptied after that case - after rather than before, so a case leaves it as
    it found it, and what a failed case staged is still there to read while the
    failure is."""
    yield pagerduty_serving

    httpx2.post(f"{pagerduty_serving}/double-control/reset", verify=False).raise_for_status()
