"""Create only the configured CashWater database, leaving existing databases untouched."""

from pathlib import Path

import environ
import psycopg
from psycopg import sql

env = environ.Env()
environ.Env.read_env(Path(__file__).resolve().parents[1] / ".env", overwrite=False)
database = env.db()
with psycopg.connect(
    host=database["HOST"],
    port=database["PORT"],
    user=database["USER"],
    password=database["PASSWORD"],
    dbname="postgres",
    autocommit=True,
) as connection:
    exists = connection.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s", (database["NAME"],)
    ).fetchone()
    if not exists:
        connection.execute(
            sql.SQL("CREATE DATABASE {} ENCODING 'UTF8'").format(sql.Identifier(database["NAME"]))
        )
print("Configured database exists; no existing data was modified.")
