"""Checks that only a real PostgreSQL can give: constraints, foreign keys, migration, and the row lock in place_order.

These tests are OFF by default (they are skipped). To run them, start a throwaway local PostgreSQL, make an empty database
whose name contains "test", and set the variable to its URL:

    set TWIGGY_TEST_PG_URL=postgresql+psycopg://twiggy_test@127.0.0.1:54329/twiggy_pytest
    python -m pytest tests/test_postgres.py -q

Safety: the URL must point to this computer (127.0.0.1 or localhost) and the database name must contain "test".
Anything else fails at once, so these tests can never touch Neon. The tests DELETE ALL ROWS of that database, and
`test_upgrade...` drops and rebuilds two schema objects in it. Use a database that you do not need.

What SQLite cannot show, and what is checked here:
- foreign keys are enforced (SQLite ignores them by default),
- the unique and primary-key rules give the exact PostgreSQL error codes (23505 unique, 23503 foreign key),
- `with_for_update` in `place_order` really makes a second request wait for the first one.
"""
import os
import threading
import time
from datetime import timedelta
from urllib.parse import urlparse

import pytest
from sqlalchemy import create_engine, event, func, inspect, select, text, UniqueConstraint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app import models
from app.database import Base
from app.migrate import migrate
from app.services import cart as c
from app.services import group
from app.services import orders as o
from app.services.errors import RuleError
from tests.conftest import NOON, _d, _r

PG_URL = os.environ.get("TWIGGY_TEST_PG_URL", "")
pytestmark = pytest.mark.skipif(not PG_URL, reason="set TWIGGY_TEST_PG_URL to a LOCAL throwaway PostgreSQL to run these")

UNIQUE, FOREIGN_KEY = "23505", "23503"  # PostgreSQL error codes
THREADS, ROUNDS = 8, 10
ALREADY_USED = "This confirmation was already used"


def _check_url(url: str) -> None:
    parsed = urlparse(url.replace("postgresql+psycopg", "postgresql"))
    if parsed.hostname not in ("127.0.0.1", "localhost") or "test" not in (parsed.path or "").lower():
        pytest.fail("TWIGGY_TEST_PG_URL must point to a LOCAL database whose name contains 'test'. Refusing to run.", pytrace=False)


@pytest.fixture(scope="module")
def engine():
    _check_url(PG_URL)
    eng = create_engine(PG_URL, pool_size=20)
    Base.metadata.create_all(eng)
    migrate(eng)  # a database left half-upgraded by an earlier failed run is repaired first
    yield eng
    eng.dispose()


@pytest.fixture()
def factory(engine):
    """An empty database with four restaurants and six dishes, the same rows as the SQLite tests use."""
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    make = sessionmaker(bind=engine, expire_on_commit=False)
    with make() as s:
        s.add_all([_r("RA", "Bengaluru", "South Indian", 4.5, 12.00, 77.00), _r("RB", "Bengaluru", "North Indian", 3.5, 12.00, 77.10),
                   _r("RD", "Mumbai", "South Indian", 4.0, 19.00, 72.80)])
        s.flush()
        s.add_all([_d("D1", "RA", "Masala Dosa", 150, spice=3, allergens=["gluten"]),
                   _d("D2", "RA", "Peanut Chutney Plate", 100, allergens=["peanut"]),
                   _d("D3", "RA", "Chicken Curry", 300, veg="nonveg", spice=4),
                   _d("D5", "RA", "Idli", 60), _d("D4", "RB", "Paneer Tikka", 250), _d("D6", "RD", "Vada", 80)])
        s.commit()
    return make


def new_user(db, n=1, **kw):
    u = models.User(email=f"u{n}@test.com", password_hash="x", diet=kw.get("diet", "nonveg"), allergens=kw.get("allergens", []),
                    default_budget=None, city="Bengaluru", name=f"User {n}")
    db.add(u)
    db.commit()
    return u


def code(exc_info) -> str:
    return exc_info.value.orig.sqlstate


