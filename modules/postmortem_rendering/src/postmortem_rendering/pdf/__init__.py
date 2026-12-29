"""The postmortem and its executive synopsis printed: the words the package works
out, as the bytes of a PDF file.

An extra of the package, `[pdf]`, since the words are read by processes that print
nothing. Whoever prints names this package by its path and installs that extra.
"""

from postmortem_rendering.pdf.pdf import as_pdf
from postmortem_rendering.pdf.synopsis_pdf import synopsis_as_pdf

__all__ = [
    "as_pdf",
    "synopsis_as_pdf"
]
