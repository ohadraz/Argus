"""Whether a failed HTTP request is known not to have been applied, and the
moment an answer says it was given."""

from http_applying.applying import known_not_applied
from http_applying.dating import the_date_on

__all__ = [
    "known_not_applied",
    "the_date_on"
]