# ------------------------------------------------------------------ schema and migration
def test_every_table_foreign_key_unique_rule_and_index_of_the_models_exists(engine):
    insp = inspect(engine)
    for t in Base.metadata.sorted_tables:
        assert insp.has_table(t.name), f"missing table {t.name}"
        have_cols = {col["name"] for col in insp.get_columns(t.name)}
        assert {col.name for col in t.columns} == have_cols, t.name
        fks = {(tuple(f["constrained_columns"]), f["referred_table"], tuple(f["referred_columns"])) for f in insp.get_foreign_keys(t.name)}
        for fk in t.foreign_key_constraints:
            assert (tuple(fk.column_keys), fk.referred_table.name, tuple(e.column.name for e in fk.elements)) in fks, (t.name, fk)
        unique = {tuple(u["column_names"]) for u in insp.get_unique_constraints(t.name)} | {tuple(i["column_names"]) for i in insp.get_indexes(t.name) if i["unique"]}
        for u in (k for k in t.constraints if isinstance(k, UniqueConstraint)):
            assert tuple(col.name for col in u.columns) in unique, (t.name, u)
        for col in t.columns:
            if col.unique:
                assert (col.name,) in unique, (t.name, col.name)
        have_idx = {(tuple(i["column_names"]), i["unique"]) for i in insp.get_indexes(t.name)}
        for i in t.indexes:
            assert (tuple(col.name for col in i.columns), bool(i.unique)) in have_idx, (t.name, i.name)


def test_the_new_tables_and_columns_are_what_the_release_needs(engine):
    insp = inspect(engine)
    added_by = next(col for col in insp.get_columns("cart_items") if col["name"] == "added_by")
    assert added_by["nullable"] and added_by["type"].length == 200
    assert {col["name"] for col in insp.get_columns("group_links")} == {"id", "user_id", "token_hash", "restaurant_id", "adds", "created_at", "expires_at", "revoked_at"}
    assert any(i["unique"] and i["column_names"] == ["token_hash"] for i in insp.get_indexes("group_links"))
    assert [u["column_names"] for u in insp.get_unique_constraints("orders")] == [["confirmation_id"]]


def test_migrate_on_an_up_to_date_database_changes_nothing(engine):
    assert migrate(engine) == []


def _snapshot(engine):
    """Every row of every table as text, read with plain SQL (not through the models)."""
    out = {}
    with engine.connect() as conn:
        for t in Base.metadata.sorted_tables:
            cols = [r[0] for r in conn.execute(text("select column_name from information_schema.columns where table_schema='public' and table_name=:t order by ordinal_position"), {"t": t.name})]
            if not cols:
                continue  # the table does not exist (the test dropped it to look like the old release)
            sel = ", ".join(f'"{x}"::text' for x in cols)
            out[t.name] = (cols, conn.execute(text(f'select {sel} from "{t.name}" order by {sel}')).all())
    return out


def test_upgrade_from_the_previous_schema_keeps_every_existing_row(engine, factory):
    """Go back to the schema of the last release (no group_links, no cart_items.added_by), then run the migration."""
    with factory() as db:
        a, b = new_user(db, 1), new_user(db, 2)
        c.add_to_cart(db, a, "D1", 2, now=NOON)
        o.place_order(db, a, o.preview_order(db, a, now=NOON)["confirmation_id"], now=NOON)
        c.add_to_cart(db, b, "D1", 1, now=NOON)
        c.add_to_cart(db, b, "D5", 3, now=NOON)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE group_links"))
        conn.execute(text("ALTER TABLE cart_items DROP COLUMN added_by"))
    try:  # starts right after the DROP, so that the repair in `finally` runs even if something below fails
        before = _snapshot_old(engine)
        ran = migrate(engine)
        assert ran == ["ALTER TABLE cart_items ADD COLUMN added_by VARCHAR(200)"]  # the table itself is made by create_all
        assert inspect(engine).has_table("group_links")
        after = _snapshot_old(engine)
        assert after == before, "an existing row changed during the upgrade"
        with engine.connect() as conn:
            assert conn.execute(text("select count(*) from cart_items where added_by is not null")).scalar() == 0  # old rows get NULL
            assert conn.execute(text("select count(*) from cart_items")).scalar() == 2
            assert conn.execute(text("select count(*) from orders")).scalar() == 1
        assert migrate(engine) == []  # a second run does nothing
    finally:
        migrate(engine)  # never leave the shared test database half-upgraded


def _snapshot_old(engine):
    """Like _snapshot, but only the tables and columns that the previous release had."""
    snap = _snapshot(engine)
    snap.pop("group_links", None)
    cols, rows = snap["cart_items"]
    if "added_by" in cols:
        i = cols.index("added_by")
        snap["cart_items"] = (cols[:i] + cols[i + 1:], [r[:i] + r[i + 1:] for r in rows])
    return snap


# ------------------------------------------------------------------ constraints
def _confirmation(db, user, cid="cf_one"):
    conf = models.Confirmation(id=cid, user_id=user.id, cart_version=0, total=100, expires_at=NOON + timedelta(minutes=10))
    db.add(conf)
    db.flush()
    return conf


