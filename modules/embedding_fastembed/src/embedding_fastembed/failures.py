"""How a model fails to be had, where waiting may mend it."""

from __future__ import annotations


class ModelNotFetched(Exception):
    """The model's files are not on this disk and could not be downloaded for now.

    Raised by `load` alone. An embedder asked for a vector raises whatever the
    library did, since a server says that failure to a model as it came.
    """
