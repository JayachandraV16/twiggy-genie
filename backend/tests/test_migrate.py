"""app.migrate adds missing columns, never changes anything else, and can run twice."""
import pytest
from sqlalchemy import Column, Integer, String, create_engine, inspect, text

from app import migrate
from app.database import Base


def old_database(tmp_path):
    """A database made before the 25 Dec columns existed."""
    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    Base.metadata.create_all(eng)
    with eng.begin() as conn:  # remove the new columns by rebuilding the two tables the way they used to be
        conn.execute(text("DROP TABLE order_items"))
        conn.execute(text("DROP TABLE orders"))
        conn.execute(text("DROP TABLE confirmations"))
        conn.execute(text("CREATE TABLE confirmations (id VARCHAR(40) PRIMARY KEY, user_id INTEGER, cart_version INTEGER, "
                          "total INTEGER, extra_allergens JSON, max_total INTEGER, created_at DATETIME, expires_at DATETIME, used_at DATETIME)"))
        conn.execute(text("CREATE TABLE orders (id VARCHAR(20) PRIMARY KEY, user_id INTEGER, restaurant_id VARCHAR(10), "
                          "confirmation_id VARCHAR(40), total INTEGER, eta_minutes INTEGER, prep_minutes INTEGER, "
                          "address VARCHAR(300), placed_at DATETIME, cancelled_at DATETIME)"))
        conn.execute(text("INSERT INTO orders (id, user_id, restaurant_id, confirmation_id, total, eta_minutes, prep_minutes, address, placed_at) "
                          "VALUES ('ORD-OLD', 1, 'RA', 'cf_old', 300, 30, 10, 'somewhere', '2026-12-24 10:00:00')"))
    return eng


def test_the_new_columns_are_added_and_old_rows_get_the_defaults(tmp_path):
    eng = old_database(tmp_path)
    assert {t for t, _ in migrate.missing_columns(eng)} == {"orders", "confirmations"}
    ran = migrate.migrate(eng)
    assert any("ALTER TABLE orders ADD COLUMN cutlery" in s for s in ran)
    cols = {c["name"] for c in inspect(eng).get_columns("orders")}
    assert {"subtotal", "tax", "delivery_fee", "platform_fee", "discount", "cutlery", "food_note", "delivery_note", "diet_override"} <= cols
    with eng.connect() as conn:
        row = conn.execute(text("SELECT total, subtotal, tax, cutlery, food_note, diet_override FROM orders WHERE id='ORD-OLD'")).one()
    assert tuple(row) == (300, 0, 0, 1, "", None)  # the old order is untouched and has the defaults


def test_it_is_safe_to_run_twice(tmp_path):
    eng = old_database(tmp_path)
    assert migrate.migrate(eng)
    assert migrate.migrate(eng) == []


def test_an_up_to_date_database_has_nothing_to_do(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    Base.metadata.create_all(eng)
    assert migrate.migrate(eng) == []


def test_a_new_not_null_column_without_a_default_is_refused_not_guessed(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'x.db'}")
    column = Column("needs_value", String(5), nullable=False)
    with pytest.raises(RuntimeError, match="server_default"):
        migrate.add_column_sql(eng, "orders", column)


def test_the_statement_for_a_postgres_boolean_and_text_default():
    from sqlalchemy.dialects import postgresql

    class Eng:
        dialect = postgresql.dialect()

    cols = {c.name: c for c in Base.metadata.tables["orders"].columns}
    assert migrate.add_column_sql(Eng, "orders", cols["cutlery"]) == "ALTER TABLE orders ADD COLUMN cutlery BOOLEAN DEFAULT TRUE NOT NULL"
    assert migrate.add_column_sql(Eng, "orders", cols["food_note"]) == "ALTER TABLE orders ADD COLUMN food_note VARCHAR(200) DEFAULT '' NOT NULL"
    assert migrate.add_column_sql(Eng, "orders", cols["tax"]) == "ALTER TABLE orders ADD COLUMN tax INTEGER DEFAULT 0 NOT NULL"
    assert migrate.add_column_sql(Eng, "orders", cols["diet_override"]) == "ALTER TABLE orders ADD COLUMN diet_override VARCHAR(12)"


def test_the_real_command_works_in_a_fresh_process(tmp_path):
    """`python -m app.migrate` must find the tables by itself. In-process tests had the models imported by other code,
    which hid a bug where the script saw no tables at all (found on Neon, 25 Dec)."""
    import subprocess
    import sys
    from pathlib import Path

    db = tmp_path / "cmd.db"
    eng = create_engine(f"sqlite:///{db}")
    old = old_database(tmp_path)  # builds old.db; copy its schema into cmd.db
    old.dispose()
    import shutil
    shutil.copy(tmp_path / "old.db", db)
    backend = Path(__file__).resolve().parents[1]
    env = {"DATABASE_URL": f"sqlite:///{db}", "PATH": __import__("os").environ["PATH"], "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    done = subprocess.run([sys.executable, "-m", "app.migrate"], cwd=backend, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert "ALTER TABLE orders ADD COLUMN cutlery" in done.stdout
    assert "cutlery" in {c["name"] for c in inspect(eng).get_columns("orders")}
    again = subprocess.run([sys.executable, "-m", "app.migrate"], cwd=backend, env=env, capture_output=True, text=True, timeout=60)
    assert again.stdout.strip() == "nothing to change"
