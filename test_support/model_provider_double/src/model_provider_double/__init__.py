"""The model provider, held in memory: a double of the port, for suites.

A second adapter of `agent_runtime`'s `ModelProvider`, and never one a process runs:
an answer read from memory would have Argus act on a judgement no model made,
so it lives where nothing that ships can install it. It is held to the port by
the port's own suite, which runs it beside the vendor's adapter over one seed
and asks both the same questions.

`ModelState` is the seed - the provider's name and the answers it gives, in
order: a `Turn`, or the way it fails to give one (`Refusing`, `Truncating`,
`Pausing`, `Rejecting`), each `Given` at once or `Slow` to arrive - and
`InMemoryModel` answers the port from it, keeping each question it was asked
as `Asked`.
"""

from __future__ import annotations

from model_provider_double.in_memory import InMemoryModel
from model_provider_double.state import (
    Answer,
    Asked,
    Given,
    ModelState,
    Pausing,
    Refusing,
    Rejecting,
    Slow,
    Truncating,
)

__all__ = [
    "Answer",
    "Asked",
    "Given",
    "InMemoryModel",
    "ModelState",
    "Pausing",
    "Refusing",
    "Rejecting",
    "Slow",
    "Truncating"
]
