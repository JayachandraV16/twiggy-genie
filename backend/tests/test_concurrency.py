"""Many requests use one confirmation at the same time. Real threads, a SQLite FILE, one connection per thread.

What this proves: the `used_at` check and the unique `orders.confirmation_id` let only one order through,
even when the threads really overlap.

What this does NOT prove: the PostgreSQL row lock (`with_for_update` in `place_order`). SQLite ignores that
clause. The row lock has never run in a real race, so it stays an open item in PROGRESS.md.

Why not the shared in-memory database of `conftest.py`? It uses ONE connection for all threads (StaticPool). Two
threads on one connection can mix up their statements, so a test that races on it can fail for a reason that has
nothing to do with the code (for example a spurious 401). Here every thread has its own connection.
"""
import threading

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.database import Base
from app.services import cart as c
from app.services import orders as o
from app.services.errors import RuleError
from tests.conftest import NOON, _d, _r

THREADS = 8
ROUNDS = 15  # a new cart, a new preview and a new race each round


@pytest.fixture()
def factory(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 30})
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine, expire_on_commit=False)
    with make() as s:
        s.add(_r("RA", "Bengaluru", "South Indian", 4.5, 12.00, 77.00))
        s.flush()
        s.add(_d("D1", "RA", "Masala Dosa", 150, spice=3, allergens=["gluten"], prep=10))
        s.add(models.User(email="racer@test.com", password_hash="x", diet="nonveg", allergens=[],
                          default_budget=None, city="Bengaluru"))
        s.commit()
    yield make
    engine.dispose()


def race(factory, user_id, confirmation_id):
    """Start THREADS threads together. Each has its own session. Returns what each one got."""
    barrier = threading.Barrier(THREADS)
    outcomes = []

    def worker():
        with factory() as db:  # its own session, so its own connection
            user = db.get(models.User, user_id)
            barrier.wait(10)  # all threads call place_order at the same moment
            try:
                outcomes.append(("placed", o.place_order(db, user, confirmation_id, now=NOON)["order_id"]))
            except RuleError as error:
                outcomes.append(("refused", str(error)))
            except OperationalError as error:  # SQLite: "database is locked". The order was not made.
                outcomes.append(("locked", str(error.orig)))
            except Exception as error:  # anything else is a real problem, and the test must show it
                outcomes.append(("unexpected", repr(error)))

    threads = [threading.Thread(target=worker) for _ in range(THREADS)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert not any(t.is_alive() for t in threads), "a thread did not finish"
    return outcomes


def test_the_test_really_uses_separate_connections(factory):
    assert not isinstance(factory.kw["bind"].pool, StaticPool)  # a shared connection would make this test meaningless


def test_one_confirmation_used_by_many_threads_makes_exactly_one_order(factory):
    with factory() as setup:
        user = setup.scalar(select(models.User))
        user_id = user.id
    for round_number in range(1, ROUNDS + 1):
        with factory() as db:
            user = db.get(models.User, user_id)
            c.add_to_cart(db, user, "D1", 2, now=NOON)
            confirmation_id = o.preview_order(db, user, now=NOON)["confirmation_id"]

        outcomes = race(factory, user_id, confirmation_id)
        kinds = [kind for kind, _ in outcomes]

        assert len(outcomes) == THREADS
        assert "unexpected" not in kinds, outcomes
        assert kinds.count("placed") == 1, f"round {round_number}: {outcomes}"  # exactly one winner

        with factory() as db:
            assert db.scalar(select(func.count()).select_from(models.Order)) == round_number  # one new order a round
            order = db.scalar(select(models.Order).where(models.Order.confirmation_id == confirmation_id))
            assert order is not None and order.total == 300 and len(order.items) == 1
            assert db.get(models.Confirmation, confirmation_id).used_at is not None
            assert not c.get_cart(db, db.get(models.User, user_id)).items  # the cart was emptied once, not twice
