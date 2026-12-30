"""What is done the same way whichever vendor an HTTP request is made to: how the
client that makes it is opened, what it fails with, whether one that failed is known not
to have been applied, the moment an answer says it was given, and how a refusal is raised
and said by its status."""

from http_applying.answering import REQUEST_FAILED, raise_for_status, the_status_said
from http_applying.applying import known_not_applied
from http_applying.dating import DATE_HEADER, the_date_on
from http_applying.opening import open_client

__all__ = [
    "DATE_HEADER",
    "REQUEST_FAILED",
    "known_not_applied",
    "open_client",
    "raise_for_status",
    "the_date_on",
    "the_status_said"
]
