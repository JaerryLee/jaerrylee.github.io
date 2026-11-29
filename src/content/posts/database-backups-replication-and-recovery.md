---
title: "데이터베이스 백업과 복제에서 복구 범위를 확인하는 법"
description: "WAL·binlog, 백업과 시점 복구, 장애 전환과 이관을 연결하고 별도 DB 복원을 검증한다."
date: 2026-11-29
category: Backend
tags: ["PostgreSQL","MySQL","Backup","Replication","PITR"]
order: 15
---

서버가 멈췄을 때와 잘못된 삭제가 커밋됐을 때는 필요한 복구 지점이 다르다. 서버 장애에서는 가능한 한 최신 상태로 서비스를 이어가고 싶다. 삭제를 되돌릴 때는 삭제 전 상태가 필요하다. 복제, 백업, 로그 보관은 이 두 상황에서 서로 다른 역할을 맡는다.

## 변경 로그와 커밋 이후의 복구

데이터 페이지를 수정하면서 시스템은 변경을 나타내는 로그도 기록한다. PostgreSQL의 WAL은 로그를 먼저 영속화하는 규칙과 장애 이후 재생을 제공한다. 체크포인트는 복구 시작 범위와 저장장치에 기록할 페이지의 양에 영향을 준다. InnoDB의 redo 로그는 장애 이후 페이지를 복구하는 데 사용되고, undo는 롤백과 이전 버전 조회에 쓰인다. MySQL의 binlog는 변경 전파와 로그 보관 범위 안의 시점 복구에 사용한다. [PostgreSQL WAL](https://www.postgresql.org/docs/18/wal-intro.html) · [InnoDB redo](https://dev.mysql.com/doc/refman/8.4/en/innodb-redo-log.html) · [MySQL binlog](https://dev.mysql.com/doc/refman/8.4/en/binary-log.html)

## 논리 백업을 별도 DB에 복원한다

논리 백업은 테이블 정의와 행처럼 SQL이 이해하는 객체를 내보낸다. 물리 백업은 데이터 파일을 기반으로 한다. PostgreSQL의 시점 복구(PITR)는 기준 물리 백업과 목표 시점까지 이어지는 WAL이 필요하다. 복구 가능 범위는 기준 백업, 로그의 연속성과 보관 정책으로 결정된다. [pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html) · [PostgreSQL 시점 복구](https://www.postgresql.org/docs/18/continuous-archiving.html)

실습에서는 `pg_dump`의 커스텀 아카이브를 만든 뒤 `pg_restore`로 새 PostgreSQL DB에 복원했다. 다음 세 가지를 원본과 비교했다.

- 계정 ID와 잔액, 버전이 두 계정에서 일치했다.
- 읽기 실습 테이블은 200,000행이고, ID 범위는 1~200,000, 테넌트 ID의 합계는 29,890,200으로 일치했다.
- 기본키와 복합 인덱스가 복원됐다. 새 DB에 음수 잔액을 넣는 시도를 `CHECK` 제약이 거부했다.

운영 백업은 역할과 권한, 확장, 데이터베이스 전체 설정처럼 복원 범위에 들어가는 객체를 확인한다. 서비스 복구 확인에는 애플리케이션의 주요 읽기·쓰기도 포함할 수 있다.

## 복제 지연과 장애 전환의 판단

비동기 복제에서는 원본에서 커밋된 변경이 복제본에 도착하고 적용될 때까지 차이가 있다. 보낸 위치, 받은 위치, 적용한 위치를 나눠 확인하면 지연이 어디에서 생겼는지 살필 수 있다. 동기 복제는 설정한 응답 수준에 따라 커밋 지연과 장애 시 손실 범위가 달라진다. 쓰기를 이어갈 노드를 승격할 때는 이전 primary의 쓰기를 차단한 후 새 위치로 연결을 옮기고, 최신 읽기와 새 쓰기를 확인한다. [PostgreSQL standby 운영](https://www.postgresql.org/docs/18/warm-standby.html)

RPO는 어느 시점까지 데이터를 되살려야 하는지에 대한 목표다. RTO는 서비스를 복구할 때까지의 목표 시간이다. 잘못된 삭제가 복제본에도 반영됐으면 삭제 직전의 시점 복구가 필요할 수 있다. 별도 DB에서 복원한 뒤 필요한 데이터를 검증하면 그 이후에 발생한 정상 쓰기를 유지하는 병합 방법도 검토할 수 있다. [MySQL 바이너리 로그 기반 복구](https://dev.mysql.com/doc/refman/8.4/en/point-in-time-recovery.html)

## 이관의 전환 지점을 기록한다

온라인 이관에서는 초기 복사 스냅샷의 위치와 변경 데이터 캡처(CDC)의 시작 위치를 맞춘다. 대상에서는 변경분을 따라잡았는지 보고, 키·제약·타입·권한과 업무 단위의 합계를 확인한다. 쓰기를 잠시 멈추는 방식이라면 멈춘 시점의 로그 위치와 대상 적용 위치를 확인한 뒤 트래픽을 옮긴다. 다시 원본으로 돌아갈 계획에는 새 대상에서 생성된 변경분을 어떻게 처리할지도 포함한다. [PostgreSQL 논리 복제](https://www.postgresql.org/docs/18/logical-replication.html)

실습의 실행 결과는 별도 DB의 논리 복원이다. 물리 백업, 복제 승격, 이관은 운영 원리와 검증 기준을 본문에 담았다. [백업 복원 스크립트](/lab/data-systems/backup_restore.py) · [실행 환경과 순서](/lab/data-systems/README.md)

스냅샷 이후의 변경을 소비하는 쪽에서는 처리 위치와 대상 테이블을 함께 복구해야 한다. 주문 변경을 재전달하는 경우까지 재현했다. [변경 데이터 캡처와 로그 재처리](/posts/cdc-and-replay/)
