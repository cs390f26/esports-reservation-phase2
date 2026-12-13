from contextlib import closing
from datetime import date, datetime, timedelta

import pytest

from esports import database


def reservations(where="1 = 1"):
    db = database.connect()
    rows = db.execute(f"SELECT space_id, start_time, status FROM Reservations WHERE {where}").fetchall()
    db.close()
    return rows


def test_database_target_defaults(monkeypatch):
    for key in ("ESPORTS_DB_HOST", "ESPORTS_DB_PORT", "ESPORTS_DB_USER", "ESPORTS_DB_NAME"):
        monkeypatch.delenv(key, raising=False)
    assert database.database_target() == "esports@127.0.0.1:5432/esports"


def test_database_target_uses_env(monkeypatch):
    monkeypatch.setenv("ESPORTS_DB_HOST", "db.internal")
    monkeypatch.setenv("ESPORTS_DB_PORT", "5433")
    monkeypatch.setenv("ESPORTS_DB_USER", "lounge")
    monkeypatch.setenv("ESPORTS_DB_NAME", "lounge")
    assert database.database_target() == "lounge@db.internal:5433/lounge"


def test_database_name_must_be_a_plain_identifier(monkeypatch):
    monkeypatch.setenv("ESPORTS_DB_NAME", "esports;drop")
    with pytest.raises(ValueError):
        database.database_target()


def test_settings_come_from_the_secret_when_an_arn_is_set(monkeypatch):
    import json
    import sys
    import types

    calls = []

    class FakeSecrets:
        def get_secret_value(self, SecretId):
            calls.append(SecretId)
            secret = {"host": "db.rds", "port": 5432, "username": "admin", "password": "pw", "dbname": "lounge"}
            return {"SecretString": json.dumps(secret)}

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda service: FakeSecrets()))
    monkeypatch.setenv("ESPORTS_DB_SECRET_ARN", "arn:aws:secretsmanager:us-east-1:123:secret:db")
    monkeypatch.delenv("ESPORTS_DB_NAME", raising=False)
    database._secret.cache_clear()
    try:
        assert database.database_target() == "admin@db.rds:5432/lounge"
        assert database.settings()["password"] == "pw"
        monkeypatch.setenv("ESPORTS_DB_NAME", "other")
        assert database.database_target() == "admin@db.rds:5432/other"
        assert calls == ["arn:aws:secretsmanager:us-east-1:123:secret:db"]  # fetched once, then cached
    finally:
        database._secret.cache_clear()


def test_seed_moves_id_sequences_past_the_demo_rows(seeded_db):
    with closing(database.connect()) as db:
        new_id = db.execute(
            """INSERT INTO Reservations (user_name, space_id, start_time, end_time)
               VALUES ('next', 1, '2030-01-01 10:00:00', '2030-01-01 12:00:00')
               RETURNING reservation_id"""
        ).fetchone()[0]
    assert new_id == 8810


def test_create_tables(db_name):
    with closing(database.connect()) as db:
        assert not database.has_tables(db)
        database.create_tables(db)
        assert database.has_tables(db)
        assert database.row_count(db) == 0


def test_seed_loads_the_demo_data(seeded_db):
    with closing(database.connect()) as db:
        counts = database.table_counts(db)
    assert counts == {
        "Spaces": 6,
        "Computers": 6,
        "Equipment": 5,
        "Reservations": 9,
        "ReservationEquipment": 8,
    }


def test_every_block_today_has_a_booking(seeded_db):
    today = date.today().isoformat()
    booked_hours = {
        int(start[11:13])
        for _space, start, status in reservations()
        if status == "CONFIRMED" and start.startswith(today)
    }
    assert booked_hours == {10, 12, 14, 16, 18, 20}


def test_seed_rejects_unknown_dataset(db_name):
    with closing(database.connect()) as db:
        database.create_tables(db)
        with pytest.raises(ValueError):
            database.seed(db, "fortnite")


