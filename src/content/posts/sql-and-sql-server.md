---
title: "SQL 표준과 SQL Server에서 쿼리 결과를 검산하는 법"
description: "SQL과 ANSI SQL, SQL Server의 관계부터 조인, 윈도 함수, 시간 범위와 결과 검증까지 실제 쿼리로 살펴본다."
date: 2026-11-29
category: Backend
tags: ["SQL","ANSI SQL","SQL Server","PostgreSQL"]
order: 2
---

SQL은 관계형 데이터의 구조와 결과를 표현하는 언어다. ANSI SQL은 실무에서 흔히 **표준 SQL의 문법과 의미**를 가리킨다. 표준은 ISO/IEC 9075 계열로 정의되고, Microsoft SQL Server는 그 기능을 구현하면서 T-SQL의 문법과 타입을 제공하는 DBMS다. 예를 들어 `GROUP BY`와 `ROW_NUMBER`는 여러 엔진에서 쓸 수 있지만, 날짜 계산과 상위 N건의 개별 문법에는 제품별 차이가 있다. [ANSI의 SQL 표준 목록](https://webstore.ansi.org/industry/software/technology-languages/sql) · [T-SQL SELECT](https://learn.microsoft.com/en-us/sql/t-sql/queries/select-transact-sql?view=sql-server-ver17)

## 결과 한 행이 무엇인지 먼저 정한다

일별 결제 집계에서 결과 한 행은 날짜 하나다. 같은 날 유저가 두 번 결제하면 결제 유저 수에는 한 번, 총매출에는 두 거래가 모두 들어간다. 자정 경계는 시작을 포함하고 끝을 제외하는 `[start, end)`로 잡는다. 11월 7일 밤의 거래는 포함되고, 11월 8일 00시는 다음 범위에 들어간다.

```sql
SELECT CAST(paid_at AS DATE) AS day,
       COUNT(DISTINCT user_id) AS payers,
       SUM(amount) AS gross
FROM payments
WHERE paid_at >= CAST('2026-11-01' AS DATE)
  AND paid_at <  CAST('2026-11-08' AS DATE)
GROUP BY CAST(paid_at AS DATE)
ORDER BY day;
```

| 날짜 | 결제 유저 | 총 결제액 |
| --- | ---: | ---: |
| 11월 1일 | 2 | 6,000 |
| 11월 2일 | 1 | 5,000 |
| 11월 7일 | 1 | 4,000 |

`FROM`과 `JOIN`이 행을 구성하고 `WHERE`가 집계 전의 행을 거른다. `GROUP BY`는 행을 그룹으로 만들고 `HAVING`은 그 그룹을 거른다. `SELECT`의 출력을 `ORDER BY`로 정렬할 수 있다. 이 순서는 쿼리의 의미를 설명한다. 옵티마이저는 같은 결과를 계산하기 위해 필터를 미리 적용하거나 내부 조인의 순서를 바꿀 수 있다. [SQL Server 쿼리 처리 아키텍처](https://learn.microsoft.com/en-us/sql/relational-databases/query-processing-architecture-guide?view=sql-server-ver17)

## 중복과 NULL이 결과를 바꾸는 경우

한 유저에 결제 두 건과 접속 세 건이 있을 때 유저 ID만으로 두 테이블을 조인하면 6행이 생긴다. 각 결제액도 세 번 반복된다. 날짜별 지표가 목적이면 접속과 결제를 같은 날짜 단위로 먼저 집계하고 결과를 조인한다. 결제 여부만 필요한 경우에는 `EXISTS`로 유저별 일치 유무를 계산할 수 있다.

`LEFT JOIN`에서 오른쪽 데이터의 기간 조건을 `ON`에 두면 기간 내 일치 행이 없는 유저도 남는다. 같은 조건을 `WHERE`에 두면 오른쪽 시각이 `NULL`인 행은 조건을 통과하지 못한다. 이 경우 `COUNT(*)`는 남은 유저 행을 세고, `COUNT(p.order_id)`는 주문 ID가 채워진 행만 센다. 또 `NOT IN`의 입력에 `NULL`이 있으면 불일치 비교가 UNKNOWN이 될 수 있다. 안티 조인의 목표가 일치 행 부재라면 상관된 `NOT EXISTS`에 사용할 키 조건을 적는다. [PostgreSQL 조인과 테이블 식](https://www.postgresql.org/docs/18/queries-table-expressions.html) · [PostgreSQL 서브쿼리 표현식](https://www.postgresql.org/docs/18/functions-subquery.html)

## 순위와 누계의 동점 처리

유저별 최신 거래에서 두 거래의 시각이 같을 수 있다. 이 실습에서는 거래 ID가 큰 행으로 동점을 해결한다. 임의 순서를 선택하는 업무라면 그 기준도 데이터 계약에 들어간다.

```sql
WITH ranked AS (
    SELECT user_id, order_id, paid_at,
           ROW_NUMBER() OVER (
               PARTITION BY user_id ORDER BY paid_at DESC, order_id DESC
           ) AS rn
    FROM payments
)
SELECT user_id, order_id, paid_at
FROM ranked
WHERE rn = 1
ORDER BY user_id;
```

`ROWS`는 정해진 순서대로 현재 행까지 세고, `RANGE … CURRENT ROW`는 정렬 키가 같은 행을 현재 행의 동점 그룹에 포함한다. 예제의 첫 거래 두 건이 1,000원과 2,000원이라면 첫 행의 `ROWS` 누계는 1,000원이고, 시각만 정렬 키로 쓴 `RANGE` 누계는 첫 두 행 모두 3,000원이다. `TOP (1) WITH TIES`에서 동점 기준이 시각이면 내부 정렬에는 시각만 둔다. 반환된 동점 행을 일정한 순서로 보여줄 때는 바깥 쿼리에서 ID를 정렬 조건에 추가한다. [T-SQL OVER 절](https://learn.microsoft.com/en-us/sql/t-sql/queries/select-over-clause-transact-sql?view=sql-server-ver17) · [T-SQL TOP](https://learn.microsoft.com/en-us/sql/t-sql/queries/top-transact-sql?view=sql-server-ver17)

## 문법과 실행을 함께 비교하기

| 주제 | 비교할 문법과 의미 |
| --- | --- |
| 건수 제한 | 표준의 `FETCH FIRST`, PostgreSQL·MySQL의 `LIMIT`, SQL Server의 `TOP`과 `OFFSET … FETCH NEXT` |
| 시간 | SQL Server에서 `datetime2`는 시각의 오프셋을 저장하지 않고 `datetimeoffset`은 오프셋을 포함한다. `timestamp`는 T-SQL에서 `rowversion`의 동의어다. `DATEDIFF`는 경계를 지난 횟수로 해석한다. |
| 계산 타입 | 정수끼리 나누는 식과 `DECIMAL`로 변환한 식을 비교한다. 비율은 `NULLIF(denominator, 0)`으로 분모가 없는 경우를 표시한다. |
| 실행 비용 | 실제 계획에서 예상 행 수와 실제 행 수를 확인한다. SQL Server의 `SET STATISTICS IO ON`으로 논리적 읽기를 비교하고, 범위 조건과 함수로 시간 컬럼을 감싼 조건이 같은 행을 반환하는지도 대조한다. |

공통 분석의 결과는 PostgreSQL에서 실행했다. SQL Server 파일에는 T-SQL 전용 데이터 타입과 순위 예제가 포함되어 있으며 SQL Server에서 직접 실행할 수 있다. 확인한 결과와 엔진별 실습 조건은 실행 안내에 정리했다. [날짜·시간 타입](https://learn.microsoft.com/en-us/sql/t-sql/functions/date-and-time-data-types-and-functions-transact-sql?view=sql-server-ver17) · [SQL Server의 논리적 읽기 통계](https://learn.microsoft.com/en-us/sql/t-sql/statements/set-statistics-io-transact-sql?view=sql-server-ver17) · [T-SQL 실습 파일](/lab/data-systems/sql-server.sql) · [재현 실습 안내](/lab/data-systems/README.md)
