---
title: "Parquet 분석 쿼리가 읽는 데이터를 줄이는 법"
description: "Dremel 논문과 DuckDB 글을 바탕으로 열 선택, 조건 푸시다운, 로우 그룹 통계를 같은 데이터의 두 배치로 비교한다."
date: 2026-11-29
category: Research Notes
tags: ["Parquet","DuckDB","Dremel","Analytics"]
order: 20
---

“1월 3일의 매출 합계”에는 전체 이벤트의 모든 컬럼이 필요하지 않다. 날짜 조건을 확인하고 조건에 해당하는 금액만 더하면 된다. Google의 Dremel 논문은 중첩 데이터에서도 필요한 컬럼을 골라 읽을 수 있는 저장 구조와 분산 집계 구조를 설명했다. 이 글은 로컬 Parquet 파일과 DuckDB에서 저장 배치가 읽을 범위에 미치는 영향을 확인한다. [Dremel 원 논문](https://www.vldb.org/pvldb/vol3/R29.pdf) · [DuckDB의 Parquet 분석 글](https://duckdb.org/2021/06/25/querying-parquet)

## 열 단위 저장과 로우 그룹

Parquet 파일은 행을 로우 그룹(row group)으로 나누고, 그룹 안의 값을 컬럼별 청크에 저장한다. 여러 컬럼 중 날짜와 금액만 쓰는 쿼리는 이벤트 ID나 큰 텍스트 값을 읽을 필요가 없다. 읽는 쪽에서 필요한 컬럼만 요청하는 동작을 **프로젝션 푸시다운**이라고 한다. [Apache Parquet 파일 형식](https://parquet.apache.org/docs/file-format/)

스캐너는 날짜 조건도 읽는 단계에 적용할 수 있다. 날짜 컬럼의 로우 그룹 통계에 최솟값과 최댓값이 있으면, 조회 범위와 겹치지 않는 그룹은 후보에서 제외할 수 있다. 범위와 겹치는 그룹은 조건을 만족하는 행이 있을 수 있으므로 값을 더 확인한다. 컬럼 선택이 줄이는 것은 읽을 **열**이고, 조건과 통계가 줄이는 것은 읽을 **범위**다. [DuckDB의 Parquet 부분 읽기](https://duckdb.org/docs/data/parquet)

## 같은 행을 다른 순서로 저장한다

합성 이벤트 131,072행을 생성했다. 하루에 8,192행씩 16일간 데이터가 있고, 컬럼은 ID, 일자, 금액, 텍스트다. 동일 데이터를 두 파일에 썼다. 하나는 날짜순, 다른 하나는 ID 해시 순서로 배치했다. 두 파일 모두 로우 그룹에 8,192행을 쓰고 Zstandard로 압축했다.

```sql
SELECT COUNT(*), SUM(amount)
FROM read_parquet('sorted.parquet')
WHERE event_day >= DATE '2026-01-03'
  AND event_day <  DATE '2026-01-04';
```

| 물리 배치 | 조건과 min/max가 겹치는 로우 그룹 | 조회 행 수 | 금액 합계 |
| --- | ---: | ---: | ---: |
| 일자순 | 1 / 16 | 8,192 | 405,264 |
| 여러 날짜가 섞인 순서 | 16 / 16 | 8,192 | 405,264 |

일자순 파일에서는 각 그룹의 날짜 범위가 좁다. 서로 다른 날짜가 대부분의 그룹에 섞이면 min/max 범위가 넓어져 조건에 해당하는 행이 없더라도 그룹을 열어 확인해야 할 수 있다. 두 파일의 집계값은 같다. 표의 그룹 수는 메타데이터로 계산한 **후보 수**다. 실제 스토리지 I/O나 경과 시간은 캐시, 읽기 전략, 압축과 병렬 처리에 따라 달라진다.

## 실행 계획과 파일 메타데이터를 같이 본다

DuckDB 1.4.4에서 `EXPLAIN`의 `READ_PARQUET` 아래에 `Projections: amount`와 날짜 `Filters`가 찍혔다. 계획의 투영 목록에 금액만 보여도 날짜 컬럼은 필터 계산에 쓰인다. `parquet_metadata`에서는 날짜 컬럼의 그룹별 최솟값과 최댓값을 비교했다. 계획에 필터가 있다는 사실과, 메타데이터가 실제로 좁은 후보 범위를 만든다는 사실을 각각 확인할 수 있다. [DuckDB의 Parquet 메타데이터](https://duckdb.org/docs/current/data/parquet/metadata)

분석 쿼리가 대부분 한 달의 데이터를 읽는다면 날짜를 기준으로 파일을 나누거나 정렬하는 편이 후보를 줄이는 데 도움이 될 수 있다. 여러 조건에 동시에 최적인 순서는 없으므로 자주 사용하는 필터와 그룹 크기를 먼저 본다. 파일이 지나치게 작아지면 파일 목록을 조회하고 메타데이터를 여는 비용도 커질 수 있다. 포맷, 파일 배치, 쿼리 계획을 함께 검토한다.

[Parquet 실습 코드](/lab/data-systems/parquet_scan.py) · [SQL과 Python 데이터 추출](/posts/python-sql-data-extraction/) · [인덱스 실행 계획 읽기](/posts/indexes-and-query-plans/)
