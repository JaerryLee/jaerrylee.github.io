"""Show write skew at PostgreSQL REPEATABLE READ and a retry at SERIALIZABLE."""
import os
from uuid import uuid4

import psycopg
from psycopg import IsolationLevel, errors, sql


def schedule(dsn, level):
    schema = f"lab_isolation_{uuid4().hex[:12]}"
    duty = sql.Identifier(schema, "duty")
    count = sql.SQL("SELECT COUNT(*) FROM {} WHERE available").format(duty)
    leave = sql.SQL("UPDATE {} SET available = FALSE WHERE operator_id = %s").format(duty)
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            admin.execute(sql.SQL("CREATE TABLE {} (operator_id integer PRIMARY KEY, available boolean NOT NULL)").format(duty))
            admin.execute(sql.SQL("INSERT INTO {} VALUES (1, TRUE), (2, TRUE)").format(duty))
            with psycopg.connect(dsn) as a, psycopg.connect(dsn) as b:
                a.isolation_level = b.isolation_level = level
                assert a.execute(count).fetchone() == b.execute(count).fetchone() == (2,)
                a.execute(leave, (1,))
                b.execute(leave, (2,))
                failures = []
                for session in (a, b):
                    try:
                        session.commit()
                    except errors.SerializationFailure as error:
                        failures.append(error.sqlstate)
                        session.rollback()
            remaining = admin.execute(count).fetchone()[0]
            if level == IsolationLevel.SERIALIZABLE:
                assert failures == ["40001"] and remaining == 1
                with psycopg.connect(dsn) as retry:
                    retry.isolation_level = level
                    assert retry.execute(count).fetchone() == (1,)
                    # The application declines the change under its own business rule.
            else:
                assert not failures and remaining == 0
            print(f"{level.name}: failures={failures}, remaining={remaining}")
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    for isolation_level in (IsolationLevel.REPEATABLE_READ, IsolationLevel.SERIALIZABLE):
        schedule(os.environ["LAB_PG_DSN"], isolation_level)
