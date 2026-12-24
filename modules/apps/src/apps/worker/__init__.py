"""The worker's root: what walks incidents (spec §7.1).

`python -m apps.worker`. `process` opens what the process holds and starts the
loop; `assembling` builds what a walk is supplied with, naming every vendor the
worker reads; `tiers` binds Code-Fix over the read tier and the write tier.
"""

from __future__ import annotations

__all__: list[str] = []
