"""Static Runtime UI assets with safe SPA fallback for Blueprint page paths."""

from __future__ import annotations

from pathlib import PurePosixPath

from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles


class RuntimeUIFiles(StaticFiles):
    """Serve existing assets and return the app shell for extensionless routes.

    Paths under ``/api`` never reach the static files or the SPA fallback: an API route
    that the app did not register answers 404 for every method, not with the app shell.
    """

    async def get_response(self, path: str, scope):
        # StaticFiles passes an OS-normalized relative path (backslashes on Windows).
        normalized = path.replace("\\", "/").lstrip("/")
        if normalized == "api" or normalized.startswith("api/"):
            raise StarletteHTTPException(status_code=404)
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as error:
            if error.status_code != 404 or PurePosixPath(path).suffix:
                raise
            return await super().get_response("index.html", scope)
