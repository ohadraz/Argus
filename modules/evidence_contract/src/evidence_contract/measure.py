"""What a series measures, in Argus's own words."""

from __future__ import annotations

from enum import StrEnum


class Measure(StrEnum):
    """What a series measures, as far as anything that reads the incident
    needs to know: the error rate every reader is already given, a latency
    every reader is already given at its levels, or something else.

    A contract because three parties name it: whatever reads the metrics says it of a
    rule's series, the rule's standing carries it, and the postmortem is written by it.
    """

    ERROR_RATE = "error_rate"
    LATENCY = "latency"
    OTHER = "other"
