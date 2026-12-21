"""Sign-up, login and profile. Checks every input before it reaches the database."""
import re
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User
from app.services import auth
from app.services.errors import RuleError
from app.services.guardrails import normalize_allergen

DIETS = ("veg", "jain", "eggetarian", "nonveg")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_BUDGET = 100_000
# A real hash that no password matches. Used so a missing email takes as long as a wrong password.
_DUMMY_HASH = auth.hash_password(secrets.token_hex(16))


def clean_email(email: object) -> str:
    if not isinstance(email, str) or len(email) > 254 or not EMAIL.match(email.strip()):
        raise RuleError("Enter a valid email address, such as name@example.com.")
    return email.strip().lower()


def clean_password(password: object) -> str:
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        raise RuleError("The password must have 8 to 128 characters.")
    return password


def clean_diet(diet: object) -> str:
    if diet not in DIETS:
        raise RuleError(f"Diet must be one of: {', '.join(DIETS)}.")
    return diet


def clean_allergens(allergens: object) -> list[str]:
    if not isinstance(allergens, (list, tuple)) or len(allergens) > 20:
        raise RuleError("Allergens must be a list of at most 20 names, such as ['peanut', 'tree nut'].")
    names = set()
    for a in allergens:
        if not isinstance(a, str) or not 1 <= len(a.strip()) <= 30:
            raise RuleError("Each allergen must be a name of 1 to 30 characters.")
        names.add(normalize_allergen(a))
    return sorted(names)


def clean_budget(budget: object) -> int | None:
    if budget is None:
        return None
    if isinstance(budget, bool) or not isinstance(budget, int) or not 1 <= budget <= MAX_BUDGET:
        raise RuleError(f"Budget must be a whole number of rupees from 1 to {MAX_BUDGET}.")
    return budget


def clean_text(value: object, field: str, limit: int) -> str:
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise RuleError(f"{field} must be text of at most {limit} characters.")
    return value.strip()


def signup(db: Session, email: str, password: str, name: str = "", address: str = "", city: str = "",
           diet: str = "nonveg", allergens: list[str] | None = None, default_budget: int | None = None) -> User:
    email = clean_email(email)
    password = clean_password(password)
    user = User(
        email=email, password_hash="",
        name=clean_text(name, "Name", 100), address=clean_text(address, "Address", 300),
        city=clean_text(city, "City", 50), diet=clean_diet(diet),
        allergens=clean_allergens(allergens or []), default_budget=clean_budget(default_budget),
    )
    if db.scalar(select(User).where(User.email == email)):
        raise RuleError("An account with this email already exists. Log in instead.")
    user.password_hash = auth.hash_password(password)
    db.add(user)
    db.commit()
    return user


def login(db: Session, email: str, password: str) -> User:
    """Same message for a wrong email and a wrong password, so nobody can probe which emails exist."""
    user = db.scalar(select(User).where(User.email == str(email).strip().lower()))
    ok = auth.verify_password(str(password), user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        raise RuleError("Wrong email or password.")
    return user


def update_profile(db: Session, user: User, **fields) -> User:
    """Change only the fields that are given. If one is invalid, nothing changes."""
    cleaners = {
        "name": lambda v: clean_text(v, "Name", 100), "address": lambda v: clean_text(v, "Address", 300),
        "city": lambda v: clean_text(v, "City", 50), "diet": clean_diet,
        "allergens": clean_allergens, "default_budget": clean_budget,
    }
    unknown = set(fields) - set(cleaners)
    if unknown:
        raise RuleError(f"These fields cannot be changed: {', '.join(sorted(unknown))}.")
    cleaned = {k: cleaners[k](v) for k, v in fields.items()}  # all checked before any change
    for k, v in cleaned.items():
        setattr(user, k, v)
    db.commit()
    return user


def create_eval_user(db: Session, diet: str, allergens: list[str], city: str, budget: int | None) -> tuple[User, str]:
    """A fresh user for the organisers' tests. The password is random and nobody knows it."""
    user = User(
        email=f"eval-{secrets.token_hex(6)}@eval.invalid", password_hash=auth.hash_password(secrets.token_hex(16)),
        name="Eval user", city=clean_text(city, "City", 50), diet=clean_diet(diet),
        allergens=clean_allergens(allergens), default_budget=clean_budget(budget),
    )
    db.add(user)
    db.commit()
    return user, auth.create_api_token(db, user, label="eval")
