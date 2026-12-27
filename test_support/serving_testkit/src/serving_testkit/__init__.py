"""An app served on a free port, for a suite whose code under test needs a real
address to talk to: `served`, and `LOOPBACK`, the address it is served at."""

from __future__ import annotations

from serving_testkit.serving import LOOPBACK, served

__all__ = ["LOOPBACK", "served"]
