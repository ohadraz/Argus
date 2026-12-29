"""The files a page is drawn with, as a browser is given them."""

from __future__ import annotations

from typing import Any, override

from fastapi.staticfiles import StaticFiles
from starlette.responses import Response


class FreshAssets(StaticFiles):
    """Static files a browser asks about again before it uses its own copy.

    Nothing in a file's address says which version of it is meant, and a browser
    told nothing keeps its copy for as long as it sees fit. After a deployment
    the new page would be drawn with the old stylesheet and the old script. An
    unchanged file is answered with no body, so the asking costs next to nothing.
    """

    @override
    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"

        return response
