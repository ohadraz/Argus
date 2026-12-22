"""Exit 0 when something answers HTTP at the address given, 1 when nothing does.

A compose healthcheck for an Argus process that listens: any answer counts,
an error status included, because what is asked is whether the process is up,
not whether a bare GET is a request it serves - an MCP endpoint answers one with
an error, and is up. Only no answer at all (refused, timed out) is not.
"""

from __future__ import annotations

import sys
import urllib.error
import urllib.request
from typing import Final

_SECONDS_TO_WAIT: Final = 2


def main() -> int:
    """Ask the address on the command line once, and say whether it answered."""
    try:
        with urllib.request.urlopen(sys.argv[1], timeout=_SECONDS_TO_WAIT):
            return 0
    except urllib.error.HTTPError:
        return 0
    except OSError:
        return 1


if __name__ == "__main__":
    sys.exit(main())
