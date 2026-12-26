import json
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from mcp.server.transport_security import TransportSecuritySettings

from app.config import check_production, settings
from app.database import SessionLocal
from app.mcp_server import build_mcp
from app.agent.tools import open_tools
from app.routes_auth import router as auth_router
from app.frontend import DEFAULT_DIST, mount_frontend
from app.routes_chat import default_make_llm, default_mcp_url
from app.routes_commerce import router as commerce_router
from app.routes_chat import router as chat_router
from app.routes_group import router as group_router
from app.routes_catalog import router as catalog_router
from app.services import auth
from app.services.errors import RuleError

MCP_PATH = "/mcp"

_twiggy_log = logging.getLogger("twiggy")  # our own messages (model answers, failures) show in the server log
if not _twiggy_log.handlers:
    _twiggy_log.addHandler(logging.StreamHandler())
    _twiggy_log.setLevel(logging.INFO)
    _twiggy_log.propagate = False  # no second copy from the root logger


class BearerGate:
    """Plain ASGI middleware: /mcp answers 401 unless the bearer token is valid. Nothing else is touched."""

    def __init__(self, app, session_factory):
        self.app = app
        self.session_factory = session_factory

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (scope["path"] == MCP_PATH or scope["path"].startswith(MCP_PATH + "/")):
            header = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
            scheme, _, token = header.partition(" ")
            user = None
            if scheme.lower() == "bearer" and token.strip():
                with self.session_factory() as db:
                    user = auth.user_for_bearer(db, token.strip())
            if user is None:
                body = json.dumps({"detail": "Missing or invalid bearer token."}).encode()
                await send({"type": "http.response.start", "status": 401, "headers": [
                    (b"content-type", b"application/json"), (b"www-authenticate", b"Bearer"),
                    (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def create_app(session_factory=SessionLocal, frontend_dist=DEFAULT_DIST) -> FastAPI:
    """A new app each call, because an MCP session manager can only be started once."""
    mcp = build_mcp(session_factory)
    # stateless + JSON: no session ids to lose on a restart, plain JSON replies.
    # DNS-rebinding protection is off: it only allows localhost Host headers, and /mcp needs a bearer token anyway.
    mcp_app = mcp.streamable_http_app(
        streamable_http_path=MCP_PATH, stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        check_production(settings, os.environ)  # fail at start, not on the first request
        async with mcp.session_manager.run():  # a mounted app's own lifespan does not run, so we start it
            yield

    app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
    app.include_router(catalog_router)
    app.include_router(auth_router)
    app.include_router(commerce_router)
    app.include_router(chat_router)
    app.include_router(group_router)
    # Parts the chat route uses. Tests replace them with fakes.
    app.state.session_factory = session_factory
    app.state.open_tools = open_tools
    app.state.make_llm = default_make_llm
    app.state.mcp_url = default_mcp_url()
    app.state.busy = {}  # user id -> start time of the turn in progress (one server only)
    app.router.routes.extend(mcp_app.routes)  # adds POST /mcp
    app.add_middleware(BearerGate, session_factory=session_factory)

    @app.exception_handler(RuleError)
    async def rule_error(_: Request, error: RuleError):
        """A rule blocked the action. The message says what was blocked and what to try."""
        return JSONResponse(status_code=400, content={"detail": str(error)})

    @app.api_route("/health", methods=["GET", "HEAD"])  # some uptime tools send HEAD
    def health():
        """Never touches the database, so uptime pings do not wake Neon."""
        return {"status": "ok"}

    mount_frontend(app, frontend_dist)  # last: the web page answers only what nothing else answered
    return app


app = create_app()
