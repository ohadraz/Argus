"""The one model a process keeps loaded, loaded by whoever asks for it first."""

from __future__ import annotations

import threading
from collections.abc import Callable


class LoadedOnce[Model]:
    """The model of a name, loaded by `load` when it is first asked for and kept.

    Kept because loading it is the expensive part and the weights are the same
    for every text. One at a time, and by its name: asked for another, it loads
    that one in place of the first rather than handing the first back.

    Loaded under a lock, because a server answers on a pool of threads and two
    first questions would otherwise each load it. A load that failed keeps
    nothing: the next question tries again.
    """

    def __init__(self, load: Callable[[str], Model]) -> None:
        self._load = load
        self._loading = threading.Lock()
        self._kept: tuple[str, Model] | None = None

    def __call__(self, name: str) -> Model:
        """The model named `name`. Raises whatever loading it raised."""
        with self._loading:
            if self._kept is None or self._kept[0] != name:
                self._kept = (name, self._load(name))

            return self._kept[1]
