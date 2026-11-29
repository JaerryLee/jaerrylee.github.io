---
title: "Python으로 SQL과 CSV를 추출하고 검증하기"
description: "DB와 CSV를 같은 정의로 읽고 형 변환, 결측 키의 조인, 지연 도착 로그와 증분 재처리를 검증한다."
date: 2026-11-29
category: Backend
tags: ["Python","pandas","SQL","ETL"]
order: 4
---

SQL로 작성한 보고서를 Python에서 다시 읽을 때에는 추출 시점, 컬럼 타입, 집계 규칙도 함께 전달해야 한다. 같은 로그에서 한 계산은 UTC 날짜를 쓰고 다른 계산은 로컬 날짜를 쓰면 자정 근처 거래가 다른 날로 움직인다. 작은 샘플을 만들어 날짜와 결측값부터 맞추면 차이가 생긴 원인을 확인하기 쉽다.

## DB에서 필요한 범위를 바인딩해서 읽는다

날짜와 사용자 값은 DB 드라이버의 파라미터로 전달한다. 플레이스홀더 표기는 드라이버에 따라 다르다. 아래는 PostgreSQL의 psycopg 예다. 원본 로그가 크면 기간과 컬럼을 먼저 좁히고, 줄여도 큰 결과는 커서나 청크를 사용한다. 고유 유저 수를 청크별로 계산하는 경우 전체 고유 유저 수에는 청크를 넘는 중복 제거가 필요하다. [psycopg 파라미터 전달](https://www.psycopg.org/psycopg3/docs/basic/params.html) · [pandas SQL 결과 읽기](https://pandas.pydata.org/docs/reference/api/pandas.read_sql_query.html)

```python
query = """
    SELECT user_id, occurred_at
    FROM lab_events
    WHERE event_name = 'login' AND occurred_at >= %s AND occurred_at < %s
"""
with database.cursor() as cursor:
    cursor.execute(query, (start, end))
    rows = cursor.fetchall()
```

금액에는 정수 최소 화폐 단위나 고정소수점 등 명시된 타입을 쓴다. 문자열 ID에서 앞의 0이 의미가 있으면 CSV 파서에도 문자열 타입을 지정한다. 날짜를 파싱한 뒤 값이 어느 시간대를 기준으로 저장되었는지 확인하고, 시간대 변환과 날짜 묶기를 정해진 순서대로 적용한다.

## CSV 결과를 SQL과 대조한다

```python
import pandas as pd

events = pd.read_csv("logins.csv", parse_dates=["occurred_at"])
events["day"] = events["occurred_at"].dt.date
daily = events.groupby("day")["user_id"].nunique().rename("dau")
```

실습은 PostgreSQL의 로그인 행을 CSV로 내보낸 뒤 SQL과 pandas에서 같은 날짜의 DAU를 대조한다. 11월 5일은 수집 상태를 보유한 날짜 테이블에 근거해 누락으로 남긴다. 11월 4일과 6일은 수집이 완료된 범위의 로그인 0건이다.

`pandas.merge`는 양쪽 조인 키가 모두 결측이면 그 행들을 연결할 수 있다. 일반 SQL 동등 조인에서는 `NULL = NULL`이 UNKNOWN이다. 키가 비어 있는 행을 어떻게 다룰지 정하고, 다대일 조인을 기대한다면 `validate="many_to_one"`으로 관계가 어긋난 입력을 발견할 수 있다. 실습의 결측 키 한 행은 SQL 동등 비교에서 일치하지 않고 pandas에서 한 행으로 매칭된다. [pandas merge](https://pandas.pydata.org/docs/reference/api/pandas.merge.html)

## 증분 작업에서 두 종류의 시간을 쓴다

게임 이벤트에는 발생 시각과 수집 시각이 있다. 다음 배치에서 새로 읽을 범위는 수집 시각으로 결정하고, 집계할 날짜는 발생 시각으로 결정할 수 있다. 같은 수집 시각에 여러 이벤트가 생기는 시스템이라면 수집 시각과 이벤트 ID의 순서쌍을 워터마크로 쓰거나 일정 범위를 겹쳐 읽고 이벤트 ID로 중복 제거한다.

11월 7일 23:59:59에 발생한 4,000원 결제 로그가 11월 8일 02:00에 도착했다고 가정했다. 11월 8일 00시까지 수집한 데이터로는 이전 날짜 두 건의 집계만 표시된다. 다음 날까지 다시 보면 11월 7일 결제가 4,000원 추가된다. 집계 테이블을 갱신할 때는 해당 날짜의 전체 거래를 다시 계산하고, 집계 키를 기준으로 같은 값으로 대체할 수 있다. 이 방식에서는 같은 입력으로 재실행한 결과와 전체 재계산한 해당 날짜의 결과를 비교한다.

공개 실습은 PostgreSQL 임시 테이블을 사용한다. DAU, 결측 키, 수집 마감이 바뀔 때의 결제 집계를 함께 검증한다. [Python 실습](/lab/data-systems/analytics.py) · [데이터와 실행 안내](/lab/data-systems/README.md) · [이벤트 품질 설계](/posts/event-data-quality/)

원본을 Parquet로 보관했다면 필요한 열과 날짜만 읽도록 쿼리와 파일을 구성할 수 있다. 같은 데이터를 두 배치에 저장한 뒤 읽기 범위를 비교했다. [Parquet의 열 선택과 날짜 조건](/posts/columnar-parquet-analytics/)
