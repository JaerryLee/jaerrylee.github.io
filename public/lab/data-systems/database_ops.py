"""Verify transaction visibility and query plans on local PostgreSQL and MySQL."""
import json
import os
from uuid import uuid4

import psycopg
import pymysql
from psycopg import errors


def postgres(dsn):
    with psycopg.connect(dsn, autocommit=True) as reader, psycopg.connect(dsn) as writer:
        reader.execute("CREATE SCHEMA lab_ops")
        reader.execute("""
            CREATE TABLE lab_ops.accounts (
                id integer PRIMARY KEY,
                balance integer NOT NULL CHECK (balance >= 0),
                version integer NOT NULL DEFAULT 0
            )
        """)
        reader.execute("INSERT INTO lab_ops.accounts (id, balance) VALUES (1, 100), (2, 50)")
        writer.execute("UPDATE lab_ops.accounts SET balance = 70, version = 1 WHERE id = 1")
        observed = reader.execute("SELECT balance FROM lab_ops.accounts WHERE id = 1").fetchone()[0]
        assert observed == 100
        try:
            reader.execute("SELECT id FROM lab_ops.accounts WHERE id = 1 FOR UPDATE NOWAIT")
        except errors.LockNotAvailable as error:
            assert error.sqlstate == "55P03"
        else:
            raise AssertionError("An uncommitted row lock should have been detected")
        writer.commit()
        assert reader.execute("SELECT balance FROM lab_ops.accounts WHERE id = 1").fetchone() == (70,)
        update = reader.execute("UPDATE lab_ops.accounts SET balance = 60 WHERE id = 1 AND version = 0")
        assert update.rowcount == 0
        print("PostgreSQL: reader saw 100 before commit and 70 after commit; row locked (55P03); stale version updated 0 rows")

        reader.execute("""
            CREATE TABLE lab_ops.readings (
                id bigint PRIMARY KEY,
                tenant_id integer NOT NULL,
                recorded_at timestamp NOT NULL
            )
        """)
        reader.execute("""
            INSERT INTO lab_ops.readings
            SELECT id, id % 300, TIMESTAMP '2026-01-01' + id * INTERVAL '1 minute'
            FROM generate_series(1, 200000) AS s(id)
        """)
        reader.execute("ANALYZE lab_ops.readings")
        reader.execute("SET max_parallel_workers_per_gather = 0")
        query = """
            SELECT id, recorded_at
            FROM lab_ops.readings
            WHERE tenant_id = 42 AND recorded_at >= TIMESTAMP '2026-02-01'
              AND recorded_at < TIMESTAMP '2026-03-01'
            ORDER BY recorded_at DESC
            LIMIT 10
        """
        before = plan(reader, query)
        rows = reader.execute(query).fetchall()
        reader.execute("""
            CREATE INDEX readings_tenant_time
            ON lab_ops.readings (tenant_id, recorded_at DESC)
        """)
        after = plan(reader, query)
        wide = plan(reader, "SELECT SUM(tenant_id) FROM lab_ops.readings")
        assert "Seq Scan" in before["nodes"]
        assert "Index Scan" in after["nodes"]
        assert "Seq Scan" in wide["nodes"]
        assert rows == reader.execute(query).fetchall()
        assert after["buffer_hits"] + after["buffer_reads"] < before["buffer_hits"] + before["buffer_reads"]
        print("PostgreSQL plans", json.dumps({"before": before, "after": after, "wide": wide}))


def plan(connection, query):
    result = connection.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query).fetchone()[0][0]["Plan"]

    def nodes(step):
        return [step["Node Type"]] + [node for child in step.get("Plans", []) for node in nodes(child)]

    return {
        "nodes": nodes(result),
        "estimated_rows": result["Plan Rows"],
        "actual_rows": result["Actual Rows"],
        "buffer_hits": result.get("Shared Hit Blocks", 0),
        "buffer_reads": result.get("Shared Read Blocks", 0),
    }


def mysql(port):
    connection_params = {"host": "127.0.0.1", "port": port, "user": os.getenv("LAB_MYSQL_USER", "root"),
                         "password": os.getenv("LAB_MYSQL_PASSWORD", ""), "autocommit": True}
    name = f"lab_ops_{uuid4().hex[:12]}"
    with pymysql.connect(**connection_params) as observer:
        with observer.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE {name}")
        try:
            with pymysql.connect(database=name, **connection_params) as first, \
                    pymysql.connect(database=name, **connection_params) as second:
                with first.cursor() as a, second.cursor() as b:
                    a.execute("CREATE TABLE balances (id INT PRIMARY KEY, balance INT) ENGINE=InnoDB")
                    a.execute("INSERT INTO balances VALUES (1, 100)")
                    a.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                    a.execute("START TRANSACTION")
                    a.execute("SELECT balance FROM balances WHERE id = 1")
                    assert a.fetchone() == (100,)
                    b.execute("UPDATE balances SET balance = 70 WHERE id = 1")
                    a.execute("SELECT balance FROM balances WHERE id = 1")
                    assert a.fetchone() == (100,)
                    a.execute("SELECT balance FROM balances WHERE id = 1 FOR UPDATE")
                    assert a.fetchone() == (70,)
                    first.rollback()
                    a.execute("EXPLAIN ANALYZE SELECT * FROM balances WHERE id = 1")
                    print("MySQL InnoDB: snapshot reads 100 twice; locking read sees 70")
                    print("MySQL EXPLAIN ANALYZE:", a.fetchone()[0].strip())
        finally:
            with observer.cursor() as cursor:
                cursor.execute(f"DROP DATABASE {name}")


if __name__ == "__main__":
    if "LAB_MYSQL_PORT" in os.environ:
        mysql(int(os.environ["LAB_MYSQL_PORT"]))
    postgres(os.environ["LAB_PG_DSN"])
