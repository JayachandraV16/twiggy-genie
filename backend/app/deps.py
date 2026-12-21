"""Shared request helpers: who is calling, and which client is it."""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.services import auth
from app.services.ratelimit import RateLimiter

SESSION_COOKIE = "twiggy_session"
SESSION_SECONDS = 7 * 24 * 3600
GENIE_SECONDS = 15 * 60


def client_key(request: Request) -> str:
    """Behind Render's proxy the LAST X-Forwarded-For entry is the one the proxy added."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded.strip():
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def rate_limited(limiter: RateLimiter):
    """A dependency that answers 429 when the client sends too many requests."""
    def check(request: Request):
        wait = limiter.check(client_key(request))
        if wait:
            raise HTTPException(429, f"Too many requests. Try again in {wait} seconds.",
                                headers={"Retry-After": str(wait)})
    return check


def _unauthorized() -> HTTPException:
    return HTTPException(401, "Log in first, or send a valid bearer token.", headers={"WWW-Authenticate": "Bearer"})


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    header = request.headers.get("authorization")
    if header is not None:  # a bearer header that is wrong is never "rescued" by a cookie
        scheme, _, token = header.partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token:
            raise _unauthorized()
        user = auth.user_for_api_token(db, token)
        if user is None and (uid := auth.read_signed_token(token, "genie")) is not None:
            user = db.get(User, uid)
        if user is None:
            raise _unauthorized()
        return user
    cookie = request.cookies.get(SESSION_COOKIE)
    uid = auth.read_signed_token(cookie, "session") if cookie else None
    user = db.get(User, uid) if uid is not None else None
    if user is None:
        raise _unauthorized()
    return user
