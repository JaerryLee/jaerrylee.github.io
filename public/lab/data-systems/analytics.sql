-- PostgreSQL. Load events.sql in this connection first.
-- name: daily
WITH activity AS (
  SELECT occurred_at::date AS day, COUNT(DISTINCT user_id) AS dau
  FROM lab_events
  WHERE event_name = 'login'
    AND occurred_at >= DATE '2026-11-01' AND occurred_at < DATE '2026-11-08'
  GROUP BY occurred_at::date
),
payments AS (
  SELECT paid_at::date AS day, COUNT(DISTINCT user_id) AS payers, SUM(amount) AS gross
  FROM lab_orders
  GROUP BY paid_at::date
),
refunds AS (
  SELECT refunded_at::date AS day, SUM(amount) AS refunds
  FROM lab_refunds
  GROUP BY refunded_at::date
)
SELECT c.day, CASE WHEN c.activity_complete THEN COALESCE(a.dau, 0) END AS dau,
       COALESCE(p.payers, 0) AS payers, COALESCE(p.gross, 0) AS gross,
       COALESCE(r.refunds, 0) AS refunds, COALESCE(p.gross, 0) - COALESCE(r.refunds, 0) AS net
FROM lab_calendar AS c
LEFT JOIN activity AS a USING (day)
LEFT JOIN payments AS p USING (day)
LEFT JOIN refunds AS r USING (day)
WHERE c.day < DATE '2026-11-08'
ORDER BY c.day;

-- name: weekly
SELECT COUNT(DISTINCT user_id) AS observed_wau
FROM lab_events
WHERE event_name = 'login' AND occurred_at >= DATE '2026-11-01'
  AND occurred_at < DATE '2026-11-08';

-- name: retention
WITH login_days AS (
  SELECT DISTINCT user_id, occurred_at::date AS day
  FROM lab_events
  WHERE event_name = 'login' AND occurred_at < DATE '2026-11-09'
)
SELECT u.signup_date, COUNT(*) AS cohort_size,
       CASE WHEN d1.activity_complete THEN COUNT(l1.user_id) END AS retained_d1,
       CASE WHEN d7.activity_complete THEN COUNT(l7.user_id) END AS retained_d7
FROM lab_users AS u
LEFT JOIN lab_calendar AS d1 ON d1.day = u.signup_date + 1
LEFT JOIN lab_calendar AS d7 ON d7.day = u.signup_date + 7
LEFT JOIN login_days AS l1 ON l1.user_id = u.user_id AND l1.day = d1.day
LEFT JOIN login_days AS l7 ON l7.user_id = u.user_id AND l7.day = d7.day
GROUP BY u.signup_date, d1.activity_complete, d7.activity_complete
ORDER BY u.signup_date;

-- name: funnel
WITH logins AS (
  SELECT * FROM lab_events
  WHERE event_name = 'login' AND occurred_at >= DATE '2026-11-01'
    AND occurred_at < DATE '2026-11-08'
),
tutorials AS (
  SELECT DISTINCT l.event_id AS login_id, l.user_id, t.event_id AS tutorial_id,
         t.occurred_at AS tutorial_at, l.occurred_at AS login_at
  FROM logins AS l
  JOIN lab_events AS t ON t.user_id = l.user_id AND t.event_name = 'tutorial'
    AND (t.occurred_at, t.event_id) > (l.occurred_at, l.event_id)
    AND t.occurred_at < l.occurred_at + INTERVAL '30 minutes'
),
purchasers AS (
  SELECT t.user_id
  FROM tutorials AS t
  WHERE EXISTS (
    SELECT 1 FROM lab_events AS p
    WHERE p.user_id = t.user_id AND p.event_name = 'purchase'
      AND (p.occurred_at, p.event_id) > (t.tutorial_at, t.tutorial_id)
      AND p.occurred_at < t.login_at + INTERVAL '30 minutes'
  )
)
SELECT (SELECT COUNT(DISTINCT user_id) FROM logins) AS started,
       (SELECT COUNT(DISTINCT user_id) FROM tutorials) AS tutorial,
       (SELECT COUNT(DISTINCT user_id) FROM purchasers) AS purchased;

-- name: sessions
WITH preceding AS (
  SELECT *, LAG(occurred_at) OVER (
    PARTITION BY user_id ORDER BY occurred_at, event_id
  ) AS previous_at
  FROM lab_events
  WHERE event_name IN ('login', 'tutorial', 'purchase')
),
numbered AS (
  SELECT *, SUM(CASE WHEN previous_at IS NULL
                      OR occurred_at >= previous_at + INTERVAL '30 minutes' THEN 1 ELSE 0 END)
    OVER (PARTITION BY user_id ORDER BY occurred_at, event_id ROWS UNBOUNDED PRECEDING) AS session_no
  FROM preceding
)
SELECT user_id, session_no, MIN(occurred_at) AS started_at, COUNT(*) AS events
FROM numbered
GROUP BY user_id, session_no
ORDER BY user_id, session_no;

-- name: quality
SELECT COUNT(*) - COUNT(DISTINCT event_id) AS retries,
       COUNT(*) FILTER (WHERE user_id IS NULL) AS missing_user,
       COUNT(*) FILTER (WHERE schema_version <> 2) AS older_schema,
       COUNT(*) FILTER (WHERE ingested_at::date > occurred_at::date) AS received_later_day
FROM lab_raw_events;

-- name: cutoff
SELECT e.occurred_at::date AS day, SUM(o.amount) AS gross
FROM lab_orders AS o
JOIN lab_events AS e USING (event_id)
WHERE e.occurred_at >= DATE '2026-11-01' AND e.occurred_at < DATE '2026-11-08'
  AND e.ingested_at < %(cutoff)s
GROUP BY e.occurred_at::date
ORDER BY day;
