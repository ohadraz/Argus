"""The graph's edge keys - the vocabulary a router answers in.

Not statuses, though several are spelled like one: a router says which edge to
take, and `next_candidate` and `fixing` are edges no incident is ever *in*.
Each is stated in two places that must agree - the router that returns it, and
the mapping in `build_graph` that resolves it to a node.
"""

from __future__ import annotations

from enum import StrEnum


class Route(StrEnum):
    """An edge a router may answer with."""

    ESCALATED = "escalated"
    FIXING = "fixing"
    INVESTIGATING = "investigating"
    MITIGATING = "mitigating"
    NEXT_CANDIDATE = "next_candidate"
    # Where an incident goes once Code-Fix has had its turn, however that turn went.
    # Named for the destination rather than for an outcome, because by then the
    # outcome is the status's to carry and every one of them gets written up - the
    # incident nothing could be done for most of all.
    POSTMORTEM = "postmortem"
    # Where an incident a person reported resolved goes from wherever the walk was:
    # on to be remembered and written up, past anything still to try.
    RESOLVED = "resolved"
    WITHDRAWN = "withdrawn"
