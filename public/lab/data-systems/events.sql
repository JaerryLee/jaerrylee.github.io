-- PostgreSQL. These tables live only for the current connection.
CREATE TEMP TABLE lab_users (
  user_id integer PRIMARY KEY,
  signup_date date NOT NULL
);

CREATE TEMP TABLE lab_raw_events (
  event_id integer NOT NULL,
  user_id integer,
  event_name varchar(20) NOT NULL,
  occurred_at timestamp NOT NULL,
  ingested_at timestamp NOT NULL,
  schema_version integer NOT NULL DEFAULT 2
);

INSERT INTO lab_users VALUES
  (1, '2026-11-01'), (2, '2026-11-01'), (3, '2026-11-02'),
  (4, '2026-11-02'), (5, '2026-11-03'), (6, '2026-11-06');

INSERT INTO lab_raw_events (event_id, user_id, event_name, occurred_at, ingested_at)
SELECT event_id, user_id, event_name, occurred_at::timestamp, occurred_at::timestamp
FROM (VALUES
  (1, 1, 'signup',   '2026-11-01 09:00:00'),
  (2, 1, 'login',    '2026-11-01 09:01:00'),
  (3, 1, 'tutorial', '2026-11-01 09:05:00'),
  (4, 1, 'purchase', '2026-11-01 09:10:00'),
  (5, 1, 'purchase', '2026-11-01 09:10:00'),
  (6, 2, 'signup',   '2026-11-01 11:00:00'),
  (7, 2, 'login',    '2026-11-01 11:03:00'),
  (8, 2, 'purchase', '2026-11-01 11:10:00'),
  (9, 1, 'login',    '2026-11-02 09:00:00'),
  (10, 3, 'signup',   '2026-11-02 10:00:00'),
  (11, 3, 'login',    '2026-11-02 10:00:00'),
  (12, 3, 'tutorial', '2026-11-02 10:02:00'),
  (13, 3, 'purchase', '2026-11-02 10:08:00'),
  (14, 5, 'signup',   '2026-11-03 09:00:00'),
  (15, 1, 'login',    '2026-11-07 10:00:00'),
  (16, 1, 'tutorial', '2026-11-07 10:04:00'),
  (17, 1, 'purchase', '2026-11-07 23:59:59'),
  (18, 2, 'purchase', '2026-11-08 00:00:00'),
  (19, 4, 'signup',   '2026-11-02 11:00:00'),
  (20, 6, 'signup',   '2026-11-06 09:00:00'),
  (21, 1, 'login',    '2026-11-08 08:00:00'),
  (22, 3, 'login',    '2026-11-03 08:00:00'),
  (23, 6, 'login',    '2026-11-07 08:00:00'),
  (24, 6, 'tutorial', '2026-11-07 08:01:00'),
  (25, 2, 'login',    '2026-11-07 23:40:00')
) AS fixture(event_id, user_id, event_name, occurred_at);

UPDATE lab_raw_events
SET ingested_at = '2026-11-08 02:00:00'
WHERE event_id = 17;

INSERT INTO lab_raw_events VALUES
  (5, 1, 'purchase', '2026-11-01 09:10:00', '2026-11-01 09:12:00', 2),
  (90, NULL, 'login', '2026-11-02 11:00:00', '2026-11-02 11:00:00', 2),
  (91, 1, 'open_app_legacy', '2026-11-02 12:00:00', '2026-11-02 12:00:00', 1);

CREATE TEMP VIEW lab_events AS
SELECT event_id, user_id, event_name, occurred_at, ingested_at
FROM (
  SELECT e.*, ROW_NUMBER() OVER (
    PARTITION BY event_id ORDER BY ingested_at
  ) AS copy_number
  FROM lab_raw_events AS e
  JOIN lab_users AS u USING (user_id)
  WHERE e.event_name IN ('signup', 'login', 'tutorial', 'purchase')
) AS ranked
WHERE copy_number = 1;

CREATE TEMP TABLE lab_orders (
  order_id integer PRIMARY KEY,
  event_id integer NOT NULL UNIQUE,
  user_id integer NOT NULL REFERENCES lab_users,
  paid_at timestamp NOT NULL,
  amount integer NOT NULL CHECK (amount > 0)
);

INSERT INTO lab_orders VALUES
  (201, 4, 1, '2026-11-01 09:10:00', 1000),
  (202, 5, 1, '2026-11-01 09:10:00', 2000),
  (203, 8, 2, '2026-11-01 11:10:00', 3000),
  (204, 13, 3, '2026-11-02 10:08:00', 5000),
  (205, 17, 1, '2026-11-07 23:59:59', 4000),
  (206, 18, 2, '2026-11-08 00:00:00', 9000);

CREATE TEMP TABLE lab_refunds (
  refund_id integer PRIMARY KEY,
  order_id integer NOT NULL REFERENCES lab_orders,
  refunded_at timestamp NOT NULL,
  amount integer NOT NULL CHECK (amount > 0)
);

INSERT INTO lab_refunds VALUES
  (301, 202, '2026-11-02 17:00:00', 500),
  (302, 204, '2026-11-04 17:00:00', 500);

CREATE TEMP TABLE lab_calendar (
  day date PRIMARY KEY,
  activity_complete boolean NOT NULL
);

INSERT INTO lab_calendar
SELECT day, day <> DATE '2026-11-05'
FROM generate_series(DATE '2026-11-01', DATE '2026-11-08', INTERVAL '1 day') AS days(day);
