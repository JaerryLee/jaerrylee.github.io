---
title: "세션과 퍼널로 사용자의 행동 순서를 분석하는 법"
description: "이벤트 순서, 세션 경계, 관측 기간을 정의하고 로그인에서 구매까지의 전환을 SQL로 계산한다."
date: 2026-11-29
category: Research Notes
tags: ["SQL","Funnel Analysis","Game Analytics","Window Functions"]
order: 8
---

로그인 4명, 튜토리얼 3명, 구매 2명이라는 집계가 있어도 그 숫자만으로 같은 사용자가 순서대로 세 단계를 밟았는지는 알 수 없다. 퍼널에서는 사용자가 어느 단계에서 분석 대상이 되고, 어느 시간 안에 다음 행동을 했는지 정한다.

## 세션을 끊는 규칙

이 글의 예제에서는 같은 유저의 이벤트가 30분 이상 간격을 두고 발생하면 다음 세션을 시작한다. 시간과 이벤트 ID 순으로 정렬하고 `LAG`로 앞 이벤트를 읽는다. 간격이 임계값 이상인 행을 1로 표시한 뒤 누적 합계가 세션 번호가 된다.

```sql
WITH previous AS (
  SELECT user_id, event_id, occurred_at,
         LAG(occurred_at) OVER (
             PARTITION BY user_id ORDER BY occurred_at, event_id
         ) AS previous_at
  FROM lab_events
  WHERE event_name IN ('login', 'tutorial', 'purchase')
)
SELECT *, SUM(CASE WHEN previous_at IS NULL
                    OR occurred_at >= previous_at + INTERVAL '30 minutes'
                  THEN 1 ELSE 0 END) OVER (
      PARTITION BY user_id ORDER BY occurred_at, event_id ROWS UNBOUNDED PRECEDING
  ) AS session_no
FROM previous;
```

PostgreSQL의 시간 간격 덧셈은 T-SQL에서 `DATEADD(minute, 30, previous_at)`로 표현할 수 있다. 시각이 같은 이벤트의 보조 키는 순서를 재현하기 위해 쓴다. 같은 시각 값만으로 인과적 행동 순서를 알 수 없는 데이터라면, 기록한 시퀀스 번호를 쓰거나 같은 시각을 묶는 규칙을 정한다. [T-SQL DATEADD](https://learn.microsoft.com/en-us/sql/t-sql/functions/dateadd-transact-sql?view=sql-server-ver17)

## 닫힌 퍼널과 관측 기간

예제의 닫힌 퍼널에서는 로그인한 유저만 시작 집단에 들어간다. 그 뒤 튜토리얼을 마치고 첫 로그인으로부터 30분 안에 구매한 유저를 다음 단계로 센다. SQL은 관측 범위 내 각 로그인에서 경로가 성립하는지를 먼저 계산하고, 마지막에 유저 ID를 중복 제거한다. 재로그인부터 새로 진행한 퍼널도 허용한다.

| 단계 | 유저 | 시작 집단 4명 대비 |
| --- | ---: | ---: |
| 로그인 | 4 | 100% |
| 목격한 튜토리얼 | 3 | 75% |
| 순서와 30분 조건을 만족한 구매 | 2 | 50% |

튜토리얼에서 구매로 이어진 비율을 보고할 때의 분모는 3명이다. 열린 퍼널은 튜토리얼이나 구매와 같은 중간 단계 진입도 허용하도록 정의할 수 있다. 단계별 수치와 전환율을 비교할 때는 진입 규칙과 분모를 같이 표시한다.

## 경계 사례로 결과를 검산한다

실습의 한 유저는 튜토리얼을 완료하지 않고 구매했다. 주문 데이터에는 결제자로 잡히지만 위 퍼널의 마지막 단계에는 들어가지 않는다. 또 한 유저의 저녁 구매는 오전에 수행한 튜토리얼부터 30분을 넘겼다. 기준일에 가까운 퍼널은 나중에 전환을 관측할 시간을 확보하고, 완전히 관측한 로그인만으로 비교할지 명시한다.

집계가 맞으면 세그먼트별 단계 이탈이나 전환까지 걸린 시간의 분포를 이어서 살펴볼 수 있다. [PostgreSQL 퍼널·세션 SQL](/lab/data-systems/analytics.sql) · [SQL Server 퍼널 SQL](/lab/data-systems/sql-server.sql) · [게임 지표의 분모](/posts/game-activity-and-retention/)
