"""One read of a service's metrics, as the read tier hands it to its callers: every
minute read, and the window they were read over."""

from __future__ import annotations

from pydantic import BaseModel

from evidence_contract.metrics import MetricBucket
from evidence_contract.window import Window


class MetricsRead(BaseModel):
    """What a service's metrics were, minute by minute, over one window.

    `window` is the one that was served, which the ceiling can make narrower than
    the one asked for: a caller that wants the rest asks again from its end.
    """

    window: Window
    buckets: list[MetricBucket]
