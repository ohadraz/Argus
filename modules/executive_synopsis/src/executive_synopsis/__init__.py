"""The executive synopsis (spec §7.6): the incident in one paragraph, for a reader
who will read nothing else.

Written from the stored postmortem rather than beside it. `SynopsisWriter`, in
`synopsis_writing_up`, is the whole of it, from the incident's record to the
document: it reads the incident written up through this package's own port
(`written_up`), prices the response from the postmortem's minutes by title
(`synopsis_pricing`), and words the figures and the resolution as the
postmortem's page does, by the page's own rendering (`postmortem_rendering`).
`synopsis_writing` then writes the synopsis, asking the model once, in
`synopsis_conversation`, under the policy and the ask in `synopsis_prompting`,
and checking what comes back in `synopsis_checking`. Its figures are written, and
its claims judged, as the postmortem's are, by the engine and the judge the two
share (`grounded_writing`): neither writer knows the other.

The worker's root builds the `SynopsisWriter` once, from everything it needs: the
record it reads, the bands it prices at, how its model and its judge are reached,
where an incident's page is, where its receipts go and what it asks of the run it
writes in. None of them is defaulted, so one the root leaves out is a type error
at the root's own line. What it is asked with is the incident.
"""

from __future__ import annotations

from executive_synopsis.synopsis_prompting import (
    OVERVIEW_FIELD,
    OVERVIEW_TOOL_NAME,
    synopsis_policy,
)
from executive_synopsis.synopsis_writing_up import SynopsisWriter
from executive_synopsis.written_up import WrittenUpIncidents

__all__ = [
    "OVERVIEW_FIELD",
    "OVERVIEW_TOOL_NAME",
    "SynopsisWriter",
    "WrittenUpIncidents",
    "synopsis_policy"
]
