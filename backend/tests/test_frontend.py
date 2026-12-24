import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def web(db, tmp_path):
    from contextlib import nullcontext

    from app.database import get_db
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>THE APP</html>")
    (dist / "assets" / "app-abc123.js").write_text("console.log('js')")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("TOP SECRET")  # next to dist, must never be served
    app = create_app(lambda: nullcontext(db), frontend_dist=dist)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c


def test_the_home_page_and_any_app_page_return_the_app(web):
    for path in ("/", "/chat", "/orders/ORD-1", "/anything/deep/here"):
        r = web.get(path)
        assert r.status_code == 200 and "THE APP" in r.text, path
        assert r.headers["cache-control"] == "no-cache"


def test_real_files_are_served_and_built_assets_are_cached_for_long(web):
    js = web.get("/assets/app-abc123.js")
    assert js.status_code == 200 and "console.log" in js.text and "immutable" in js.headers["cache-control"]
    assert web.get("/favicon.svg").text == "<svg/>"


@pytest.mark.parametrize("path", ["/../secret.txt", "/..%2fsecret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt",
                                  "/..\\secret.txt", "/%2e%2e%2fsecret.txt"])
def test_nothing_outside_the_build_folder_is_ever_served(web, path):
    r = web.get(path)
    assert "TOP SECRET" not in r.text


def test_the_api_the_mcp_endpoint_and_health_are_not_shadowed(web):
    assert web.get("/health").json() == {"status": "ok"}
    assert web.get("/api/cart").status_code == 401  # the real route, not the page
    unknown = web.get("/api/does-not-exist")
    assert unknown.status_code == 404 and unknown.json() == {"detail": "Not found"}
    assert "THE APP" not in web.get("/mcp").text
    assert web.post("/mcp").status_code == 401  # the gate, as before
    assert "THE APP" not in web.get("/health/extra").text


def test_without_a_build_the_app_still_starts_and_has_no_pages(db, tmp_path):
    from contextlib import nullcontext
    app = create_app(lambda: nullcontext(db), frontend_dist=tmp_path / "missing")
    with TestClient(app) as c:
        assert c.get("/").status_code == 404 and c.get("/health").status_code == 200
