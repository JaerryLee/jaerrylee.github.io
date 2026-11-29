---
title: "Redis와 Celery에서 캐시·메시지·작업 상태를 다루는 법"
description: "TTL과 캐시 무효화, Pub/Sub·Streams의 전달 방식과 Celery 재시도를 재현하고 중복 반영을 제어한다."
date: 2026-11-29
category: Backend
tags: ["Redis","Celery","Cache","Idempotency"]
order: 17
---

생성 작업의 상태가 완료됐다는 사실과, 브라우저가 완료 알림을 받았다는 사실은 서로 다른 시점에 일어난다. 워커의 결과를 영속 저장소에 기록한 뒤 알림을 보내면 사용자는 재접속할 때 저장된 상태를 읽을 수 있다. 큐, 캐시, 알림에 쓰는 Redis 기능은 용도에 따라 보관 기간과 전달 방식이 달라진다.

## 캐시 미스와 만료

캐시 어사이드에서는 조회 시 Redis를 먼저 확인한다. 키가 없으면 기준 저장소를 조회한 뒤 TTL을 붙여 채운다. 원본을 갱신하는 경로에서는 커밋 뒤 캐시를 지우거나 새 버전으로 갱신한다. 원본 갱신 전의 값을 읽은 요청이 나중에 캐시를 채우는 경쟁이 생길 수 있다. 짧은 TTL, 버전 기반 키, 쓰기 이후 무효화 이벤트처럼 원하는 최신성에 맞는 방법을 고른다. 조회가 몰리는 키가 만료될 때에는 DB로 동시 요청이 집중되는 현상도 고려한다. [Redis cache-aside](https://redis.io/docs/latest/develop/use-cases/cache-aside/)

캐시와 브로커에 같은 Redis를 쓰는 상황이라면 메모리 한도, 퇴거 정책, 재시작 시 유지 범위를 확인한다. RDB는 시점 스냅샷을, AOF는 재생할 변경 기록을 제공한다. AOF의 동기화 정책과 복제 설정에 따라 장애에서 지킬 수 있는 상태와 비용이 달라진다. [Redis 영속성](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)

## Pub/Sub과 Streams의 전달 차이

| 용도 | 동작 | 이 실습에서 본 결과 |
| --- | --- | --- |
| Pub/Sub | 구독 중인 클라이언트에게 이벤트 전달 | 연결이 끊긴 동안 보낸 메시지는 재구독 뒤에도 들어오지 않았다. |
| Streams | 엔트리 ID와 소비자 그룹의 처리 상태를 사용 | 워커 A가 완료 확인을 남기지 않은 엔트리를 워커 B가 같은 ID로 가져왔다. |
| Celery | 브로커에서 작업을 받고 설정에 따라 확인·재전달 | 업무 키가 같은 작업을 두 번 보냈고 결과 문서는 한 번만 생성됐다. |

Streams에서는 엔트리와 pending 상태, 확인(ACK)의 의미를 정하고 보존·삭제 정책을 설정한다. Pub/Sub은 빠른 상태 알림에 쓸 수 있다. 재접속 이후의 상태는 기준 저장소나 재생할 수 있는 이벤트 기록에서 다시 읽는다. [Redis Pub/Sub](https://redis.io/docs/latest/develop/pubsub/) · [Redis Streams](https://redis.io/docs/latest/develop/data-types/stream/)

## 워커는 같은 요청을 다시 받을 수 있다

Celery의 `acks_late`와 Redis 브로커의 가시성 타임아웃은 작업 확인 시점과 재전달에 영향을 준다. 오래 걸리는 작업을 설계할 때 이 값과 실제 수행 시간을 함께 확인한다. 워커가 처리 결과를 저장했지만 메시지 확인 전에 종료되면 작업을 다시 받을 수 있으므로, 같은 업무를 구별하는 키를 결과 저장 경로에 둔다. [Celery의 Redis 브로커 동작](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html)

```python
result = jobs.update_one(
    {"_id": job_id},
    {"$setOnInsert": {"state": "done"}},
    upsert=True,
)
```

실습은 같은 `job_id`를 두 번 보내고, 저장소에 결과가 한 번만 생성되는 것을 확인한다. 외부 API에 비용이 드는 작업을 보낼 때도 동일한 업무 키나 상대 시스템의 요청 식별자로 상태를 확인할 수 있어야 한다. DB 변경과 이벤트 발행 사이의 유실을 줄이려면, DB 트랜잭션에서 발행할 이벤트를 outbox에 함께 적고 별도 작업이 반복 처리하도록 설계할 수 있다.

VAETKI에서는 Redis·Celery로 오래 걸리는 이미지 처리를 요청 경로에서 분리했다. 공개 실습은 합성 작업에서 Redis와 Celery의 전달 동작을 재현한다. [공개 실습 코드](/lab/data-systems/document_and_queue.py) · [VAETKI 백엔드 기록](/posts/vaetki-banner-backend/) · [MongoDB 동시 편집](/posts/mongodb-document-concurrency/)
