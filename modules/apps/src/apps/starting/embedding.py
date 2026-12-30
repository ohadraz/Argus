"""The embedding model, waited for by a process that embeds in a loop.

Apart from `apps.adapters.embedding`, which a process that embeds what it is asked
imports too, and which waits for nothing.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from background_loop import once_it_answers
from core import Sleep

from apps.adapters.embedding import ModelNotFetched, load_the_model


def the_model_once_it_loads(model: str,
                            *,
                            pause: float,
                            load: Callable[[str], None] = load_the_model,
                            sleep: Sleep = time.sleep) -> None:
    """Has `model` ready before the first text, asked for again every `pause`
    seconds while it cannot be downloaded.

    Nothing else is waited for: a name no model has ends the process as it starts.
    """
    once_it_answers(lambda: load(model), called="loading the embedding model", pause=pause,
                    transient=(ModelNotFetched,), sleep=sleep)