def _order(oid, user, cid, **kw):
    return models.Order(id=oid, user_id=user.id, restaurant_id=kw.get("restaurant_id", "RA"), confirmation_id=cid, total=100,
                        eta_minutes=30, prep_minutes=10, placed_at=NOON)


def test_two_orders_cannot_share_one_confirmation(factory):
    with factory() as db:
        u = new_user(db)
        conf = _confirmation(db, u)
        db.add(_order("ORD-1", u, conf.id))
        db.commit()
        db.add(_order("ORD-2", u, conf.id))
        with pytest.raises(IntegrityError) as e:
            db.commit()
        assert code(e) == UNIQUE
        db.rollback()
        assert db.scalar(select(func.count()).select_from(models.Order)) == 1


def test_a_confirmation_id_cannot_be_used_twice(factory):
    with factory() as db:
        u = new_user(db)
        _confirmation(db, u, "cf_same")
        db.commit()
        db.add(models.Confirmation(id="cf_same", user_id=u.id, cart_version=0, total=1, expires_at=NOON))
        with pytest.raises(IntegrityError) as e:
            db.commit()
        assert code(e) == UNIQUE


@pytest.mark.parametrize("what", ["cart item with unknown dish", "cart for unknown user", "order for unknown user", "order for unknown restaurant",
                                  "order for unknown confirmation", "confirmation for unknown user", "group link for unknown user",
                                  "group link for unknown restaurant", "order item for unknown order", "api token for unknown user"])
def test_a_row_that_points_to_nothing_is_refused(factory, what):
    with factory() as db:
        u = new_user(db)
        cart = c.get_cart(db, u)
        conf = _confirmation(db, u)
        db.commit()
        bad = {
            "cart item with unknown dish": lambda: models.CartItem(cart_id=cart.id, dish_id="NOPE", quantity=1),
            "cart for unknown user": lambda: models.Cart(user_id=99999),
            "order for unknown user": lambda: models.Order(id="ORD-X", user_id=99999, restaurant_id="RA", confirmation_id=conf.id, total=1, eta_minutes=1, prep_minutes=1, placed_at=NOON),
            "order for unknown restaurant": lambda: _order("ORD-X", u, conf.id, restaurant_id="NOPE"),
            "order for unknown confirmation": lambda: _order("ORD-X", u, "cf_nope"),
            "confirmation for unknown user": lambda: models.Confirmation(id="cf_x", user_id=99999, cart_version=0, total=1, expires_at=NOON),
            "group link for unknown user": lambda: models.GroupLink(user_id=99999, token_hash="a" * 64, restaurant_id="RA", expires_at=NOON),
            "group link for unknown restaurant": lambda: models.GroupLink(user_id=u.id, token_hash="b" * 64, restaurant_id="NOPE", expires_at=NOON),
            "order item for unknown order": lambda: models.OrderItem(order_id="ORD-NOPE", dish_id="D1", name="x", price=1, quantity=1),
            "api token for unknown user": lambda: models.ApiToken(user_id=99999, token_hash="c" * 64),
        }[what]()
        db.add(bad)
        with pytest.raises(IntegrityError) as e:
            db.commit()
        assert code(e) == FOREIGN_KEY, what


def test_one_cart_per_user_one_line_per_dish_and_a_unique_link_hash(factory):
    with factory() as db:
        u = new_user(db)
        cart = c.get_cart(db, u)
        db.add(models.CartItem(cart_id=cart.id, dish_id="D1", quantity=1))
        db.commit()
        db.add(models.CartItem(cart_id=cart.id, dish_id="D1", quantity=2))  # the same dish twice in one cart
        with pytest.raises(IntegrityError) as e:
            db.commit()
        assert code(e) == UNIQUE
        db.rollback()
        db.add(models.Cart(user_id=u.id))  # a second cart for the same user
        with pytest.raises(IntegrityError) as e:
            db.commit()
        assert code(e) == UNIQUE
        db.rollback()
        db.add(models.GroupLink(user_id=u.id, token_hash="d" * 64, restaurant_id="RA", expires_at=NOON))
        db.commit()
        db.add(models.GroupLink(user_id=u.id, token_hash="d" * 64, restaurant_id="RA", expires_at=NOON))
        with pytest.raises(IntegrityError) as e:
            db.commit()
        assert code(e) == UNIQUE


