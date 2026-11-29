-- Run in SQL Server. Local temporary tables remain in the current session.
CREATE TABLE #orders (
    order_id int PRIMARY KEY,
    user_id int NOT NULL,
    paid_at datetime2(0) NOT NULL,
    amount decimal(12, 0) NOT NULL CHECK (amount > 0)
);

INSERT INTO #orders VALUES
    (201, 1, '2026-11-01T09:10:00', 1000),
    (202, 1, '2026-11-01T09:10:00', 2000),
    (203, 2, '2026-11-01T11:10:00', 3000),
    (204, 3, '2026-11-02T10:08:00', 5000),
    (205, 1, '2026-11-07T23:59:59', 4000),
    (206, 2, '2026-11-08T00:00:00', 9000);

-- Daily grain, a half-open reporting interval, and a physical order.
SELECT CAST(paid_at AS date) AS day,
       COUNT(DISTINCT user_id) AS payers,
       SUM(amount) AS gross
FROM #orders
WHERE paid_at >= CAST('2026-11-01T00:00:00' AS datetime2(0))
  AND paid_at < CAST('2026-11-08T00:00:00' AS datetime2(0))
GROUP BY CAST(paid_at AS date)
ORDER BY day;

-- The sort key resolves timestamp ties without changing the grouping.
WITH ranked AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY user_id ORDER BY paid_at DESC, order_id DESC
    ) AS rn
    FROM #orders
    WHERE paid_at < CAST('2026-11-08T00:00:00' AS datetime2(0))
)
SELECT user_id, order_id, amount
FROM ranked
WHERE rn = 1
ORDER BY user_id;

-- The earliest timestamp is shared by two orders. Sort the tied rows outside.
SELECT order_id, amount
FROM (
    SELECT TOP (1) WITH TIES order_id, amount
    FROM #orders
    ORDER BY paid_at
) AS ranked
ORDER BY order_id;

-- Show how repeated ORDER BY values affect cumulative results.
SELECT order_id, paid_at, amount,
       SUM(amount) OVER (ORDER BY paid_at, order_id ROWS UNBOUNDED PRECEDING) AS running_rows,
       SUM(amount) OVER (ORDER BY paid_at RANGE UNBOUNDED PRECEDING) AS running_range
FROM #orders
ORDER BY paid_at, order_id;

CREATE INDEX orders_paid_at ON #orders (paid_at);
SET STATISTICS IO ON;
SELECT order_id FROM #orders WHERE CAST(paid_at AS date) = CAST('2026-11-01' AS date);
SELECT order_id FROM #orders
WHERE paid_at >= CAST('2026-11-01T00:00:00' AS datetime2(0))
  AND paid_at <  CAST('2026-11-02T00:00:00' AS datetime2(0));
SET STATISTICS IO OFF;

DROP TABLE #orders;

CREATE TABLE #flow (
    event_id int PRIMARY KEY,
    user_id int NOT NULL,
    event_name varchar(20) NOT NULL,
    occurred_at datetime2(0) NOT NULL
);

INSERT INTO #flow VALUES
    (2, 1, 'login', '2026-11-01T09:01:00'), (3, 1, 'tutorial', '2026-11-01T09:05:00'),
    (4, 1, 'purchase', '2026-11-01T09:10:00'), (5, 1, 'purchase', '2026-11-01T09:10:00'),
    (7, 2, 'login', '2026-11-01T11:03:00'), (8, 2, 'purchase', '2026-11-01T11:10:00'),
    (9, 1, 'login', '2026-11-02T09:00:00'), (11, 3, 'login', '2026-11-02T10:00:00'),
    (12, 3, 'tutorial', '2026-11-02T10:02:00'), (13, 3, 'purchase', '2026-11-02T10:08:00'),
    (15, 1, 'login', '2026-11-07T10:00:00'), (16, 1, 'tutorial', '2026-11-07T10:04:00'),
    (17, 1, 'purchase', '2026-11-07T23:59:59'), (18, 2, 'purchase', '2026-11-08T00:00:00'),
    (21, 1, 'login', '2026-11-08T08:00:00'), (22, 3, 'login', '2026-11-03T08:00:00'),
    (23, 6, 'login', '2026-11-07T08:00:00'), (24, 6, 'tutorial', '2026-11-07T08:01:00'),
    (25, 2, 'login', '2026-11-07T23:40:00');

WITH logins AS (
    SELECT * FROM #flow
    WHERE event_name = 'login' AND occurred_at >= '2026-11-01T00:00:00'
      AND occurred_at < '2026-11-08T00:00:00'
),
tutorials AS (
    SELECT l.user_id, l.occurred_at AS login_at, t.occurred_at AS tutorial_at, t.event_id AS tutorial_id
    FROM logins AS l
    JOIN #flow AS t ON t.user_id = l.user_id AND t.event_name = 'tutorial'
      AND (t.occurred_at > l.occurred_at OR (t.occurred_at = l.occurred_at AND t.event_id > l.event_id))
      AND t.occurred_at < DATEADD(minute, 30, l.occurred_at)
),
purchasers AS (
    SELECT t.user_id FROM tutorials AS t
    WHERE EXISTS (
        SELECT 1 FROM #flow AS p
        WHERE p.user_id = t.user_id AND p.event_name = 'purchase'
          AND (p.occurred_at > t.tutorial_at OR (p.occurred_at = t.tutorial_at AND p.event_id > t.tutorial_id))
          AND p.occurred_at < DATEADD(minute, 30, t.login_at)
    )
)
SELECT (SELECT COUNT(DISTINCT user_id) FROM logins) AS started,
       (SELECT COUNT(DISTINCT user_id) FROM tutorials) AS tutorial,
       (SELECT COUNT(DISTINCT user_id) FROM purchasers) AS purchased;

DROP TABLE #flow;
