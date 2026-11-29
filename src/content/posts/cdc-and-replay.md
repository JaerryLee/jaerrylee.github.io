---
title: "변경 데이터 캡처와 로그 재처리 설계"
description: "Jay Kreps의 The Log에서 출발해 CDC 스냅샷, 파티션 오프셋, 재시도와 삭제 상태를 합성 주문으로 검증한다."
date: 2026-11-29
category: Backend
tags: ["CDC","Kafka","Debezium","Data Engineering"]
order: 19
---

같은 주문 변경이 두 번 들어오고, 소비자는 저장 도중 중단될 수 있다. 이때 분석용 테이블이 주문을 누락하지 않고 최종 상태를 복원하려면 **어느 변경까지 저장했는지**와 **그 주문의 최신 버전이 무엇인지**를 함께 관리해야 한다. Jay Kreps의 글 *The Log*는 변경을 순서대로 보관하고 필요한 테이블을 그 변경에서 재구성하는 관점을 설명한다. 주문 원장 하나를 복제하는 사례에 이 관점을 적용해 보자. [Jay Kreps, The Log](https://www.linkedin.com/blog/engineering/distributed-systems/log-what-every-software-engineer-should-know-about-real-time-datas-unifying)

## 스냅샷과 이후의 변경을 이어 붙인다

운영 DB의 현재 상태를 한 번 복사하면 그 시점의 주문을 얻는다. 복사가 진행되는 동안 새 주문과 취소도 발생한다. CDC(Change Data Capture)는 DB의 변경 기록에서 삽입·수정·삭제를 읽어 소비자가 받을 수 있는 형태로 전달한다. 최초 스냅샷과 변경 로그의 시작 위치를 맞추면 복사를 시작한 뒤의 변경도 따라갈 수 있다. Debezium의 PostgreSQL 커넥터는 초기 스냅샷 과정에서 원본 트랜잭션 로그 위치를 기록하고, 스냅샷 뒤 그 위치에서 변경을 읽는다. [Debezium PostgreSQL 커넥터](https://debezium.io/documentation/reference/stable/connectors/postgresql.html)

| 저장하는 위치 | 답하는 내용 |
| --- | --- |
| 원본 로그의 LSN | 커넥터가 원본 변경 기록의 어디까지 읽었는가 |
| Kafka 파티션과 오프셋 | 소비자가 해당 파티션의 어느 레코드를 처리했는가 |
| 주문 ID와 버전 | 그 주문에 대해 적용된 가장 최신 상태가 무엇인가 |

파티션 오프셋은 같은 파티션에서 비교할 수 있다. 서로 다른 파티션의 오프셋으로 두 주문 변경의 시간 순서를 판단할 수는 없다. 이 예제의 주문 버전은 원본에서 부여한 값이다. 실제 시스템에서 어떤 값을 버전으로 사용할지는 원본이 제공하는 순서 보장과 데이터 모델에 따라 정한다. [Apache Kafka의 전달과 소비자 오프셋](https://kafka.apache.org/43/design/design/)

## 테이블 갱신과 처리 위치를 함께 저장한다

실습 소비자는 주문의 현재 금액을 저장하는 테이블과 파티션별 마지막 오프셋 테이블을 사용한다. 레코드를 받으면 두 작업을 로컬 DB의 한 트랜잭션에 넣는다.

1. 오프셋이 이미 처리된 위치면 같은 레코드의 재실행을 건너뛴다.
2. 새 레코드의 주문 버전이 저장된 버전보다 높을 때 주문을 반영한다.
3. 해당 파티션의 처리 위치를 함께 저장한다. 더 오래된 버전의 레코드도 규칙에 따라 처리했으므로 오프셋은 이동한다.

전체 금액을 담은 레코드에 적용하는 갱신은 다음과 같다.

```sql
INSERT INTO order_state (order_id, version, amount)
VALUES (?, ?, ?)
ON CONFLICT (order_id) DO UPDATE
SET version = excluded.version, amount = excluded.amount
WHERE excluded.version > order_state.version;
```

로컬 DB가 결과와 위치를 커밋하기 전에 중단되면 두 변경 모두 롤백된다. 로컬 DB는 성공했지만 브로커가 확인을 받지 못하면 같은 레코드가 다시 올 수 있다. 재시작한 소비자가 로컬 체크포인트를 확인해 중복 반영을 피한다. 출력이 외부 API라면 별도의 요청 키나 결과 확인 경로가 필요하다. Kafka가 관리하는 트랜잭션 범위와 외부 저장소의 커밋 범위를 설계에 명시한다. [Apache Kafka의 전달 보장](https://kafka.apache.org/43/design/design/)

## 삭제 이후에 다시 들어온 옛 변경

| 순서 | 입력 | 확인한 결과 |
| --- | --- | --- |
| 1 | 주문 101의 버전 1, 금액 1,000 | 상태와 오프셋 20 저장 |
| 2 | 버전 2 갱신 직후 중단 | 재접속 뒤 상태는 버전 1, 오프셋도 20 |
| 3 | 버전 2 재실행 후 같은 레코드 재전달 | 값은 1,200이고 중복 적용 없음 |
| 4 | 버전 3 삭제 뒤 새 오프셋으로 버전 2 재도착 | 버전 3 삭제 상태 유지 |

삭제한 주문은 금액을 비우고 버전 3을 남겼다. 오래된 버전 2가 새 오프셋으로 와도 삭제된 주문을 다시 만들 수 없다. 이 표의 삭제 상태는 소비자 테이블이 보존하는 표시다. Debezium의 삭제 이벤트와 Kafka 토픽 압축에 쓰이는 null 값의 tombstone은 브로커에 남는 별도의 레코드 의미를 갖는다. [Debezium의 삭제 이벤트](https://debezium.io/documentation/reference/stable/connectors/postgresql.html#postgresql-delete-events)

SQLite 실습에서 재접속 전후의 상태와 오프셋을 대조했다. 재실행이 끝났을 때 남은 주문 금액은 2,500원이었다. 예제는 파티션에서 순서대로 받은 전체 상태를 적용한다. 증가량만 담긴 이벤트라면 변경의 순서와 멱등 키를 별도로 관리해야 하고, 로그 보존 기간을 넘긴 소비자는 새 스냅샷부터 복원해야 할 수 있다.

[재처리 실습 코드](/lab/data-systems/cdc_replay.py) · [백업·복제와 DB 이관](/posts/database-backups-replication-and-recovery/) · [이벤트 로그의 품질 검증](/posts/event-data-quality/)
