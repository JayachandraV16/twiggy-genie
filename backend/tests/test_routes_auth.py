from datetime import datetime, timedelta, timezone

import pytest

from app.services import auth

JAY = {"email": "jay@example.com", "password": "longenough1", "diet": "veg", "allergens": ["Peanut"],
       "city": "Pune", "default_budget": 400}


def signup(client, **kw):
    return client.post("/api/auth/signup", json={**JAY, **kw})


# ---- sign-up and cookie ----
def test_signup_sets_a_safe_cookie_and_logs_in(client):
    r = signup(client)
    assert r.status_code == 201 and r.json()["email"] == "jay@example.com"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    me = client.get("/api/me").json()
    assert me["diet"] == "veg" and me["allergens"] == ["peanut"] and me["default_budget"] == 400


def test_cookie_is_secure_behind_https_proxy(client):
    r = client.post("/api/auth/signup", json=JAY, headers={"X-Forwarded-Proto": "https"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_responses_never_contain_hashes_or_tokens(client):
    r = signup(client)
    assert "hash" not in r.text and "password" not in r.text
    assert "hash" not in client.get("/api/me").text


def test_bad_signup_is_400_with_a_helpful_message(client):
    r = signup(client, diet="vegan")
    assert r.status_code == 400 and "Diet must be one of" in r.json()["detail"]
    assert signup(client, password="short").status_code == 400
    assert client.get("/api/me").status_code == 401  # no cookie was set


def test_duplicate_signup_refused(client):
    assert signup(client).status_code == 201
    r = signup(client, email="JAY@example.com")
    assert r.status_code == 400 and "already exists" in r.json()["detail"]


# ---- login and logout ----
def test_login_and_wrong_password(client):
    signup(client)
    client.cookies.clear()
    assert client.get("/api/me").status_code == 401
    bad = client.post("/api/auth/login", json={"email": "jay@example.com", "password": "nope-nope-1"})
    assert bad.status_code == 401 and bad.json()["detail"] == "Wrong email or password."
    ok = client.post("/api/auth/login", json={"email": "JAY@example.com", "password": "longenough1"})
    assert ok.status_code == 200 and client.get("/api/me").status_code == 200


def test_login_with_missing_fields_or_wrong_types_is_an_error_not_a_crash(client):
    assert client.post("/api/auth/login", json={}).status_code == 422
    assert client.post("/api/auth/login", json={"email": 5, "password": None}).status_code == 401
    assert client.post("/api/auth/login", content="not json", headers={"content-type": "application/json"}).status_code == 422


def test_logout_clears_the_cookie(client):
    signup(client)
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/me").status_code == 401


# ---- who is calling ----
def test_no_credentials_is_401(client):
    r = client.get("/api/me")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


def test_forged_or_junk_cookie_is_401(client):
    for junk in ["", "abc", "a.b", "e30.e30"]:
        client.cookies.clear()
        client.cookies.set("twiggy_session", junk)
        assert client.get("/api/me").status_code == 401


def test_expired_cookie_is_401(client, db):
    from app.models import User
    signup(client)
    uid = db.query(User).one().id
    old = datetime.now(timezone.utc) - timedelta(days=8)
    client.cookies.clear()  # send ONLY the forged cookie, not the real one from sign-up
    client.cookies.set("twiggy_session", auth.make_signed_token(uid, "session", 7 * 24 * 3600, now=old))
    assert client.get("/api/me").status_code == 401


def test_a_genie_token_is_not_a_session_cookie(client, db):
    from app.models import User
    signup(client)
    uid = db.query(User).one().id
    client.cookies.clear()  # send ONLY the genie token as the cookie
    client.cookies.set("twiggy_session", auth.make_signed_token(uid, "genie", 900))
    assert client.get("/api/me").status_code == 401


def test_bearer_api_token_works(client, db, make_user):
    u = make_user(diet="jain")
    token = auth.create_api_token(db, u)
    r = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["diet"] == "jain"


def test_bearer_genie_token_works_and_session_token_does_not(client, db, make_user):
    u = make_user()
    ok = client.get("/api/me", headers={"Authorization": "Bearer " + auth.make_signed_token(u.id, "genie", 900)})
    no = client.get("/api/me", headers={"Authorization": "Bearer " + auth.make_signed_token(u.id, "session", 900)})
    assert ok.status_code == 200 and no.status_code == 401


@pytest.mark.parametrize("header", ["Bearer", "Bearer ", "Basic abc", "tw_abc", "Bearer tw_wrong", "bearer"])
def test_bad_bearer_header_is_401(client, header):
    assert client.get("/api/me", headers={"Authorization": header}).status_code == 401


def test_a_bad_bearer_is_not_rescued_by_a_good_cookie(client):
    signup(client)  # valid cookie now
    assert client.get("/api/me", headers={"Authorization": "Bearer tw_wrong"}).status_code == 401


def test_bearer_scheme_is_case_insensitive(client, db, make_user):
    token = auth.create_api_token(db, make_user())
    assert client.get("/api/me", headers={"Authorization": f"bearer {token}"}).status_code == 200


# ---- profile ----
def test_patch_profile(client):
    signup(client)
    r = client.patch("/api/me", json={"address": "12 MG Road", "diet": "jain", "allergens": ["Soy"]})
    assert r.status_code == 200 and r.json()["address"] == "12 MG Road" and r.json()["allergens"] == ["soy"]
    assert client.get("/api/me").json()["diet"] == "jain"


def test_patch_cannot_change_email_password_or_id(client):
    signup(client)
    for field in ["email", "password_hash", "id"]:
        r = client.patch("/api/me", json={field: "x"})
        assert r.status_code == 400 and "cannot be changed" in r.json()["detail"]
    assert client.get("/api/me").json()["email"] == "jay@example.com"


def test_invalid_patch_changes_nothing(client):
    signup(client)
    assert client.patch("/api/me", json={"city": "Delhi", "default_budget": -5}).status_code == 400
    me = client.get("/api/me").json()
    assert me["city"] == "Pune" and me["default_budget"] == 400


def test_patch_needs_login(client):
    assert client.patch("/api/me", json={"city": "Delhi"}).status_code == 401


# ---- the organisers' token endpoint ----
def test_eval_token_exact_contract(client):
    r = client.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    assert r.status_code == 200
    body = r.json()
    assert list(body) == ["token"] and body["token"].startswith("tw_")
    me = client.get("/api/me", headers={"Authorization": "Bearer " + body["token"]}).json()
    assert (me["diet"], me["allergens"], me["city"], me["default_budget"]) == ("veg", ["peanut"], "Bengaluru", 500)


def test_eval_token_needs_no_login_and_each_call_is_a_new_user(client):
    t1 = client.post("/api/eval/token", json={"diet": "veg"}).json()["token"]
    t2 = client.post("/api/eval/token", json={"diet": "veg"}).json()["token"]
    h = lambda t: {"Authorization": "Bearer " + t}
    assert t1 != t2 and client.get("/api/me", headers=h(t1)).json()["id"] != client.get("/api/me", headers=h(t2)).json()["id"]


@pytest.mark.parametrize("body", [
    {"diet": "vegan"}, {"diet": "veg", "budget": -1}, {"diet": "veg", "budget": "500"},
    {"diet": "veg", "allergens": "peanut"}, {"diet": "veg", "budget": True},
])
def test_eval_token_bad_input_is_400(client, body):
    assert client.post("/api/eval/token", json=body).status_code == 400


def test_eval_token_is_rate_limited_per_client(client):
    codes = [client.post("/api/eval/token", json={"diet": "veg"}).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]
    r = client.post("/api/eval/token", json={"diet": "veg"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    other = client.post("/api/eval/token", json={"diet": "veg"}, headers={"X-Forwarded-For": "1.2.3.4"})
    assert other.status_code == 200  # a different client is not blocked


def test_a_forged_first_forwarded_entry_does_not_dodge_the_limit(client):
    h = lambda i: {"X-Forwarded-For": f"10.0.0.{i}, 5.5.5.5"}  # the proxy-added entry stays 5.5.5.5
    codes = [client.post("/api/eval/token", json={"diet": "veg"}, headers=h(i)).status_code for i in range(11)]
    assert codes[-1] == 429


def test_login_is_rate_limited_too(client):
    codes = [client.post("/api/auth/login", json={"email": "a@b.co", "password": "x"}).status_code for _ in range(21)]
    assert codes[:20] == [401] * 20 and codes[20] == 429
