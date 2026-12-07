"""How an HTTP request carries a credential: the header and the schemes in it.

HTTP's own vocabulary rather than any vendor's (RFC 9110 §11.6.2, RFC 6750 for
`Bearer`, RFC 7617 for `Basic`), and so declared once here, where every adapter
that sends a credential and every test that reads one back imports it.
"""

from __future__ import annotations

from typing import Final

AUTHORIZATION_HEADER: Final = "Authorization"
BEARER_SCHEME: Final = "Bearer"
BASIC_SCHEME: Final = "Basic"
