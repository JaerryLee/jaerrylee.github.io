# 데이터베이스와 데이터 분석 실습

블로그의 SQL, 데이터 분석, DB 운영 글에 쓰인 합성 데이터와 실행 파일이다. 모든 명령은 개발용 DB에서 실행한다. PostgreSQL 분석은 연결에만 유지되는 임시 테이블을 쓴다. 운영 실습은 새 `lab_ops` 스키마를 만들고, 복원 실습은 이름이 새로 생성된 DB를 사용한다.

## 준비

이 디렉터리의 파일을 함께 내려받으려면 [GitHub 실습 디렉터리](https://github.com/JaerryLee/jaerrylee.github.io/tree/main/public/lab/data-systems)를 열거나 저장소를 클론한다. Python 3.9에서 아래 버전으로 확인했다. 분석에는 PostgreSQL, 벡터 실습에는 Node.js와 npm이 필요하다. 운영 예제 중 MySQL, MongoDB, Redis 실습은 각각 해당 서버를 사용한다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

예를 들어 Docker에서 로컬 PostgreSQL을 시작할 수 있다. 예시 암호는 이 임시 환경에서 사용한다. 같은 메이저 버전의 `pg_dump`와 `pg_restore`를 호스트의 `PATH`에서 사용할 수 있게 한다.

```bash
docker run --rm -d --name data-systems-pg \
  -p 127.0.0.1:15473:5432 -e POSTGRES_PASSWORD=lab-only postgres:18
export LAB_PG_DSN='postgresql://postgres:lab-only@127.0.0.1:15473/postgres'
```

## SQL과 데이터 분석

[이벤트 데이터](events.sql), [분석 쿼리](analytics.sql), [Python 계산](analytics.py)을 같은 위치에 둔다. Python 실행기가 같은 세션에서 임시 테이블을 만들고 이름이 붙은 쿼리를 실행한다. `cutoff` 쿼리의 매개변수에는 psycopg의 바인딩 문법을 사용한다.

```bash
python analytics.py --figure dashboard.png
```

- PostgreSQL 18.7에서 확인한 값은 일별 DAU `2, 2, 1, 0, NULL, 0, 3`, 관측 WAU 4명, 로그인–튜토리얼–구매 퍼널 4→3→2명, 기간 중 환불 반영 금액 14,000원이다.
- SQL과 CSV로 계산한 일별 로그인 유저가 일치했다. 지연 도착한 거래가 11월 7일 총 결제액에 4,000원을 더했고, 같은 범위를 두 번 갱신해도 전체 재계산 결과와 일치했다.
- Python 계산에서는 A/B 테스트의 차이 +2.00%p와 근사 95% 신뢰구간 +0.40~+3.60%p, 세그먼트 구성비 표준화 수치 84%, 합성 데이터의 이중차분 +10%p를 확인했다.

[SQL Server용 파일](sql-server.sql)은 임시 주문·이벤트 데이터를 포함한다. SQL Server에 연결해 SSMS나 `sqlcmd -b -i sql-server.sql`로 실행할 수 있다. 같은 예제의 공통 집계와 윈도 결과는 PostgreSQL에서 검산했다. T-SQL 파일의 구문은 파서와 Microsoft 문서로 확인했으며 SQL Server 실행 결과와 실행 계획은 해당 엔진에서 확인할 수 있다.

## DB 동시성, 인덱스, 복원

빈 개발 DB에서 한 번 실행한다. 스키마가 이미 존재하면 실행은 오류로 끝난다. 다시 실행할 때는 별도의 빈 DB에 연결한다. MySQL도 함께 실행하려면 로컬 MySQL의 포트와 계정을 추가한다. MySQL 실습 계정에는 실습용 DB 생성과 삭제 권한이 필요하다.

```bash
# 선택 사항
# export LAB_MYSQL_PORT=13386 LAB_MYSQL_USER=local_user LAB_MYSQL_PASSWORD=local_password
python database_ops.py
python backup_restore.py
```

- PostgreSQL 18.7에서 커밋 전 일반 읽기 100, 커밋 후 70, 잠금 읽기의 `55P03`, 오래된 버전 조건 갱신 0행을 확인했다. 복합 인덱스 적용 전후로 같은 10행을 반환했고 `Seq Scan`에서 `Index Scan`으로 바뀌었다.
- MySQL 8.4.9 InnoDB에서 `REPEATABLE READ`의 일반 읽기 두 번은 100을, 다른 세션에서 커밋한 뒤의 잠금 읽기는 70을 반환했다.
- 별도 PostgreSQL DB에 `lab_ops`를 복원해 200,000행, 계정 상태, 인덱스 목록을 원본과 비교했고 음수 잔액이 제약조건에 의해 거부됨을 확인했다. 복원 스크립트는 실습 중 만든 복원 대상 DB를 종료 전에 정리한다.

## MongoDB, Redis, Celery

로컬 MongoDB와 실습 전용 Redis 브로커 주소를 지정한다. 예제의 작업은 임의로 생성된 키를 사용한다.

```bash
export LAB_MONGO_URI='mongodb://127.0.0.1:27017'
export LAB_REDIS_URL='redis://127.0.0.1:6379/0'
python document_and_queue.py
```

MongoDB 8.0.16에서 두 버전 조건 갱신 중 한 번만 반영됐고, Redis 8.12.0에서 TTL 만료, 연결이 끊긴 동안의 Pub/Sub 메시지 누락, Streams의 같은 엔트리 ID 재수신을 확인했다. Celery 5.6.3 워커에 같은 업무 키를 두 번 보냈을 때 결과 문서가 하나만 생겼다.

## pgvector

```bash
npm install @electric-sql/pglite@0.6.1 @electric-sql/pglite-pgvector@0.1.1
node pgvector.mjs
```

PGlite의 pgvector 0.8.7에서 테넌트 필터가 적용된 정확 검색의 반환 순서가 11, 12, 13이었다. 벡터 2,000개를 추가한 단일 질의에서 HNSW 인덱스를 사용했고, 정확 검색 대비 recall@10이 1.0이었다.

## 변경 로그, Parquet, 스냅샷 격리, 비율 지표

추가 실습은 각자 독립적으로 실행할 수 있다. 변경 로그는 Python 표준 라이브러리와 임시 SQLite 파일을 쓰고, 두 세션 격리 실습은 기본 연결 설정인 `LAB_PG_DSN`을 사용한다. 격리 실습은 이름을 임의로 만든 스키마만 사용하고 종료 전에 정리한다. Parquet 실습은 임시 디렉터리에 두 파일을 생성한다.

```bash
python cdc_replay.py
python -m pip install duckdb==1.4.4
python parquet_scan.py
python snapshot_isolation.py
python ratio_uncertainty.py
```

- [변경 데이터 캡처 글](https://jaerrylee.github.io/posts/cdc-and-replay/)에서 상태 갱신과 오프셋을 함께 롤백하고, 재실행 후 삭제된 주문이 옛 버전으로 다시 생성되지 않는 것을 확인했다.
- [Parquet 글](https://jaerrylee.github.io/posts/columnar-parquet-analytics/)에서 131,072행의 두 파일이 같은 집계를 반환했다. 날짜 통계가 필터와 겹친 로우 그룹은 날짜순 파일에서 1/16개, 날짜가 섞인 파일에서 16/16개였다.
- [쓰기 편향 글](https://jaerrylee.github.io/posts/snapshot-isolation-and-write-skew/)에서 PostgreSQL 18.7의 REPEATABLE READ는 당직자 0명을 남겼다. SERIALIZABLE에서는 한 세션이 `40001`로 실패했고 한 명이 남았다.
- [비율 지표 글](https://jaerrylee.github.io/posts/ratio-metrics-and-uncertainty/)에서 사용자 단위의 델타 방법과 부트스트랩 구간을 비교했다. 델타 방법의 표준오차는 0.81%p, 세션 독립을 가정한 값은 0.57%p였다.
