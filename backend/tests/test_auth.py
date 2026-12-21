from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import ApiToken, User
from app.services import accounts, auth
from app.services.errors import RuleError
from tests.conftest import NOON


# ---- passwords ----
def test_password_roundtrip_and_wrong_password():
    h = auth.hash_password("correct horse")
    assert auth.verify_password("correct horse", h) is True
    assert auth.verify_password("correct hors", h) is False
    assert auth.verify_password("", h) is False


def test_hash_does_not_contain_the_password_and_is_salted():
    h1, h2 = auth.hash_password("correct horse"), auth.hash_password("correct horse")
    assert "correct horse" not in h1 and h1 != h2


@pytest.mark.parametrize("stored", ["", "garbage", "scrypt$1$2", "md5$1$2$3$4$5", "scrypt$x$y$z$!!$!!", None])
def test_malformed_stored_hash_is_refused_not_crashed(stored):
    assert auth.verify_password("anything", stored) is False


# ---- API tokens ----
def test_api_token_is_stored_only_as_hash(db, make_user):
    u = make_user()
    token = auth.create_api_token(db, u)
    stored = db.scalar(select(ApiToken)).token_hash
    assert token.startswith("tw_") and token not in stored and len(stored) == 64
    assert auth.user_for_api_token(db, token).id == u.id


def test_wrong_or_empty_api_token_finds_nobody(db, make_user):
    u = make_user()
    token = auth.create_api_token(db, u)
    for bad in ["", "tw_", token + "x", token[:-1], "tw_" + "a" * 43]:
        assert auth.user_for_api_token(db, bad) is None


def test_each_token_belongs_to_its_own_user(db, make_user):
    a, b = make_user(), make_user()
    ta, tb = auth.create_api_token(db, a), auth.create_api_token(db, b)
    assert ta != tb
    assert auth.user_for_api_token(db, ta).id == a.id and auth.user_for_api_token(db, tb).id == b.id


# ---- signed tokens ----
def test_signed_token_roundtrip():
    t = auth.make_signed_token(7, "session", 60, now=NOON)
    assert auth.read_signed_token(t, "session", now=NOON + timedelta(seconds=59)) == 7


def test_signed_token_expires():
    t = auth.make_signed_token(7, "session", 60, now=NOON)
    assert auth.read_signed_token(t, "session", now=NOON + timedelta(seconds=60)) is None


def test_signed_token_of_one_kind_does_not_work_as_another():
    t = auth.make_signed_token(7, "session", 60, now=NOON)
    assert auth.read_signed_token(t, "genie", now=NOON) is None


def test_tampered_signed_token_is_refused():
    t = auth.make_signed_token(7, "session", 60, now=NOON)
    body, sig = t.split(".")
    other_body = auth.make_signed_token(8, "session", 60, now=NOON).split(".")[0]
    assert auth.read_signed_token(other_body + "." + sig, "session", now=NOON) is None  # new user id, old signature
    assert auth.read_signed_token(body + "." + sig[:-2] + "AA", "session", now=NOON) is None
    assert auth.read_signed_token(body, "session", now=NOON) is None


def test_token_signed_with_another_secret_is_refused(monkeypatch):
    t = auth.make_signed_token(7, "session", 60, now=NOON)
    monkeypatch.setattr(auth.settings, "secret_key", "a-different-secret")
    assert auth.read_signed_token(t, "session", now=NOON) is None


@pytest.mark.parametrize("junk", ["", ".", "..", "a.b", "a.b.c", "!!.!!", "e30.e30", "e30=.x", None, 5])
def test_garbage_never_crashes(junk):
    assert auth.read_signed_token(junk, "session", now=NOON) is None


# ---- sign-up ----
def new(db, **kw):
    base = dict(email="Jay@Example.com", password="longenough1")
    base.update(kw)
    return accounts.signup(db, **base)


def test_signup_stores_hash_and_lowercase_email(db):
    u = new(db, name=" Jay ", diet="veg", allergens=["Peanut", "tree nut", "peanut"], default_budget=500, city="Pune")
    assert u.email == "jay@example.com" and u.name == "Jay"
    assert u.password_hash != "longenough1" and auth.verify_password("longenough1", u.password_hash)
    assert u.allergens == ["peanut", "tree_nut"] and u.diet == "veg" and u.default_budget == 500


