---
title: "PostgreSQL과 MySQL의 트랜잭션과 동시성"
description: "두 세션의 실행 순서로 MVCC, 스냅샷, 락 대기, 버전 조건 갱신과 안전한 재시도를 살펴본다."
date: 2026-11-29
category: Backend
tags: ["PostgreSQL","MySQL","MVCC","Transactions"]
order: 13
---

잔액이 100원인 행에서 동시에 30원을 차감하는 요청 두 건이 생겼다. 두 요청이 각각 100을 읽고 70을 써 버리면 차감 한 건이 사라진다. 이 문제는 SQL 문법보다 먼저 **어떤 읽기와 쓰기를 하나의 작업으로 묶고, 동시 실행이 업무 규칙을 어떻게 지킬지**를 정해야 해결할 수 있다.

## ACID와 업무 불변식

원자성은 트랜잭션 안 작업이 함께 성공하거나 롤백하는 성질이다. 일관성은 트랜잭션이 제약을 지키는 상태에서 다른 유효한 상태로 바뀌도록 설계하는 것이다. 격리는 동시에 실행되는 작업이 서로를 어떻게 볼지를 정하고, 내구성은 성공으로 확정된 변경의 유지 조건을 다룬다. 잔액이 음수일 수 없다는 규칙은 `CHECK`와 쓰기 조건으로 표현할 수 있다. 외부 결제나 메시지 전송은 관계형 트랜잭션에 포함되는 자원과 별도의 완료 조건을 갖는다.

## PostgreSQL의 읽기와 행 잠금

PostgreSQL의 기본 `READ COMMITTED`에서는 일반 조회가 명령을 시작할 때 커밋된 스냅샷을 사용한다. 실습의 작성 세션 A는 잔액을 70으로 바꾸고 커밋을 보류한다. 관측 세션 B는 일반 조회에서 100을 읽는다. B에서 같은 행을 `FOR UPDATE NOWAIT`로 잠그려 하면 `55P03`으로 실패한다. A가 커밋하면 B의 다음 일반 조회는 70을 읽는다. [PostgreSQL 트랜잭션 격리](https://www.postgresql.org/docs/18/transaction-iso.html) · [PostgreSQL 명시적 잠금](https://www.postgresql.org/docs/18/explicit-locking.html)

| 순서 | 세션 A | 세션 B에서 확인한 값 |
| --- | --- | --- |
| 1 | 100 → 70, 커밋 보류 | 일반 조회 100 |
| 2 | 갱신을 계속 보유 | 잠금 조회 `NOWAIT` 실패 |
| 3 | 커밋 | 새 일반 조회 70 |
| 4 | 버전이 0에서 1로 증가한 상태 | 이전 버전 0을 조건으로 갱신한 행 0건 |

버전 조건 갱신은 오래된 입력을 감지한다. 재고를 단순 차감하는 경우에는 `UPDATE stock SET qty = qty - 1 WHERE id = ? AND qty > 0` 같은 조건부 연산을 적용할 수 있다. 이 식의 `?`는 클라이언트 바인딩 자리 표시다. 영향을 받은 행 수를 확인하고 품절이나 버전 불일치를 호출자에게 전달한다.

## MySQL InnoDB에서 스냅샷과 잠금 읽기

MySQL 8.4 InnoDB에서 `REPEATABLE READ`로 설정한 세션은 첫 일반 읽기로 얻은 스냅샷에서 100을 읽는다. 다른 세션이 70을 커밋해도 같은 트랜잭션의 두 번째 일반 읽기는 100을 반환했다. 같은 트랜잭션에서 `SELECT … FOR UPDATE`로 현재 값을 잠금 읽기하자 70을 읽었다. 격리 수준과 함께 읽기 종류를 확인해야 같은 DB에서도 결과를 설명할 수 있다. [MySQL InnoDB 격리 수준](https://dev.mysql.com/doc/refman/8.4/en/innodb-transaction-isolation-levels.html)

동시성 이상에는 커밋되지 않은 값을 읽는 dirty read, 같은 조회의 값이 바뀌는 non-repeatable read, 범위 내 행이 추가·삭제되는 phantom, 갱신이 사라지는 lost update가 있다. 두 트랜잭션이 각각 다른 행을 수정하면서 공통 업무 제약을 깨는 write skew도 있다. 여러 행의 불변식은 해당 행을 일정한 순서로 잠그거나 격리 수준 및 제약을 함께 설계한다.

## 경합과 재시도의 범위

세션 A가 세션 B를 기다리고 B도 A를 기다리면 대기 그래프에 순환이 생긴다. DB는 데드락에서 한 트랜잭션을 중단할 수 있다. 여러 행을 항상 같은 순서로 잠그면 순환을 줄일 수 있다. 재시도가 필요한 경우 먼저 실패한 트랜잭션을 롤백하고, 최신 상태를 다시 읽는 지점부터 시작한다. 이미 외부 API를 호출한 작업에는 같은 업무 요청을 식별할 키와 결과 확인 방법이 필요하다.

실습은 PostgreSQL 18.7과 MySQL 8.4.9에서 위 상태를 확인했다. [두 세션 실습 코드](/lab/data-systems/database_ops.py) · [인덱스와 실행 계획](/posts/indexes-and-query-plans/) · [문서의 버전 조건 갱신](/posts/mongodb-document-concurrency/)

서로 다른 두 행을 수정하는 트랜잭션이 같은 업무 규칙을 어기는 경우도 있다. PostgreSQL에서 두 격리 수준으로 같은 순서를 실행했다. [스냅샷 격리와 쓰기 편향](/posts/snapshot-isolation-and-write-skew/)
