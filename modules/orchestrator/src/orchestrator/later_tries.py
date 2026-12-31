"""Which failures a later try of the same run may get past.

One list, because two things answer by it and have to agree: the worker, which
requeues a run whose walk raised one, and a step of the walk that answers every
other failure itself - Code-Fix's, and the filing for long-term memory - and has
to let these through to the worker on all but the run's last try.
"""

from __future__ import annotations

from typing import Final

from agent_runtime import ModelUnavailable
from core.stored import NewerShape
from mitigation_contract import WriteTierUnreachable
from postgres import StoreUnavailable

# Nothing is wrong in the incident: a model, a database or Argus's own write server out
# of reach for now, and a row a newer Argus wrote, which during an upgrade a worker of
# that release may be the next to claim.
A_LATER_TRY_MAY_PASS: Final = (ModelUnavailable, StoreUnavailable, WriteTierUnreachable,
                               NewerShape)
