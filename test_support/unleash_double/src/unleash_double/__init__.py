"""A stand-in for the part of Unleash that Argus talks to: evaluation, the admin
read of one flag and of what uses a segment, the admin toggle and the event log.

`HeldByUnleash` is what one server holds, and `serving` is the app that answers
for it. A suite builds both, so two servers share nothing and nothing outlives
the case that staged it - which is why there is no `/double-control/*` seam: the
case holds the object. The stacks run the real Unleash, never this.
"""

from unleash_double.provider import HeldByUnleash
from unleash_double.server import serving

__all__ = ["HeldByUnleash", "serving"]
