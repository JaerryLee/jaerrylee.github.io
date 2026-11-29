---
title: "스냅샷 격리에서 쓰기 편향이 생기는 이유"
description: "SQL 격리 수준의 고전 논문을 읽고 PostgreSQL에서 쓰기 편향과 직렬화 실패 후 재시도를 재현한다."
date: 2026-11-29
category: Backend
tags: ["PostgreSQL","Snapshot Isolation","Serializable","Transactions"]
order: 21
---

당직 운영자는 항상 한 명 이상 남아 있어야 한다. 두 운영자가 동시에 근무 종료를 요청했다. 각각은 다른 사람이 남아 있다는 값을 읽고 자신만 근무를 종료했다. 두 요청이 서로 다른 행을 수정하므로 같은 행을 덮어쓰는 경합은 없었다. 데이터베이스의 격리 동작에 따라 최종 당직자가 0명이 될 수 있다.

## 같은 스냅샷에서 내린 두 결정

스냅샷 격리에서는 트랜잭션이 일관된 버전의 데이터를 읽는다. 다른 트랜잭션이 작업 중인 동안 현재 읽는 값이 바뀌지 않더라도, 여러 트랜잭션의 결과를 순차 실행으로 설명할 수 있어야 한다는 직렬 가능성은 별도의 조건이다. Berenson 등의 1995년 논문은 전통적인 dirty read, non-repeatable read, phantom 분류로 드러내기 어려운 동시성 이상을 분석했다. 서로 연관된 데이터를 읽고 각각 다른 데이터를 수정하면서 공통 제약을 깨는 사례를 **쓰기 편향(write skew)**이라고 설명한다. [A Critique of ANSI SQL Isolation Levels](https://arxiv.org/abs/cs/0701157)

당직 테이블의 각 행에는 운영자와 근무 여부가 있다. 트랜잭션은 먼저 근무 중인 사람의 수를 읽고, 2명 이상일 때 자기 행을 변경한다. 실습에서는 두 세션이 먼저 조회하도록 순서를 맞췄다.

| 단계 | 세션 A | 세션 B |
| --- | --- | --- |
| 1 | 당직자 2명 조회 | 당직자 2명 조회 |
| 2 | 운영자 1을 근무 종료로 변경 | 운영자 2를 근무 종료로 변경 |
| 3 | 커밋 | 커밋 또는 직렬화 실패 |

A가 먼저 끝난 다음 B를 시작하는 순서라면 B는 1명을 읽고 종료를 거절해야 한다. 반대로 B가 먼저 끝나도 A가 거절해야 한다. 둘 다 종료된 결과를 어느 순차 실행으로도 설명할 수 없다.

## PostgreSQL 18에서의 실행 결과

| 격리 수준 | 두 세션의 결과 | 마지막 당직 인원 |
| --- | --- | ---: |
| `REPEATABLE READ` | 두 트랜잭션 모두 커밋 | 0명 |
| `SERIALIZABLE` | 하나 커밋, 하나 `40001` | 1명 |

PostgreSQL의 `REPEATABLE READ`는 스냅샷 격리 방식으로 동작한다. `SERIALIZABLE`에서는 SSI(Serializable Snapshot Isolation)가 읽기와 쓰기의 의존성을 추적한다. 이 사례에서는 A가 읽어 둔 행을 B가 바꾸고, B가 읽어 둔 행을 A가 바꾼다. 결과에서 직렬화 실패가 발생한 세션은 전체 트랜잭션을 다시 시작해야 한다. 실패 위치는 스케줄에 따라 달라질 수 있다. [PostgreSQL의 격리 수준](https://www.postgresql.org/docs/18/transaction-iso.html) · [Ports와 Grittner의 SSI 논문](https://arxiv.org/abs/1208.4179)

## 업무 규칙을 지킬 구현을 고른다

실패한 요청을 새로운 트랜잭션에서 처음부터 재시도하면 이제 당직 인원이 1명으로 보인다. 애플리케이션은 그 값을 다시 확인하고 근무 종료를 거절할 수 있다. 쓰기만 재실행하면 과거의 판단을 그대로 적용하는 셈이다. 이메일처럼 외부에 효과를 내는 작업에는 별도의 멱등 키나 커밋 이후 실행 경로를 둔다. [PostgreSQL 직렬화 오류 처리](https://www.postgresql.org/docs/18/mvcc-serialization-failure-handling.html)

격리 수준을 높이는 방법 외에도, 업무 그룹을 대표하는 한 행을 잠그고 그 뒤 인원을 읽게 하거나 공통 제약을 한 레코드의 조건부 갱신으로 표현할 수 있다. 잠금을 사용할 때는 모든 변경 경로가 같은 규칙을 따르는지, 잠금 이후 읽기가 어떤 스냅샷을 쓰는지 확인한다. 실습의 목표는 격리 수준 이름을 외우는 것보다 **읽은 값이 어느 결정에 쓰였고, 두 결정이 함께 적용되면 어떤 불변식이 깨지는지**를 재현하는 데 있다.

[PostgreSQL에서 실행한 두 세션 실습](/lab/data-systems/snapshot_isolation.py) · [PostgreSQL·MySQL 트랜잭션 기초](/posts/postgresql-mysql-transactions/)
