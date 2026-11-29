"""Make a PostgreSQL archive, restore into a new database and compare key invariants."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo


def snapshot(db):
    return (
        db.execute("SELECT id, balance, version FROM lab_ops.accounts ORDER BY id").fetchall(),
        db.execute("SELECT COUNT(*), MIN(id), MAX(id), SUM(tenant_id) FROM lab_ops.readings").fetchone(),
        db.execute("""
            SELECT c.relname, i.relname
            FROM pg_index AS idx
            JOIN pg_class AS c ON c.oid = idx.indrelid
            JOIN pg_class AS i ON i.oid = idx.indexrelid
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = 'lab_ops'
            ORDER BY c.relname, i.relname
        """).fetchall(),
    )


def run_backup(source):
    target_db = f"lab_restore_{uuid4().hex[:12]}"
    parameters = conninfo_to_dict(source)
    # libpq gets the password through its environment rather than a subprocess argument.
    cli_env = os.environ.copy()
    if "password" in parameters:
        cli_env["PGPASSWORD"] = parameters.pop("password")
    source_cli = make_conninfo(**parameters)
    target_cli = make_conninfo(**(parameters | {"dbname": target_db}))
    target = make_conninfo(source, dbname=target_db)

    with TemporaryDirectory() as directory, psycopg.connect(source, autocommit=True) as db:
        expected = snapshot(db)
        archive = str(Path(directory) / "lab-ops.dump")
        subprocess.run(["pg_dump", "--format=custom", "--compress=0", "--schema=lab_ops",
                        "--file", archive, "--dbname", source_cli], check=True, env=cli_env)
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target_db)))
        try:
            subprocess.run(["pg_restore", "--exit-on-error", "--no-owner", "--dbname",
                            target_cli, archive], check=True, env=cli_env)
            with psycopg.connect(target) as recovered:
                actual = snapshot(recovered)
                assert expected == actual
                try:
                    recovered.execute("INSERT INTO lab_ops.accounts (id, balance) VALUES (3, -1)")
                except psycopg.errors.CheckViolation:
                    pass
                else:
                    raise AssertionError("Restored check constraint did not reject negative balance")
        finally:
            db.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(target_db)))
    print("Restored into a separate database:", actual[0], actual[1], actual[2])
    print("Restored CHECK constraint rejected a negative balance")


if __name__ == "__main__":
    run_backup(os.environ["LAB_PG_DSN"])