# ------------------------------------------------------------------ group links on PostgreSQL
def _owner_with_cart(db):
    owner = new_user(db, 1)
    c.add_to_cart(db, owner, "D1", 1, now=NOON)
    return owner


def test_a_link_works_until_it_expires_and_then_gives_the_one_error_text(factory):
    with factory() as db:
        owner = _owner_with_cart(db)
        link = group.create_link(db, owner, now=NOON)
        assert group.friend_view(db, link["token"], now=NOON + timedelta(hours=1, minutes=59))["restaurant_id"] == "RA"
        for later in (NOON + timedelta(hours=group.LINK_HOURS), NOON + timedelta(hours=5)):
            with pytest.raises(RuleError) as e:
                group.friend_view(db, link["token"], now=later)
            assert str(e.value) == group.BAD_LINK
        with pytest.raises(RuleError) as unknown:
            group.friend_view(db, "gl_not_a_real_token", now=NOON)
        assert str(unknown.value) == group.BAD_LINK  # unknown, expired and revoked look the same
        assert db.execute(text("select expires_at from group_links")).scalar() == NOON + timedelta(hours=group.LINK_HOURS)  # timezone kept


def test_a_revoked_link_and_a_replaced_link_stop_working(factory):
    with factory() as db:
        owner = _owner_with_cart(db)
        first = group.create_link(db, owner, now=NOON)
        second = group.create_link(db, owner, now=NOON + timedelta(minutes=1))  # a new link switches the old one off
        with pytest.raises(RuleError):
            group.friend_view(db, first["token"], now=NOON + timedelta(minutes=2))
        assert group.friend_view(db, second["token"], now=NOON + timedelta(minutes=2))["restaurant_id"] == "RA"
        group.revoke(db, owner, now=NOON + timedelta(minutes=3))
        with pytest.raises(RuleError):
            group.friend_view(db, second["token"], now=NOON + timedelta(minutes=4))
        stored = db.execute(text("select token_hash, revoked_at is not null from group_links order by id")).all()
        assert [r[1] for r in stored] == [True, True] and all(len(r[0]) == 64 and not r[0].startswith("gl_") for r in stored)  # hashes only


def test_the_add_limit_and_the_restaurant_rule_hold(factory):
    with factory() as db:
        owner = _owner_with_cart(db)
        link = group.create_link(db, owner, now=NOON)
        with pytest.raises(RuleError, match="not on this group order"):
            group.friend_add(db, link["token"], "D4", 1, "Asha", now=NOON)  # a dish of another restaurant
        db.execute(text("update group_links set adds = :n"), {"n": group.MAX_ADDS_PER_LINK})
        db.commit()
        with pytest.raises(RuleError, match="limit"):
            group.friend_add(db, link["token"], "D5", 1, "Asha", now=NOON)


def test_a_friend_adds_to_the_owners_cart_only(factory):
    with factory() as db:
        owner, other = _owner_with_cart(db), new_user(db, 2)
        other_cart_before = c.view_cart(db, other)
        link = group.create_link(db, owner, now=NOON)
        group.friend_add(db, link["token"], "D5", 2, "Asha", now=NOON)
        assert sorted((i["dish_id"], i["quantity"]) for i in c.view_cart(db, owner)["items"]) == [("D1", 1), ("D5", 2)]
        assert c.view_cart(db, other) == other_cart_before  # another user's cart did not change
        rows = db.execute(text("select carts.user_id, cart_items.dish_id from cart_items join carts on carts.id = cart_items.cart_id order by 2")).all()
        assert rows == [(owner.id, "D1"), (owner.id, "D5")]


def test_added_by_is_stored_joined_cleaned_and_capped(factory):
    with factory() as db:
        owner = _owner_with_cart(db)
        link = group.create_link(db, owner, now=NOON)
        stored = lambda dish: db.execute(text("select added_by from cart_items where dish_id = :d"), {"d": dish}).scalar()  # noqa: E731
        assert stored("D1") is None  # the owner's own line has no name
        group.friend_add(db, link["token"], "D5", 1, "Asha", now=NOON)
        group.friend_add(db, link["token"], "D5", 1, "Ravi", now=NOON)
        group.friend_add(db, link["token"], "D5", 1, "Asha", now=NOON)  # the same name twice is kept once
        assert stored("D5") == "Asha, Ravi"
        group.friend_add(db, link["token"], "D1", 1, "आशा", now=NOON)  # Devanagari survives the round trip
        assert stored("D1") == "आशा"
        group.friend_add(db, link["token"], "D3", 1, "<b>Evil</b>\x07", now=NOON)
        assert "<" not in stored("D3") and ">" not in stored("D3") and "\x07" not in stored("D3")


