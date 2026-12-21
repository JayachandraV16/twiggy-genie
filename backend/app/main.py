from fastapi import FastAPI

from app.routes_catalog import router as catalog_router

app = FastAPI(title="Twiggy Genie")
app.include_router(catalog_router)


@app.get("/health")
def health():
    """Never touches the database, so uptime pings do not wake Neon."""
    return {"status": "ok"}
