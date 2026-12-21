from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.routes_auth import router as auth_router
from app.routes_catalog import router as catalog_router
from app.services.errors import RuleError

app = FastAPI(title="Twiggy Genie")
app.include_router(catalog_router)
app.include_router(auth_router)


@app.exception_handler(RuleError)
async def rule_error(_: Request, error: RuleError):
    """A rule blocked the action. The message says what was blocked and what to try."""
    return JSONResponse(status_code=400, content={"detail": str(error)})


@app.get("/health")
def health():
    """Never touches the database, so uptime pings do not wake Neon."""
    return {"status": "ok"}
