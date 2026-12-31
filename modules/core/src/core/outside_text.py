"""Words somebody outside Argus wrote, let in as text that can be sent on and kept."""

from __future__ import annotations

import re
from typing import Annotated, Final

from pydantic import AfterValidator

# What a string may hold and neither a UTF-8 body nor a JSON column can: a null
# character, and half of a surrogate pair. A log truncated while it is written opens
# with the first, and a logger that counts characters as Java, JavaScript and .NET do
# leaves the second where it cuts an emoji.
_NOT_TEXT: Final = re.compile("[\x00\ud800-\udfff]")

# What stands where one was, which is what the character is for.
_REPLACED_BY: Final = "\N{REPLACEMENT CHARACTER}"


def as_text_that_keeps(said: str) -> str:
    """`said`, with every character replaced that could not be sent or stored."""
    return _NOT_TEXT.sub(_REPLACED_BY, said)


# For the prose of others alone. A name is not such a word - a service's, a rule's, a
# flag's - since one with a character replaced names something else.
SaidOutside = Annotated[str, AfterValidator(as_text_that_keeps)]
