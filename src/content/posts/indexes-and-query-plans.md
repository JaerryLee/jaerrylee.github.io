---
title: "인덱스와 실행 계획으로 느린 쿼리를 진단하는 법"
description: "20만 행에서 복합 인덱스 전후 계획과 버퍼를 비교하고, 스캔·통계·락과 I/O를 구분해 읽는다."
date: 2026-11-29
category: Backend
tags: ["PostgreSQL","MySQL","Index","EXPLAIN"]
order: 14
---

테넌트 하나의 최신 이벤트 10건을 조회할 때 테이블의 20만 행을 모두 읽고 알아맞은 행을 정렬하면 결과는 맞다. 같은 테넌트의 시각 순서로 이미 정렬된 인덱스가 있으면 필요한 범위에서 앞 10건을 읽을 수 있다. 반대로 대부분의 행을 읽는 합계에서는 테이블 스캔이 합리적일 수 있다. 실행 계획은 이 선택에 대한 기록이다.

## 인덱스 컬럼의 순서와 비용

B-tree는 키 순서가 유지되므로 등호, 범위 조건과 정렬을 지원한다. `(tenant_id, recorded_at DESC)`에서 첫 키의 값으로 범위를 좁힌 다음, 그 테넌트의 기록을 최신부터 탐색할 수 있다. 두 번째 열만 주어진 쿼리에서 접근 방식은 엔진, 통계와 데이터 분포에 따라 결정된다. 인덱스는 쓰기 시 갱신해야 하고 디스크 공간을 사용한다. [PostgreSQL 복합 인덱스](https://www.postgresql.org/docs/18/indexes-multicolumn.html)

PostgreSQL의 일반 테이블은 힙 구조이며 B-tree 엔트리를 따라 테이블 행을 읽을 수 있다. InnoDB에서는 클러스터 인덱스가 행 데이터를 저장하고 보조 인덱스에 기본키가 포함된다. 따라서 InnoDB에서는 넓은 기본키가 보조 인덱스 저장량에도 영향을 준다. 인덱스에 필요한 열이 다 있어도 실제 접근은 엔진의 행 가시성 검사와 구현에 따라 달라질 수 있다. [MySQL InnoDB 클러스터·보조 인덱스](https://dev.mysql.com/doc/refman/8.4/en/innodb-index-types.html)

## 같은 쿼리의 인덱스 전후 계획

```sql
SELECT id, recorded_at
FROM lab_ops.readings
WHERE tenant_id = 42
  AND recorded_at >= TIMESTAMP '2026-02-01'
  AND recorded_at <  TIMESTAMP '2026-03-01'
ORDER BY recorded_at DESC
LIMIT 10;
```

PostgreSQL 18.7에서 합성 행 20만 개를 적재하고 통계를 갱신했다. 인덱스 전후 반환된 10행은 같았다. 대표 실행의 버퍼는 아래와 같다. 값은 캐시 상태와 테이블 배치에 따라 달라질 수 있다.

| 실행 | 경로 | 공유 버퍼 적중 | 공유 버퍼 읽기 |
| --- | --- | ---: | ---: |
| 복합 인덱스 전 | Limit → Sort → Seq Scan | 1,274 | 0 |
| 복합 인덱스 후 | Limit → Index Scan | 10 | 3 |
| 전체 합계 | Aggregate → Seq Scan | 1,274 | 0 |

적중은 공유 버퍼에 있던 페이지 접근이다. 읽기는 공유 버퍼로 가져온 페이지이며 운영체제 캐시가 관여할 수 있다. 계획에서 예상 행과 실제 행이 큰 폭으로 다르면 통계의 갱신 상태와 조인 키 분포, 여러 조건의 상관을 확인한다. 실제 행 수와 반복 횟수는 루프를 함께 읽는다. SQL Server에서는 실제 계획과 `SET STATISTICS IO`, MySQL에서는 `EXPLAIN ANALYZE`를 사용해 대응되는 정보를 확인한다. [PostgreSQL EXPLAIN](https://www.postgresql.org/docs/18/using-explain.html) · [MySQL EXPLAIN](https://dev.mysql.com/doc/refman/8.4/en/explain.html)

## 지연이 어디에서 생겼는지 확인한다

낮은 DB CPU와 느린 API 응답은 함께 나타날 수 있다. 애플리케이션에서 커넥션을 얻는 데 걸린 시간, DB에서 다른 트랜잭션을 기다린 시간, 저장장치 I/O 시간을 따로 본다. PostgreSQL에서는 `pg_stat_activity`의 대기 이벤트와 블로커를 보고, MySQL에서는 Performance Schema의 락 대기 관계를 확인한다. 계획이 변했다면 쿼리별 읽기량과 예상 행을 비교하고, 저장 공간이 늘었다면 테이블·인덱스와 로그·임시 파일 증가를 나눠 본다. [PostgreSQL 모니터링](https://www.postgresql.org/docs/18/monitoring-stats.html) · [MySQL data_lock_waits](https://dev.mysql.com/doc/refman/8.4/en/performance-schema-data-lock-waits-table.html)

날짜별 파티션을 두면 조건이 닿지 않는 파티션을 제외하는 프루닝을 적용할 수 있다. 남은 파티션에서의 읽기는 인덱스와 통계가 다시 결정한다. 실험할 때는 반환 행을 대조하고, 대상 범위와 캐시 조건을 같이 기록한다. [실행 계획 재현 코드](/lab/data-systems/database_ops.py) · [SQL Server의 실행 관측](/posts/sql-and-sql-server/)
