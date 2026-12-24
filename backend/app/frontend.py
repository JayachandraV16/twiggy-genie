"""Serve the built React app from the same server, so the whole product is one URL."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

# frontend/dist sits next to backend/ (in the Docker image: /app/frontend/dist).
DEFAULT_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
API_PREFIXES = ("api", "mcp", "health")  # these paths are never answered with the web page


def mount_frontend(app: FastAPI, dist: Path = DEFAULT_DIST) -> bool:
    """Add the web page routes. Does nothing (and returns False) if the app was not built."""
    dist = Path(dist).resolve()
    index = dist / "index.html"
    if not index.is_file():
        return False

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str):
        first = path.split("/", 1)[0]
        if first in API_PREFIXES:  # an unknown API path is a 404 in JSON, not the web page
            return JSONResponse({"detail": "Not found"}, status_code=404)
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist in candidate.parents:  # a real file inside dist, never outside
            long_cache = "assets" in candidate.relative_to(dist).parts[:1]  # built assets have hashed names
            return FileResponse(candidate, headers={"Cache-Control": "public, max-age=31536000, immutable"} if long_cache else None)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})  # any other page: the app decides

    return True
