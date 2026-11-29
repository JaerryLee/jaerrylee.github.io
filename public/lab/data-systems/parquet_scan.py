"""Compare Parquet row-group ranges for the same rows in two physical layouts."""
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb


AGGREGATE = """
    SELECT COUNT(*), SUM(amount)
    FROM read_parquet(?)
    WHERE event_day >= DATE '2026-01-03' AND event_day < DATE '2026-01-04'
"""

METADATA = """
    SELECT COUNT(*) AS total_groups, COUNT(*) FILTER (
        WHERE CAST(stats_max_value AS DATE) >= DATE '2026-01-03'
          AND CAST(stats_min_value AS DATE) < DATE '2026-01-04'
    ) AS candidate_groups
    FROM parquet_metadata(?)
    WHERE path_in_schema = 'event_day'
"""


def main():
    with TemporaryDirectory() as directory, duckdb.connect() as db:
        db.execute("SET threads = 1")
        db.execute("""
            CREATE TABLE events AS
            SELECT id, DATE '2026-01-01' + CAST(id // 8192 AS INT) AS event_day,
                   id % 100 AS amount, md5(id::VARCHAR) AS payload
            FROM range(131072) AS ids(id)
        """)
        files = [
            ("sorted", "event_day, id"),
            ("mixed", "hash(id), id"),
        ]
        expected = (8192, sum(id % 100 for id in range(8192 * 2, 8192 * 3)))
        for name, ordering in files:
            path = str(Path(directory) / f"{name}.parquet")
            db.sql(f"SELECT * FROM events ORDER BY {ordering}").write_parquet(
                path, row_group_size=8192, compression="zstd"
            )
            result = db.execute(AGGREGATE, [path]).fetchone()
            assert result == expected
            total, candidates = db.execute(METADATA, [path]).fetchone()
            assert total == 16 and candidates == (1 if name == "sorted" else 16)
            explain = db.execute("EXPLAIN " + AGGREGATE, [path]).fetchone()[1]
            assert "READ_PARQUET" in explain and "Filters:" in explain and "Projections: amount" in explain
            print(f"{name}: result={result}, min/max candidates={candidates}/{total}")
            if name == "sorted":
                print(explain)


if __name__ == "__main__":
    main()
