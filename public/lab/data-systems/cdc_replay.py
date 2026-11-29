"""Replay a synthetic change log and atomically checkpoint a SQLite projection."""
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from typing import Optional


@dataclass(frozen=True)
class Change:
    partition: int
    offset: int
    order_id: int
    version: int
    amount: Optional[int]


class InterruptedBatch(Exception):
    pass


def initialize(db):
    db.executescript("""
        CREATE TABLE order_state (
            order_id INTEGER PRIMARY KEY,
            version INTEGER NOT NULL,
            amount INTEGER CHECK (amount >= 0)
        );
        CREATE TABLE checkpoint (
            partition_id INTEGER PRIMARY KEY,
            last_offset INTEGER NOT NULL
        );
    """)


def apply_change(db, event, *, interrupt=False):
    with db:
        db.execute("BEGIN IMMEDIATE")
        saved = db.execute(
            "SELECT last_offset FROM checkpoint WHERE partition_id = ?",
            (event.partition,),
        ).fetchone()
        if saved is not None and saved[0] >= event.offset:
            return False

        row = db.execute("""
            INSERT INTO order_state (order_id, version, amount) VALUES (?, ?, ?)
            ON CONFLICT (order_id) DO UPDATE
            SET version = excluded.version, amount = excluded.amount
            WHERE excluded.version > order_state.version
        """, (event.order_id, event.version, event.amount))
        if interrupt:
            raise InterruptedBatch

        db.execute("""
            INSERT INTO checkpoint (partition_id, last_offset) VALUES (?, ?)
            ON CONFLICT (partition_id) DO UPDATE
            SET last_offset = excluded.last_offset
        """, (event.partition, event.offset))
        return row.rowcount == 1


def state(db):
    rows = db.execute("SELECT order_id, version, amount FROM order_state ORDER BY order_id").fetchall()
    offsets = db.execute("SELECT * FROM checkpoint ORDER BY partition_id").fetchall()
    return rows, offsets


def main():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "projection.db"
        with closing(sqlite3.connect(path)) as db:
            initialize(db)
            assert apply_change(db, Change(0, 20, 101, 1, 1000))
            assert apply_change(db, Change(1, 5, 202, 1, 2500))
            snapshot = state(db)
            update = Change(0, 21, 101, 2, 1200)
            try:
                apply_change(db, update, interrupt=True)
            except InterruptedBatch:
                pass

        with closing(sqlite3.connect(path)) as db:
            assert state(db) == snapshot
            assert apply_change(db, update)
            assert not apply_change(db, update)
            assert apply_change(db, Change(0, 22, 101, 3, None))
            assert not apply_change(db, Change(0, 23, 101, 2, 1200))
            assert not apply_change(db, Change(1, 6, 202, 1, 2500))
            rows, offsets = state(db)
            assert rows == [(101, 3, None), (202, 1, 2500)]
            assert offsets == [(0, 23), (1, 6)]
            assert db.execute("SELECT SUM(amount) FROM order_state").fetchone() == (2500,)
            print("Rollback kept both state and offset; replay was safe.")
            print("Projection:", rows, "checkpoint:", offsets)


if __name__ == "__main__":
    main()
