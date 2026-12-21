"""Create tables and load restaurants and dishes. Safe to run again: only missing rows are added.

Run from the backend folder:  python -m app.seed
"""
import json
from pathlib import Path

from sqlalchemy import select

from app import models
from app.database import Base, SessionLocal, engine

DATA = Path(__file__).resolve().parents[1] / "data"


def load(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def seed() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        have = set(db.scalars(select(models.Restaurant.id)))
        db.add_all(models.Restaurant(**r) for r in load("restaurants.json") if r["id"] not in have)
        db.commit()  # restaurants first: dishes point at them

        have = set(db.scalars(select(models.Dish.id)))
        db.add_all(models.Dish(**d) for d in load("dishes.json") if d["id"] not in have)
        db.commit()


if __name__ == "__main__":
    seed()
    with SessionLocal() as db:
        print("restaurants:", db.query(models.Restaurant).count())
        print("dishes:", db.query(models.Dish).count())