def test_duplicate_email_refused_ignoring_case(db):
    new(db)
    with pytest.raises(RuleError, match="already exists"):
        new(db, email="JAY@example.COM")
    assert len(db.scalars(select(User)).all()) == 1


@pytest.mark.parametrize("email", ["", "no-at-sign", "a@b", "a b@c.com", "@x.com", None, 5, "a@b.c" + "x" * 300])
def test_bad_email_refused(db, email):
    with pytest.raises(RuleError, match="email"):
        new(db, email=email)


@pytest.mark.parametrize("pw", ["", "short", "1234567", "x" * 129, None, 12345678])
def test_bad_password_refused(db, pw):
    with pytest.raises(RuleError, match="password"):
        new(db, password=pw)


@pytest.mark.parametrize("diet", ["", "vegan", "VEG", None, ["veg"]])
def test_bad_diet_refused(db, diet):
    with pytest.raises(RuleError, match="Diet"):
        new(db, diet=diet)


@pytest.mark.parametrize("budget", [0, -5, "500", 2.5, True, 10**9])
def test_bad_budget_refused(db, budget):
    with pytest.raises(RuleError, match="Budget"):
        new(db, default_budget=budget)


@pytest.mark.parametrize("allergens", ["peanut", [5], [""], ["x" * 31], ["a"] * 21, [None]])
def test_bad_allergens_refused(db, allergens):
    with pytest.raises(RuleError, match="llergen"):
        new(db, allergens=allergens)


def test_failed_signup_creates_no_user(db):
    with pytest.raises(RuleError):
        new(db, diet="vegan")
    assert db.scalars(select(User)).all() == []


# ---- login ----
def test_login_ok_and_case_insensitive_email(db):
    u = new(db)
    assert accounts.login(db, "JAY@example.com", "longenough1").id == u.id


def test_wrong_password_and_unknown_email_give_the_same_message(db):
    new(db)
    msgs = set()
    for email, pw in [("jay@example.com", "wrong-password"), ("nobody@example.com", "longenough1"), ("", ""), (None, None)]:
        with pytest.raises(RuleError) as e:
            accounts.login(db, email, pw)
        msgs.add(str(e.value))
    assert msgs == {"Wrong email or password."}


# ---- profile ----
def test_update_only_given_fields(db):
    u = new(db, diet="veg", city="Pune")
    accounts.update_profile(db, u, address="12 MG Road", allergens=["Soy"])
    assert (u.address, u.allergens, u.diet, u.city) == ("12 MG Road", ["soy"], "veg", "Pune")


def test_invalid_update_changes_nothing(db):
    u = new(db, diet="veg", city="Pune")
    with pytest.raises(RuleError):
        accounts.update_profile(db, u, city="Delhi", diet="vegan")  # city is fine, diet is not
    assert (u.city, u.diet) == ("Pune", "veg")


@pytest.mark.parametrize("field", ["email", "password_hash", "id", "is_admin"])
def test_cannot_change_protected_fields(db, field):
    u = new(db)
    with pytest.raises(RuleError, match="cannot be changed"):
        accounts.update_profile(db, u, **{field: "x"})


# ---- eval user ----
def test_eval_user_gets_the_requested_profile_and_a_working_token(db):
    u, token = accounts.create_eval_user(db, "jain", ["Peanut"], "Mumbai", 500)
    assert (u.diet, u.allergens, u.city, u.default_budget) == ("jain", ["peanut"], "Mumbai", 500)
    assert auth.user_for_api_token(db, token).id == u.id


def test_each_eval_call_makes_a_fresh_user(db):
    (a, ta), (b, tb) = [accounts.create_eval_user(db, "veg", [], "Pune", 300) for _ in range(2)]
    assert a.id != b.id and a.email != b.email and ta != tb


def test_eval_user_cannot_log_in_with_a_password(db):
    u, _ = accounts.create_eval_user(db, "veg", [], "Pune", 300)
    with pytest.raises(RuleError):
        accounts.login(db, u.email, "")


def test_eval_user_validates_input(db):
    with pytest.raises(RuleError):
        accounts.create_eval_user(db, "vegan", [], "Pune", 300)
    with pytest.raises(RuleError):
        accounts.create_eval_user(db, "veg", ["x" * 99], "Pune", 300)
    assert db.scalars(select(User)).all() == []
