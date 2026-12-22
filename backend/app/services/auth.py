"""Passwords, API tokens and signed tokens. Standard library only."""
import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ApiToken, User
from app.services.timeutil import now_utc

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1


# ---- passwords: scrypt is slow on purpose, and each password gets its own random salt ----
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return "$".join(["scrypt", str(SCRYPT_N), str(SCRYPT_R), str(SCRYPT_P),
                     base64.b64encode(salt).decode(), base64.b64encode(digest).decode()])


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        check = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt),
                               n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(check, base64.b64decode(digest))
    except (ValueError, TypeError, AttributeError):
        return False


# ---- API tokens: only the hash is stored, so a database leak gives no usable token ----
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_api_token(db: Session, user: User, label: str = "") -> str:
    """Returns the token ONCE. It cannot be read back later."""
    token = "tw_" + secrets.token_urlsafe(32)
    db.add(ApiToken(user_id=user.id, token_hash=_token_hash(token), label=label))
    db.commit()
    return token


def user_for_api_token(db: Session, token: str) -> User | None:
    row = db.scalar(select(ApiToken).where(ApiToken.token_hash == _token_hash(token)))
    return db.get(User, row.user_id) if row else None


def user_for_bearer(db: Session, token: str) -> User | None:
    """The user for a bearer token: an API token, or a short-lived signed 'genie' token."""
    user = user_for_api_token(db, token)
    if user is None and (uid := read_signed_token(token, "genie")) is not None:
        user = db.get(User, uid)
    return user


# ---- signed tokens: payload + HMAC signature, with a kind and an expiry ----
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str) -> str:
    return _b64(hmac.new(settings.secret_key.encode(), body.encode(), hashlib.sha256).digest())


def make_signed_token(user_id: int, kind: str, seconds: int, now: datetime | None = None) -> str:
    """kind separates uses: a 'session' token must not work as a 'genie' token."""
    payload = {"sub": user_id, "kind": kind, "exp": int(now_utc(now).timestamp()) + seconds}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return body + "." + _sign(body)


def read_signed_token(token: str, kind: str, now: datetime | None = None) -> int | None:
    """The user id if the token is genuine, of this kind and not expired. Otherwise None."""
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(signature, _sign(body)):
            return None
        payload = json.loads(_unb64(body))
        if payload["kind"] != kind or int(now_utc(now).timestamp()) >= payload["exp"]:
            return None
        return int(payload["sub"])
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
