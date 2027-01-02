"""JSON Schema's own words, which a tool's arguments are written in whoever is offered
them.

Named here alone, for every agent that writes a tool's arguments by hand and for
whatever reads them back. How an offer is laid out around them for one provider is that
provider's adapter's to say (`llm_anthropic`).
"""

from __future__ import annotations

from typing import Final

# What a node says of itself.
TYPE_KEY: Final = "type"
DESCRIPTION_KEY: Final = "description"
ENUM_KEY: Final = "enum"
ANY_OF_KEY: Final = "anyOf"
# What an object's says of the keys it takes.
PROPERTIES_KEY: Final = "properties"
REQUIRED_KEY: Final = "required"
ADDITIONAL_PROPERTIES_KEY: Final = "additionalProperties"
# What an array's says of what it holds.
ITEMS_KEY: Final = "items"
MIN_ITEMS_KEY: Final = "minItems"

# The types a node may be of.
OBJECT_TYPE: Final = "object"
ARRAY_TYPE: Final = "array"
STRING_TYPE: Final = "string"
INTEGER_TYPE: Final = "integer"
NUMBER_TYPE: Final = "number"
BOOLEAN_TYPE: Final = "boolean"
NULL_TYPE: Final = "null"
