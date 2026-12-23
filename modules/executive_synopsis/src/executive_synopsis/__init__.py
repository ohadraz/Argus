"""The executive synopsis (spec §7.6): the incident in one paragraph, for a reader
who will read nothing else.

Written from the stored postmortem rather than beside it. `synopsis_writing_up`
is the whole of it, from the incident's record to the document: it reads the
incident written up through this package's own port (`written_up`), prices the
response from the postmortem's minutes by title (`synopsis_pricing`), and words
the figures and the resolution as the postmortem's page does, by the page's own
rendering (`postmortem_rendering`). `synopsis_writing` then writes the synopsis,
asking the model once, in `synopsis_conversation`, under the policy and the ask
in `synopsis_prompting`, and checking what comes back in `synopsis_checking`.
Its figures are written, and its claims judged, by the Postmortem Writer's own
engine and judge (`postmortem_writing`), which never knows this package.
"""

from __future__ import annotations

from executive_synopsis.synopsis_prompting import (
    OVERVIEW_FIELD,
    OVERVIEW_TOOL_NAME,
    synopsis_policy,
)
from executive_synopsis.synopsis_writing_up import write_synopsis_for
from executive_synopsis.written_up import WrittenUpIncidents

__all__ = [
    "OVERVIEW_FIELD",
    "OVERVIEW_TOOL_NAME",
    "WrittenUpIncidents",
    "synopsis_policy",
    "write_synopsis_for"
]
