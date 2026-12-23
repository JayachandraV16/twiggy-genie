import pytest

from app.config import DEV_SECRET, Settings, check_production

GOOD = "x" * 40


def make(**kw):
    base = dict(secret_key=GOOD, database_url="postgresql+psycopg://u:p@h/d")
    base.update(kw)
    return Settings(**base)


def test_dev_secret_matches_default():
    assert Settings.model_fields["secret_key"].default == DEV_SECRET


def test_not_on_render_anything_goes():
    check_production(Settings(secret_key=DEV_SECRET), {})


def test_render_with_good_settings_starts():
    check_production(make(), {"RENDER": "true"})


@pytest.mark.parametrize("key", [DEV_SECRET, "short", ""])
def test_render_refuses_weak_secret(key):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        check_production(make(secret_key=key), {"RENDER": "true"})


def test_render_refuses_sqlite():
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        check_production(make(database_url="sqlite+pysqlite:///./dev.db"), {"RENDER": "true"})
