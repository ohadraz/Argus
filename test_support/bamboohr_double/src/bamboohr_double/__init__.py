"""A stand-in for the part of BambooHR that Argus reads: its published pay
grades and bands.

`Level` is one compensation level as BambooHR holds it, `a_level_as_bamboohr_writes`
and `a_document_as_bamboohr_writes` say it as BambooHR does, and `serving` is the
app that answers a document. The document is the case's own, so two servers
share nothing and there is no `/double-control/*` seam. In every stack the pay
bands are the Target Service's own stand-in's, never this.
"""

from bamboohr_double.levels import (
    HOURLY,
    SALARY,
    Level,
    a_document_as_bamboohr_writes,
    a_level_as_bamboohr_writes,
)
from bamboohr_double.server import serving

__all__ = [
    "HOURLY",
    "SALARY",
    "Level",
    "a_document_as_bamboohr_writes",
    "a_level_as_bamboohr_writes",
    "serving"
]
