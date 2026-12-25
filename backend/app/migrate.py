"""Add columns that the models have and the database does not. Safe to run any number of times.

    python -m app.migrate            (uses DATABASE_URL from .env, so it works on Neon)

`create_all` makes missing TABLES but never changes an existing one. This adds missing COLUMNS only. It never
drops or changes anything. A new column must be nullable or have a server_default, or the old rows could not fill it.
"""
from sqlalchemy import Boolean, inspect, text
from sqlalchemy.engine import Engine

from app import models  # noqa: F401  (importing the models fills Base.metadata. Without it the script sees no tables.)
from app.database import Base, engine


def missing_columns(eng: Engine) -> list[tuple[str, object]]:
    insp = inspect(eng)
    found = []
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue  # a missing table is made by create_all
        have = {c["name"] for c in insp.get_columns(table.name)}
        found += [(table.name, col) for col in table.columns if col.name not in have]
    return found


def add_column_sql(eng: Engine, table: str, col) -> str:
    if col.server_default is None and not col.nullable:
        raise RuntimeError(f"{table}.{col.name} is NOT NULL with no server_default: old rows could not fill it.")
    sql = f'ALTER TABLE {table} ADD COLUMN {col.name} {col.type.compile(eng.dialect)}'
    if col.server_default is not None:
        default = str(col.server_default.arg)
        if isinstance(col.type, Boolean):
            default = "TRUE" if default in ("1", "true", "TRUE") else "FALSE"
        elif not default.lstrip("-").isdigit():
            default = "'" + default.replace("'", "''") + "'"
        sql += f" DEFAULT {default}"
    if not col.nullable:
        sql += " NOT NULL"
    return sql


def migrate(eng: Engine = engine) -> list[str]:
    """Create missing tables, then add missing columns. Returns the statements that ran."""
    Base.metadata.create_all(eng)
    ran = []
    with eng.begin() as conn:
        for table, col in missing_columns(eng):
            statement = add_column_sql(eng, table, col)
            conn.execute(text(statement))
            ran.append(statement)
    return ran


if __name__ == "__main__":
    done = migrate()
    print("\n".join(done) if done else "nothing to change")
