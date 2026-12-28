"""GitHub as a sender of pushes: its push webhook, verified and read into a
`Pushed`, and the only module that knows its header, its signature scheme or a
field of its payload.

Order is the whole of the security here. GitHub signs the bytes it sent, not
anything parsed out of them, so the signature is checked before the body is
read at all: a payload decoded, validated and only then verified is a payload
that ran through a parser on an unauthenticated caller's say-so.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import Mapping
from typing import Any, Final
from urllib.parse import parse_qs

from core import AdapterSettings, said_with_its_type, text_under
from signed_delivery import is_the_signature, the_header

from push_source.failures import PushUnreadable, PushUnverified
from push_source.port import Pushed

logger = logging.getLogger(__name__)

# GitHub's wire vocabulary for a push, named for the fields that carry it.
# `AFTER_FIELD` is the load-bearing one: it is the commit the branch now
# points at, which is the whole of what the endpoint exists to record.
REF_FIELD: Final = "ref"
AFTER_FIELD: Final = "after"
REPOSITORY_FIELD: Final = "repository"
FULL_NAME_FIELD: Final = "full_name"

# The ref of a delivery that names none: no branch is called it.
_NO_BRANCH: Final = ""

# The header the delivery is signed in, and how that signature is spelled.
SIGNATURE_HEADER: Final = "X-Hub-Signature-256"
SIGNATURE_PREFIX: Final = "sha256="

# How a webhook can be told to send its payload. GitHub offers two content
# types: the payload as the body, or - the default of a webhook made through
# its API - as one form field, `payload`, of a form-encoded body. The header
# says which arrived.
CONTENT_TYPE_HEADER: Final = "Content-Type"
FORM_CONTENT_TYPE: Final = "application/x-www-form-urlencoded"
PAYLOAD_FIELD: Final = "payload"


class GitHubPushSettings(AdapterSettings):
    """What the webhook process is told about the pushes it hears: who signs them.

    No credential that reads or writes a repository - nothing here fetches
    anything. Which repository a push must be news of is the code host's
    settings' to name, and the webhook process's root reads it there.
    """

    # The secret GitHub signs its push deliveries with, so Argus can tell a
    # push from anybody who found the endpoint. Empty accepts nothing rather
    # than everything: where no secret is set every delivery is refused - a
    # digest under an empty key is one anybody can compute - which is the
    # right way round for a route open to the internet.
    github_webhook_secret: str = ""


class GitHubPushes:
    """GitHub, as a sender of pushes.

    Holds the secret GitHub signs each delivery with and nothing else: no
    credential that reads or writes a repository, since nothing here fetches
    anything. Built where the web application is wired, and handed on typed as
    `PushSource`.
    """

    def __init__(self, webhook_secret: str) -> None:
        self._webhook_secret = webhook_secret

    def parse_delivery(self, body: bytes, headers: Mapping[str, str], /) -> Pushed | None:
        """The ref a verified delivery moved, and the commit it moved to.

        `None` for a verified delivery naming no commit: GitHub's ping, sent
        when the webhook is created, is one, and is news of nothing.

        Read as either content type GitHub sends. A verified delivery that is
        still no push - no text, no JSON, no object, a form with no payload,
        a repository's name that is missing, or a ref, a commit or a name that is
        no text - is `PushUnreadable`, saying what was wrong as the error that
        found it."""
        _verified(body, the_header(headers, SIGNATURE_HEADER), self._webhook_secret)

        # `ValueError` for bytes that are no text or no JSON, `LookupError` for
        # a form with no payload or a field left off, `AttributeError` for JSON
        # that is no object, `TypeError` for a repository that is none and for a
        # field that holds no text.
        try:
            return _the_push_in(json.loads(
                _the_payload_in(body, the_header(headers, CONTENT_TYPE_HEADER))
            ))
        except (ValueError, LookupError, AttributeError, TypeError) as unreadable:
            raise PushUnreadable(said_with_its_type(unreadable)) from unreadable


def _the_payload_in(body: bytes, content_type: str | None) -> str | bytes:
    """The JSON a delivery carries: the form field GitHub puts it in where the
    delivery is a form, and otherwise the body itself."""
    media_type = (content_type or "").partition(";")[0].strip().lower()

    if media_type == FORM_CONTENT_TYPE:
        return parse_qs(body.decode(), strict_parsing=True)[PAYLOAD_FIELD][0]

    return body


def _the_push_in(push: Any) -> Pushed | None:
    """What a delivery says moved, or `None` for one naming no commit.

    One naming a commit and no ref - a `pull_request` event for a branch that moved
    is one - is a push to no branch, which nothing here is deployed from. Not `None`,
    since it says whose repository it is: a webhook pointed at the wrong deployment is
    found by that.
    """
    if push.get(AFTER_FIELD) is None:
        return None

    return Pushed(repository=text_under(push[REPOSITORY_FIELD], FULL_NAME_FIELD),
                  ref=text_under(push, REF_FIELD) if REF_FIELD in push else _NO_BRANCH,
                  after=text_under(push, AFTER_FIELD))


def _verified(body: bytes, signature: str | None, secret: str) -> None:
    """That these bytes were signed with the secret, or the refusal that they
    were not.

    An empty secret refuses everything: it is a deployment that never set one,
    and a digest under an empty key is one anybody can compute - so without
    this, the deployment that configured nothing would accept every delivery
    signed with nothing.
    """
    if not secret:
        logger.warning("push refused: no webhook secret is configured")
        raise PushUnverified(
            "no webhook secret is configured, so no delivery can be trusted"
        )

    expected = SIGNATURE_PREFIX + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    if not is_the_signature(signature, expected=expected):
        logger.warning("push signature rejected", extra={"signed": signature is not None})
        raise PushUnverified(
            "the delivery is not signed with this deployment's webhook secret"
        )
