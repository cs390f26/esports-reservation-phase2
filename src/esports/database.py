"""Create, seed, and clear the PostgreSQL database.

The server and the scripts in scripts/ use the same connection settings, read
in this order:

1. ESPORTS_DB_SECRET_ARN set (production on EC2): host, port, username,
   password, and dbname come from that Secrets Manager secret. The CloudFormation
   stack creates the secret and attaches it to the RDS instance.
2. Otherwise (laptop, CI): ESPORTS_DB_HOST, ESPORTS_DB_PORT, ESPORTS_DB_USER,
   ESPORTS_DB_PASSWORD, ESPORTS_DB_NAME. Defaults match the local Postgres
   started with `docker compose up -d`.

ESPORTS_DB_NAME, when set, always picks the database name (tests use it to get a
fresh database per test).
"""

import json
import os
import re
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Optional

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.types.string import TextLoader

SQL_DIR = Path(__file__).resolve().parent / "sql"
SCHEMA = SQL_DIR / "schema.sql"
SAMPLE_DATA = SQL_DIR / "sampledata.sql"
# Extra scenarios loaded on top of SAMPLE_DATA.
DATASETS = {"overwatch": SQL_DIR / "overwatch.sql"}
# Children first, so foreign keys never point at a deleted row.
TABLES = ("ReservationEquipment", "Reservations", "Equipment", "Computers", "Spaces")
RESERVATION_TABLES = TABLES[:2]
# Tables whose id column is an identity. seed() moves each sequence past the
# ids the demo data inserts by hand.
ID_COLUMNS = {
    "Spaces": "space_id",
    "Computers": "computer_id",
    "Equipment": "equipment_id",
    "Reservations": "reservation_id",
}
IDENTIFIER = re.compile(r"^[A-Za-z0-9_]+$")
# 64-bit key for pg_advisory_lock during first-boot table creation and seeding ("ESPORTS" in ASCII).
INIT_LOCK_ID = 0x4553504F525453

DatabaseError = psycopg.Error
IntegrityError = psycopg.IntegrityError


@cache
def _secret(arn: str) -> dict:
    """Fetch the database secret once per process. boto3 finds the region and
    credentials from the instance profile (AWS_DEFAULT_REGION picks the region)."""
    import boto3

    response = boto3.client("secretsmanager").get_secret_value(SecretId=arn)
    return json.loads(response["SecretString"])


def settings() -> dict:
    arn = os.environ.get("ESPORTS_DB_SECRET_ARN")
    if arn:
        secret = _secret(arn)
        cfg = {
            "host": secret["host"],
            "port": int(secret.get("port", 5432)),
            "user": secret["username"],
            "password": secret["password"],
            "dbname": secret.get("dbname", "esports"),
        }
    else:
        cfg = {
            "host": os.environ.get("ESPORTS_DB_HOST", "127.0.0.1"),
            "port": int(os.environ.get("ESPORTS_DB_PORT", "5432")),
            "user": os.environ.get("ESPORTS_DB_USER", "esports"),
            "password": os.environ.get("ESPORTS_DB_PASSWORD", "esports"),
            "dbname": "esports",
        }
    cfg["dbname"] = os.environ.get("ESPORTS_DB_NAME", cfg["dbname"])
    _check_identifier(cfg["dbname"])
    return cfg


def database_target() -> str:
    """Short description of where this process connects, for script messages."""
    cfg = settings()
    return f"{cfg['user']}@{cfg['host']}:{cfg['port']}/{cfg['dbname']}"


def _check_identifier(name: str) -> None:
    if not IDENTIFIER.fullmatch(name):
        raise ValueError(f"invalid database name: {name}")


def session_time_zone() -> str:
    """This machine's UTC offset, e.g. '-05:00', so CURRENT_DATE and
    LOCALTIMESTAMP in the SQL files match the lounge clock."""
    offset = datetime.now().astimezone().strftime("%z")
    return f"{offset[:3]}:{offset[3:]}"


class Row:
    """One result row. Supports row['column'] and row[0], and unpacks like a tuple."""

    def __init__(self, columns, values):
        self._values = tuple(values)
        self._index = dict(zip(columns, self._values))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._index[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)


def _row_factory(cursor):
    columns = [column.name for column in cursor.description or ()]
    return lambda values: Row(columns, values)