def test_a_friends_add_makes_an_older_preview_invalid(factory):
    with factory() as db:
        owner = _owner_with_cart(db)
        confirmation = o.preview_order(db, owner, now=NOON)["confirmation_id"]
        link = group.create_link(db, owner, now=NOON)
        group.friend_add(db, link["token"], "D5", 1, "Asha", now=NOON)
        with pytest.raises(RuleError, match="cart changed"):
            o.place_order(db, owner, confirmation, now=NOON)
        assert db.scalar(select(func.count()).select_from(models.Order)) == 0


# ------------------------------------------------------------------ concurrency: the row lock in place_order
def _preview(factory, user_id):
    with factory() as db:
        user = db.get(models.User, user_id)
        c.add_to_cart(db, user, "D1", 2, now=NOON)
        return o.preview_order(db, user, now=NOON)["confirmation_id"]


def _race(factory, user_id, confirmation_id):
    """THREADS threads call place_order together, each with its own session and connection."""
    barrier = threading.Barrier(THREADS)
    out = []

    def worker():
        with factory() as db:
            user = db.get(models.User, user_id)
            barrier.wait(10)
            try:
                out.append(("placed", o.place_order(db, user, confirmation_id, now=NOON)["order_id"]))
            except RuleError as error:
                out.append(("refused", str(error)))
            except Exception as error:  # noqa: BLE001  anything else is a real problem and must show in the result
                out.append(("unexpected", repr(error)))

    threads = [threading.Thread(target=worker) for _ in range(THREADS)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert not any(t.is_alive() for t in threads), "a thread did not finish"
    return out


def test_two_requests_for_one_confirmation_at_the_same_time_make_exactly_one_order(engine, factory):
    """The losers must be stopped by the row lock (they wait, then see `used_at`), not by the unique column."""
    violations = []

    def on_error(ctx):
        if getattr(getattr(ctx.original_exception, "sqlstate", None), "__str__", None) and ctx.original_exception.sqlstate == UNIQUE:
            violations.append(str(ctx.original_exception)[:80])

    event.listen(engine, "handle_error", on_error)
    try:
        with factory() as db:
            user_id = new_user(db).id
        for n in range(1, ROUNDS + 1):
            outcomes = _race(factory, user_id, _preview(factory, user_id))
            kinds = [k for k, _ in outcomes]
            assert "unexpected" not in kinds, outcomes
            assert kinds.count("placed") == 1 and kinds.count("refused") == THREADS - 1, f"round {n}: {outcomes}"
            assert all(text_.startswith(ALREADY_USED) for k, text_ in outcomes if k == "refused"), outcomes  # the expected answer
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(models.Order)) == n
        assert violations == [], "the unique column had to catch a second insert: the row lock did not serialize the requests"
    finally:
        event.remove(engine, "handle_error", on_error)


def test_the_row_lock_makes_a_second_request_wait_until_the_first_finishes(engine, factory):
    with factory() as db:
        user_id = new_user(db).id
    confirmation_id = _preview(factory, user_id)
    holder = factory()
    holder_pid = holder.execute(text("select pg_backend_pid()")).scalar()
    conf = holder.scalar(select(models.Confirmation).where(models.Confirmation.id == confirmation_id).with_for_update())  # first request holds the row
    result = []

    def second_request():
        with factory() as db:
            try:
                result.append(("placed", o.place_order(db, db.get(models.User, user_id), confirmation_id, now=NOON)))
            except RuleError as error:
                result.append(("refused", str(error)))

    t = threading.Thread(target=second_request)
    t.start()
    try:
        waiting = False
        for _ in range(100):  # up to 10 seconds
            with engine.connect() as conn:
                waiting = conn.execute(text("select count(*) from pg_stat_activity where datname = current_database() and pid <> :me and wait_event_type = 'Lock'"),
                                       {"me": holder_pid}).scalar() > 0
            if waiting:
                break
            time.sleep(0.1)
        assert waiting, "the second request never waited for the lock: place_order does not lock the confirmation row"
        assert t.is_alive() and result == []  # it is stuck, not finished
        conf.used_at = NOON  # the first request finishes: the confirmation is used
        holder.commit()
    finally:
        holder.rollback()
        holder.close()
        t.join(30)
    assert not t.is_alive()
    assert result and result[0][0] == "refused" and result[0][1].startswith(ALREADY_USED)  # it saw the committed row after the wait
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(models.Order)) == 0
