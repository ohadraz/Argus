"""How a service is named in what is stored and in what crosses between two processes.

A field that names the service is `service`, and what is written says `application`: every
stored row, every saved walk and every running process knows it by that key, so a row from
before the field was called what it is stays readable, and an older release reads what this
one writes.
"""

from __future__ import annotations

from typing import Annotated, Final

from pydantic import AliasChoices, ConfigDict, Field

_THE_KEY: Final = "application"

# A service's name, on a model whose configuration is `KEPT_UNDER_ITS_KEY`: read by the key
# or by the field's own name, and written under the key. Not `alias`, which a type checker
# takes for the constructor's argument. And a plain name, not a `type` statement: pydantic
# passes over the aliases of a field declared with one.
TheService = Annotated[str, Field(validation_alias=AliasChoices(_THE_KEY, "service"),
                                  serialization_alias=_THE_KEY)]

# On the model and not at each dump, so that none can leave the key out.
KEPT_UNDER_ITS_KEY: Final = ConfigDict(serialize_by_alias=True)
