"""Run the analysis examples and verify their expected results."""
import argparse
import io
import os
import re
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
from psycopg import errors
from scipy.stats import chisquare, norm

HERE = Path(__file__).resolve().parent


def queries():
    parts = re.split(r"^-- name: (\w+)\n", (HERE / "analytics.sql").read_text(), flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def database_examples(dsn):
    statements = queries()
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute((HERE / "events.sql").read_text())
        try:
            db.execute("INSERT INTO lab_orders VALUES (207, 4, 1, '2026-11-01', 1000)")
        except errors.UniqueViolation:
            pass
        else:
            raise AssertionError("An order already recorded for that event was accepted")
        daily = db.execute(statements["daily"]).fetchall()
        assert [row[1] for row in daily] == [2, 2, 1, 0, None, 0, 3]
        assert [row[2] for row in daily] == [2, 1, 0, 0, 0, 0, 1]
        assert [row[5] for row in daily] == [6000, 4500, 0, -500, 0, 0, 4000]
        assert db.execute(statements["weekly"]).fetchone() == (4,)
        assert db.execute(statements["funnel"]).fetchone() == (4, 3, 2)
        assert db.execute(statements["quality"]).fetchone() == (1, 1, 1, 1)
        assert db.execute("SELECT COUNT(*) FROM lab_events").fetchone() == (25,)
        retention = db.execute(statements["retention"]).fetchall()
        assert [row[1:] for row in retention] == [
            (2, 1, 1), (2, 1, None), (1, 0, None), (1, 1, None),
        ]
        sessions = db.execute(statements["sessions"]).fetchall()
        assert [(row[0], row[1]) for row in sessions if row[0] == 1] == [(1, n) for n in range(1, 6)]
        cutoffs = [
            {"cutoff": datetime(2026, 11, 8)},
            {"cutoff": datetime(2026, 11, 9)},
        ]
        before, after = [db.execute(statements["cutoff"], params).fetchall() for params in cutoffs]
        assert before == [(date(2026, 11, 1), 6000), (date(2026, 11, 2), 5000)]
        assert after == before + [(date(2026, 11, 7), 4000)]
        incremental_example(db, before, after, cutoffs[0]["cutoff"], cutoffs[1]["cutoff"])

        frames = db.execute("""
            SELECT order_id,
                   SUM(amount) OVER (ORDER BY paid_at, order_id ROWS UNBOUNDED PRECEDING),
                   SUM(amount) OVER (ORDER BY paid_at RANGE UNBOUNDED PRECEDING)
            FROM lab_orders ORDER BY paid_at, order_id
        """).fetchall()
        assert frames[:2] == [(201, 1000, 3000), (202, 3000, 3000)]

        with db.cursor() as cursor:
            with cursor.copy(
                "COPY (SELECT occurred_at, user_id FROM lab_events WHERE event_name = 'login') "
                "TO STDOUT WITH CSV HEADER"
            ) as copy:
                csv_data = b"".join(bytes(block) for block in copy)
        events = pd.read_csv(io.BytesIO(csv_data), parse_dates=["occurred_at"])
        days = events["occurred_at"].dt.date
        counts = events.groupby(days)["user_id"].nunique()
        for day, dau, *_ in daily:
            if dau is not None:
                assert counts.get(day, 0) == dau

        sql_matches = db.execute("SELECT 1 WHERE CAST(NULL AS integer) = CAST(NULL AS integer)").fetchall()
        null_keys = pd.DataFrame({"key": pd.Series([pd.NA], dtype="Int64")})
        assert not sql_matches and len(null_keys.merge(null_keys, on="key", validate="one_to_one")) == 1

    print("daily DAU [2, 2, 1, 0, NULL, 0, 3]; observed WAU 4; net total 14000")
    print("retention counts (size, D1, D7):", [row[1:] for row in retention])
    print("funnel 4 -> 3 -> 2; quality 1 retry, 1 missing ID, 1 old schema, 1 later day")
    print("SQL/CSV DAU equal; incremental refresh matches full recomputation; Nov 7 gross +4000")
    return daily, retention


def incremental_example(db, before, after, previous_cutoff, cutoff):
    db.execute("CREATE TEMP TABLE lab_gross_by_day (day date PRIMARY KEY, gross bigint NOT NULL)")
    with db.cursor() as cursor:
        cursor.executemany("INSERT INTO lab_gross_by_day VALUES (%s, %s)", before)
    refresh = """
        WITH changed AS (
            SELECT DISTINCT e.occurred_at::date AS day
            FROM lab_orders AS o
            JOIN lab_events AS e USING (event_id)
            WHERE e.ingested_at >= %(previous_cutoff)s AND e.ingested_at < %(cutoff)s
              AND e.occurred_at >= DATE '2026-11-01' AND e.occurred_at < DATE '2026-11-08'
        )
        INSERT INTO lab_gross_by_day (day, gross)
        SELECT c.day, SUM(o.amount)
        FROM changed AS c
        JOIN lab_events AS e ON e.occurred_at >= c.day AND e.occurred_at < c.day + 1
        JOIN lab_orders AS o USING (event_id)
        WHERE e.ingested_at < %(cutoff)s
        GROUP BY c.day
        ON CONFLICT (day) DO UPDATE SET gross = EXCLUDED.gross
    """
    params = {"previous_cutoff": previous_cutoff, "cutoff": cutoff}
    for _ in range(2):
        db.execute(refresh, params)
        assert db.execute("SELECT day, gross FROM lab_gross_by_day ORDER BY day").fetchall() == after


def analysis_examples():
    n = 5_000
    control, treatment = 1000 / n, 1100 / n
    effect = treatment - control
    standard_error = np.sqrt((control * (1 - control) + treatment * (1 - treatment)) / n)
    interval = effect + np.array([-1, 1]) * norm.ppf(0.975) * standard_error
    assert np.allclose(interval, [0.004036, 0.035964], atol=0.0001)
    assert chisquare([5000, 5000]).pvalue == 1
    assert chisquare([5000, 4000]).pvalue < 0.001
    print(f"A/B: +{100 * effect:.2f} pp; 95% CI [{100 * interval[0]:.2f}, {100 * interval[1]:.2f}] pp; relative +10%")

    initial = pd.DataFrame({"converted": [20, 720], "population": [100, 900]})
    final = pd.DataFrame({"converted": [270, 90], "population": [900, 100]})
    base_rates = initial["converted"] / initial["population"]
    final_rates = final["converted"] / final["population"]
    standardized = np.dot(final_rates, initial["population"] / initial["population"].sum())
    assert np.allclose(final_rates - base_rates, 0.1)
    assert np.isclose(standardized, 0.84)
    print("composition: 74% -> 36% observed; 84% with baseline weights")

    customers = pd.DataFrame({
        "signup": pd.to_datetime(["2026-11-01", "2026-11-01", "2026-11-15"]),
        "observed_net": [12000, 0, 8000],
    })
    as_of = pd.Timestamp("2026-12-01")
    customers["net_at_30d"] = customers["observed_net"].where(
        customers["signup"] + pd.Timedelta(days=30) <= as_of
    )
    cohort_net = customers.groupby("signup")["net_at_30d"].mean()
    assert cohort_net.iloc[0] == 6000 and pd.isna(cohort_net.iloc[1])
    print("30-day net per signup: Nov 1 cohort 6000; Nov 15 cohort incomplete")

    durations = pd.Series([-30, 4, 6, 7, 8, 8, 9, 10, 180], name="minutes")
    valid = durations[durations >= 0]
    median = valid.median()
    mad = (valid - median).abs().median()
    assert median == 8 and mad == 1.5
    histogram, _ = np.histogram(valid, bins=[0, 5, 10, 15, 200])
    assert histogram.tolist() == [1, 5, 1, 1]
    print(f"EDA: raw mean {durations.mean():.1f}, corrected mean {valid.mean():.1f}, median {median:g}, MAD {mad:g}")

    data = pd.DataFrame({"treated": [20, 22, 24, 36], "comparison": [10, 12, 14, 16]})
    changes = data.iloc[[2, 3]].diff().iloc[-1]
    did = changes["treated"] - changes["comparison"]
    assert did == 10
    divergent = data.assign(comparison=[5, 10, 14, 16])
    pretrend = divergent.iloc[:-1].diff().dropna()
    assert not pretrend["treated"].equals(pretrend["comparison"])
    divergent_changes = divergent.iloc[-1] - divergent.iloc[-2]
    assert divergent_changes["treated"] - divergent_changes["comparison"] == did
    print("DiD: treated +12, comparison +2, estimated difference +10 under assumptions")

    rng = np.random.default_rng(29)
    dates = pd.date_range("2026-08-01", periods=84)
    active = pd.Series(100 + 22 * (dates.dayofweek >= 5) + rng.integers(-4, 5, 84), index=dates, dtype=float)
    active.iloc[70] += 60
    active.iloc[77] = np.nan
    by_weekday = active.groupby(active.index.dayofweek)
    expected = by_weekday.transform(lambda series: series.shift().rolling(6, min_periods=4).median())
    scale = by_weekday.transform(
        lambda series: series.shift().rolling(6, min_periods=4).apply(
            lambda points: np.median(np.abs(points - np.median(points))), raw=True
        )
    ).clip(lower=2)
    anomaly = (active - expected).abs() > 5 * scale
    assert anomaly.iloc[70:].sum() == 1 and anomaly.iloc[70] and pd.isna(active.iloc[77])
    print("time series: campaign flagged on", dates[70].date(), "and missing telemetry on", dates[77].date())


def plot_dashboard(daily, retention, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    frame = pd.DataFrame(daily, columns=["day", "dau", "payers", "gross", "refunds", "net"])
    labels = [day.strftime("%m/%d") for day in frame["day"]]
    positions = np.arange(len(labels))
    figure, axes = plt.subplots(2, 2, figsize=(10, 6.5), layout="constrained")
    figure.suptitle("Game activity and revenue", x=0.02, ha="left", fontsize=17, fontweight="bold")
    figure.get_layout_engine().set(h_pad=0.14, w_pad=0.12)
    axes[0, 0].plot(positions, frame["dau"], marker="o", color="#194f91")
    axes[0, 0].axvspan(3.7, 4.3, color="#f7ce77", alpha=0.45)
    axes[0, 0].set(title="Daily active users", ylabel="Unique logins", ylim=(-0.2, 3.4))
    axes[0, 1].bar(positions - 0.16, frame["gross"], width=0.32, label="Gross", color="#98b9de")
    axes[0, 1].bar(positions + 0.16, frame["net"], width=0.32, label="After refunds", color="#194f91")
    axes[0, 1].set(title="Payments and refunds", ylabel="KRW")
    axes[0, 1].legend(frameon=False, fontsize=9)
    for axis in axes[0]:
        axis.set_xticks(positions, labels)
        axis.grid(axis="y", alpha=0.2)

    axes[1, 0].axis("off")
    cells = [[str(day), str(size), f"{d1}/{size}", "-" if d7 is None else f"{d7}/{size}"]
             for day, size, d1, d7 in retention]
    table = axes[1, 0].table(cellText=cells, colLabels=["Signup day", "Cohort", "D1", "D7"],
                             cellLoc="center", loc="center", colWidths=[0.32, 0.21, 0.21, 0.21])
    table.scale(1, 1.6)
    for (row, _), cell in table.get_celld().items():
        cell.set_edgecolor("#e1e7ef")
        cell.set_facecolor("#e7eff8" if row == 0 else "#ffffff")
    axes[1, 0].set_title("Signup cohort retention")
    axes[1, 1].axis("off")
    axes[1, 1].text(0.0, 0.82, "Reading notes", fontsize=12, fontweight="bold")
    axes[1, 1].text(0.0, 0.56, "Nov 5 activity telemetry is missing.", fontsize=10)
    axes[1, 1].text(0.0, 0.41, "D7 is blank until the observation window closes.", fontsize=10)
    axes[1, 1].text(0.0, 0.26, "Synthetic data. Activity uses UTC reporting days.", fontsize=10)
    figure.savefig(path, dpi=155, facecolor="white")
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--figure", type=Path)
    args = parser.parse_args()
    daily, retention = database_examples(os.environ["LAB_PG_DSN"])
    analysis_examples()
    if args.figure:
        plot_dashboard(daily, retention, args.figure)


if __name__ == "__main__":
    main()