class Connection:
    """A thin wrapper so app.py and the scripts don't depend on psycopg directly.

    The connection is in autocommit mode: every statement commits on its own
    unless begin() opened a transaction.
    """

    def __init__(self, raw):
        self._raw = raw

    def execute(self, sql, params=None):
        return self._raw.execute(sql, params)

    def executemany(self, sql, seq):
        with self._raw.cursor() as cursor:
            cursor.executemany(sql, list(seq))

    def execute_script(self, script: str) -> None:
        # With no parameters, Postgres runs every statement in the string.
        self._raw.execute(script)

    def _in_transaction(self) -> bool:
        return self._raw.info.transaction_status != TransactionStatus.IDLE

    def begin(self) -> None:
        self._raw.execute("BEGIN")

    def commit(self) -> None:
        if self._in_transaction():
            self._raw.execute("COMMIT")

    def rollback(self) -> None:
        if self._in_transaction():
            self._raw.execute("ROLLBACK")

    def close(self) -> None:
        self._raw.close()


def _raw_connect(dbname: str):
    cfg = settings()
    return psycopg.connect(
        host=cfg["host"],
        port=cfg["port"],
        user=cfg["user"],
        password=cfg["password"],
        dbname=dbname,
        autocommit=True,
        connect_timeout=5,
    )


def connect() -> Connection:
    raw = _raw_connect(settings()["dbname"])
    raw.row_factory = _row_factory
    # Return timestamps as 'YYYY-MM-DD HH:MM:SS' text, the format the API already uses.
    raw.adapters.register_loader("timestamp", TextLoader)
    raw.execute(f"SET TIME ZONE INTERVAL '{session_time_zone()}' HOUR TO MINUTE")
    return Connection(raw)


def _maintenance(sql: str) -> None:
    """Run CREATE/DROP DATABASE from the built-in 'postgres' database."""
    raw = _raw_connect("postgres")
    try:
        raw.execute(sql)
    finally:
        raw.close()


def recreate_database(name: Optional[str] = None) -> None:
    """Drop and recreate an empty database. Used by tests so each run starts clean."""
    name = name or settings()["dbname"]
    _check_identifier(name)
    _maintenance(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    _maintenance(f'CREATE DATABASE "{name}"')


def drop_database(name: str) -> None:
    _check_identifier(name)
    _maintenance(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def has_tables(db: Connection) -> bool:
    # Postgres folds unquoted names to lower case, so Spaces is stored as spaces.
    found = {
        row[0]
        for row in db.execute(
            """SELECT table_name FROM information_schema.tables
               WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"""
        )
    }
    return {table.lower() for table in TABLES} <= found


def row_count(db: Connection) -> int:
    return sum(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in TABLES)


def table_counts(db: Connection) -> dict[str, int]:
    return {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in reversed(TABLES)}


def create_tables(db: Connection) -> None:
    """Drop and recreate every table. Existing data is lost."""
    db.execute_script(SCHEMA.read_text(encoding="utf-8"))


def clear(db: Connection, reservations_only: bool = False) -> dict[str, int]:
    """Delete rows but keep the tables. Returns the number deleted per table."""
    tables = RESERVATION_TABLES if reservations_only else TABLES
    deleted = {table: db.execute(f"DELETE FROM {table}").rowcount for table in tables}
    db.commit()
    return deleted


def _sync_id_sequences(db: Connection) -> None:
    """The demo data sets ids by hand, which doesn't advance the identity
    sequences. Move each one past the largest id so new rows don't collide."""
    for table, column in ID_COLUMNS.items():
        db.execute(
            f"""SELECT setval(pg_get_serial_sequence('{table.lower()}', '{column}'),
                              COALESCE(MAX({column}), 0) + 1, false)
                FROM {table}"""
        )


def seed(db: Connection, dataset: str = "default") -> None:
    """Load the demo data, plus a scenario from DATASETS. The tables must be empty."""
    if dataset != "default" and dataset not in DATASETS:
        raise ValueError(f"unknown dataset: {dataset}")
    db.execute_script(SAMPLE_DATA.read_text(encoding="utf-8"))
    if dataset != "default":
        db.execute_script(DATASETS[dataset].read_text(encoding="utf-8"))
    _sync_id_sequences(db)


def seed_if_empty(db: Connection, dataset: str = "default") -> bool:
    """Create missing tables and load the demo data only if the database is empty.

    Uses a PostgreSQL advisory lock so multiple EC2 instances booting at once
    serialize their first-boot setup instead of racing. Returns True if this call
    seeded the database, or False if rows were already present.
    """
    if dataset != "default" and dataset not in DATASETS:
        raise ValueError(f"unknown dataset: {dataset}")
    db.execute("SELECT pg_advisory_lock(%s)", (INIT_LOCK_ID,))
    try:
        if not has_tables(db):
            create_tables(db)
        elif row_count(db):
            return False
        seed(db, dataset)
        return True
    finally:
        db.execute("SELECT pg_advisory_unlock(%s)", (INIT_LOCK_ID,))
