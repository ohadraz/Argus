"""The shared kernel: what every module in this workspace is allowed to know.

Two surfaces, and the split is deliberate. `core.models` holds the incident's
own vocabulary, which every context names - the alert, the status, the
references. A type one context owns and others read is in that context's
contract package. Asking a model something is `agent_runtime`'s. What is
exported here is the rest: how a process is configured, which claim of a run it
holds, how an id is minted and how a timestamp is spelled - the vocabulary every
module uses and none of them owns, HTTP's way of carrying a credential among it.
Reaching the database is `postgres`'s. How a day, a level, a span, an amount of
money or a revision is said in words is `wording`'s and `narration`'s.

Configuration is declared, not handed down. `DeclaredSettings` is the base every
module declares the environment variables it owns on - in the package every
process reading them installs, once each - and a process's root builds each and
hands it to the library that declared it. `AdapterSettings` is that base for a
vendor's adapter: its address, its credential, the names in its catalogue. What
the kernel declares itself is `TelemetrySettings`, where every process's
signals go. None of it names a vendor.

`replay` is not flattened into this namespace: it is a coherent surface under
its own name, and its `record` - "keep this call's receipt" - reads as that only
beside it. A bare `record` in the kernel's namespace would say nothing.
"""

from core.addresses import (
    AddressStr,
    PasswordlessAddressStr,
    a_route_over,
    an_address_over,
    refuse_two_credentials,
    without_a_password,
)
from core.answers import text_under
from core.clock import Clock, Now, Sleep, Stopwatch, the_clock_named_by
from core.config import AdapterSettings, DeclaredSettings, TelemetrySettings
from core.declared import WrittenStr, services_left_out
from core.failures import (
    UNREADABLE,
    said_in_its_words,
    said_with_its_type,
    where_out_of_shape,
)
from core.fencing import Fence, Holding, RunLost
from core.http_credentials import AUTHORIZATION_HEADER, BASIC_SCHEME, BEARER_SCHEME
from core.ids import UuidStr, new_id
from core.outside_text import SaidOutside
from core.timestamps import (
    Moment,
    in_real_time,
    parse_iso,
    sleep_on_the_clock,
    the_clock,
    the_minute,
    the_second,
    to_iso,
    utc_now,
)

__all__ = [
    "AUTHORIZATION_HEADER",
    "BASIC_SCHEME",
    "BEARER_SCHEME",
    "AdapterSettings",
    "AddressStr",
    "Clock",
    "DeclaredSettings",
    "Fence",
    "Holding",
    "Moment",
    "SaidOutside",
    "Now",
    "PasswordlessAddressStr",
    "RunLost",
    "Sleep",
    "Stopwatch",
    "TelemetrySettings",
    "UNREADABLE",
    "UuidStr",
    "WrittenStr",
    "a_route_over",
    "an_address_over",
    "in_real_time",
    "new_id",
    "parse_iso",
    "refuse_two_credentials",
    "said_in_its_words",
    "said_with_its_type",
    "services_left_out",
    "sleep_on_the_clock",
    "text_under",
    "the_clock",
    "the_clock_named_by",
    "the_minute",
    "the_second",
    "to_iso",
    "utc_now",
    "where_out_of_shape",
    "without_a_password"
]
