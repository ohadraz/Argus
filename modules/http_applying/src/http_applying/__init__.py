"""What is read off an HTTP request the same way whichever vendor it was made to:
what it fails with, whether one that failed is known not to have been applied, the
moment an answer says it was given, and how a refusal is raised and said by its status."""

from http_applying.answering import REQUEST_FAILED, raise_for_status, the_status_said
from http_applying.applying import known_not_applied
from http_applying.dating import DATE_HEADER, the_date_on

__all__ = [
    "DATE_HEADER",
    "REQUEST_FAILED",
    "known_not_applied",
    "raise_for_status",
    "the_date_on",
    "the_status_said"
]