def current_or_next_block(now):
    if now.hour < 10:
        return now.replace(hour=10, minute=0, second=0, microsecond=0)
    if now.hour >= 22:
        return (now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    return now.replace(hour=now.hour - now.hour % 2, minute=0, second=0, microsecond=0)


def test_overwatch_books_every_desk_for_the_current_block(db_name):
    db = database.connect()
    database.create_tables(db)
    database.seed(db, "overwatch")
    db.close()

    block = current_or_next_block(datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    in_block = reservations(f"start_time = '{block}' AND status = 'CONFIRMED'")
    assert sorted(space for space, _start, _status in in_block) == [1, 2, 3, 4, 5, 6]

    with closing(database.connect()) as db:
        names = {row[0] for row in db.execute(f"SELECT user_name FROM Reservations WHERE start_time = '{block}'")}
        station_6_active = db.execute("SELECT is_active FROM Spaces WHERE space_id = 6").fetchone()[0]
    assert names == {"Overwatch Match"}
    assert station_6_active == 1


def test_confirmed_slot_is_unique_until_cancelled(db_name):
    db = database.connect()
    database.create_tables(db)
    database.seed(db)
    with pytest.raises(database.IntegrityError):
        db.execute(
            """INSERT INTO Reservations (user_name, space_id, start_time, end_time, status)
               SELECT 'other', space_id, start_time, end_time, 'CONFIRMED'
               FROM Reservations WHERE reservation_id = 8801"""
        )
    db.execute("UPDATE Reservations SET status = 'CANCELLED' WHERE reservation_id = 8801")
    db.execute(
        """INSERT INTO Reservations (user_name, space_id, start_time, end_time, status)
           SELECT 'other', space_id, start_time, end_time, 'CONFIRMED'
           FROM Reservations WHERE reservation_id = 8801"""
    )
    db.close()


def test_clear_everything(seeded_db):
    with closing(database.connect()) as db:
        deleted = database.clear(db)
        assert deleted["Spaces"] == 6
        assert database.row_count(db) == 0
        assert database.has_tables(db)


def test_clear_reservations_only(seeded_db):
    with closing(database.connect()) as db:
        deleted = database.clear(db, reservations_only=True)
        counts = database.table_counts(db)
    assert set(deleted) == {"ReservationEquipment", "Reservations"}
    assert counts["Reservations"] == 0
    assert counts["Spaces"] == 6


def test_seed_if_empty_creates_tables_seeds_once_and_preserves_existing_data(db_name):
    with closing(database.connect()) as db:
        assert database.seed_if_empty(db) is True
        assert database.table_counts(db) == {
            "Spaces": 6,
            "Computers": 6,
            "Equipment": 5,
            "Reservations": 9,
            "ReservationEquipment": 8,
        }
        db.execute("UPDATE Spaces SET space_name = 'Custom Rig' WHERE space_id = 1")
        assert database.seed_if_empty(db) is False
        name = db.execute("SELECT space_name FROM Spaces WHERE space_id = 1").fetchone()[0]
    assert name == "Custom Rig"


def test_seed_if_empty_seeds_existing_empty_tables(db_name):
    with closing(database.connect()) as db:
        database.create_tables(db)
        assert database.seed_if_empty(db, "overwatch") is True
        station_6_active = db.execute("SELECT is_active FROM Spaces WHERE space_id = 6").fetchone()[0]
    assert station_6_active is True


def test_seed_if_empty_rejects_unknown_dataset(db_name):
    with closing(database.connect()) as db:
        with pytest.raises(ValueError):
            database.seed_if_empty(db, "fortnite")
        assert not database.has_tables(db)


def test_seed_if_empty_concurrent_runs_seed_once(db_name):
    import threading

    results = []
    errors = []
    start = threading.Barrier(3, timeout=10)

    def attempt():
        try:
            with closing(database.connect()) as db:
                start.wait()
                results.append(database.seed_if_empty(db))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=attempt) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert sorted(results) == [False, False, True]
    with closing(database.connect()) as db:
        assert database.table_counts(db) == {
            "Spaces": 6,
            "Computers": 6,
            "Equipment": 5,
            "Reservations": 9,
            "ReservationEquipment": 8,
        }


def test_seed_if_empty_waits_for_advisory_lock_and_releases_it(db_name):
    import threading

    done = threading.Event()
    results = []
    errors = []

    def worker():
        try:
            with closing(database.connect()) as db:
                results.append(database.seed_if_empty(db))
        except Exception as exc:
            errors.append(exc)
        finally:
            done.set()

    with closing(database.connect()) as holder:
        holder.execute("SELECT pg_advisory_lock(%s)", (database.INIT_LOCK_ID,))
        try:
            thread = threading.Thread(target=worker)
            thread.start()
            assert not done.wait(0.15)
            assert not database.has_tables(holder)
        finally:
            holder.execute("SELECT pg_advisory_unlock(%s)", (database.INIT_LOCK_ID,))

        thread.join(timeout=10)
        assert done.is_set()
        assert errors == []
        assert results == [True]
        assert database.has_tables(holder)
        # Confirm seed_if_empty released the advisory lock when finished.
        acquired = holder.execute("SELECT pg_try_advisory_lock(%s)", (database.INIT_LOCK_ID,)).fetchone()[0]
        assert acquired is True
        holder.execute("SELECT pg_advisory_unlock(%s)", (database.INIT_LOCK_ID,))
