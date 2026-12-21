"""Sign-up, login, profile and the organisers' test-token endpoint."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import SESSION_COOKIE, SESSION_SECONDS, current_user, rate_limited
from app.models import User
from app.services import accounts, auth
from app.services.errors import RuleError
from app.services.ratelimit import auth_limiter, eval_token_limiter

router = APIRouter(prefix="/api")


# Fields are typed Any on purpose: accounts.py checks them all and gives one clear message.
class SignupBody(BaseModel):
    email: Any
    password: Any
    name: Any = ""
    address: Any = ""
    city: Any = ""
    diet: Any = "nonveg"
    allergens: Any = None
    default_budget: Any = None


class LoginBody(BaseModel):
    email: Any
    password: Any


class EvalTokenBody(BaseModel):
    diet: Any = "nonveg"
    allergens: Any = []
    city: Any = ""
    budget: Any = None


def profile(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "address": user.address, "city": user.city,
            "diet": user.diet, "allergens": user.allergens, "default_budget": user.default_budget}


def set_session_cookie(request: Request, response: Response, user: User) -> None:
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(SESSION_COOKIE, auth.make_signed_token(user.id, "session", SESSION_SECONDS),
                        max_age=SESSION_SECONDS, httponly=True, samesite="lax", secure=https, path="/")


@router.post("/auth/signup", status_code=201, dependencies=[Depends(rate_limited(auth_limiter))])
def signup(body: SignupBody, request: Request, response: Response, db: Session = Depends(get_db)):
    user = accounts.signup(db, **body.model_dump())
    set_session_cookie(request, response, user)
    return profile(user)


@router.post("/auth/login", dependencies=[Depends(rate_limited(auth_limiter))])
def login(body: LoginBody, request: Request, response: Response, db: Session = Depends(get_db)):
    try:
        user = accounts.login(db, body.email, body.password)
    except RuleError as e:
        raise HTTPException(401, str(e))
    set_session_cookie(request, response, user)
    return profile(user)


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return profile(user)


@router.patch("/me")
def update_me(body: dict[str, Any], user: User = Depends(current_user), db: Session = Depends(get_db)):
    return profile(accounts.update_profile(db, user, **body))


@router.post("/eval/token", dependencies=[Depends(rate_limited(eval_token_limiter))])
def eval_token(body: EvalTokenBody, db: Session = Depends(get_db)):
    _, token = accounts.create_eval_user(db, body.diet, body.allergens, body.city, body.budget)
    return {"token": token}
