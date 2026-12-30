"""How an incident reaches a human (spec §7.5).

Nothing in the walk calls anything here. Argus publishes what it does as it
does it, and `relaying` follows that log and says what is new somewhere a
person is - so an incident is reported because it happened, not because
whoever handled it remembered to say so.

Underneath that: `policy` decides which lines a human hears and how loudly, and
`saying` turns that into a message in the channel or a reply in the incident's
thread, through the chat platform's port - which is where the platform itself,
Slack today, is known. The log is followed through
`incident_record.following`, which every reader of it shares.

A process of its own runs it, `apps.relay`, rather than a thread inside the
worker: a worker walking an incident is busy for minutes at a time, and a relay
sharing that process would go quiet exactly while an incident was most worth
hearing about. The two share a table and no code, which is what lets an incident
be reported by a process that was restarted halfway through it.

Offered here is what is asked for what is new on every look (`Relay`), how a
line is to be said (`how_it_is_said`, a `Register`), and the destinations a line
is said to: a channel and its threads (`a_chat_destination`), the people sent
the briefing (`a_briefing`), and the one that chooses between them by register
(`a_destination_per_register`). A destination asks the incident record what
saying a line needs of it through one role (`SayingRecord`), which the relay's
root builds over its connections (`saying_record_over`). Which places those are, of the
ones a deployment names, is `where_argus_posts`. How long the relay waits
between looks is a setting of its own (`RelaySettings`), read by that root.
"""

from communication.policy import Register, how_it_is_said
from communication.posting import WhereArgusPosts, where_argus_posts
from communication.relaying import Destination, Relay
from communication.saying import a_briefing, a_chat_destination, a_destination_per_register
from communication.saying_record import SayingRecord, saying_record_over
from communication.settings import RelaySettings

__all__ = [
    "Destination",
    "Register",
    "Relay",
    "RelaySettings",
    "SayingRecord",
    "WhereArgusPosts",
    "a_briefing",
    "a_chat_destination",
    "a_destination_per_register",
    "how_it_is_said",
    "saying_record_over",
    "where_argus_posts"
]
