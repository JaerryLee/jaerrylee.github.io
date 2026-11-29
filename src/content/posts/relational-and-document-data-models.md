---
title: "관계형 DB와 비관계형 DB의 데이터 모델"
description: "주문 데이터를 테이블과 문서로 나누어 보며 키, 함수 종속, 정규화와 저장소 선택의 기준을 설명한다."
date: 2026-11-29
category: Backend
tags: ["Database","Relational Model","PostgreSQL","MongoDB"]
order: 1
---

주문 번호로 주문을 조회하고, 상품별 판매 수량을 집계하고, 결제 재시도로 같은 주문이 두 번 생성되는 것을 막아야 한다. 세 작업은 같은 데이터를 읽지만 지켜야 할 규칙과 효율적인 접근 방식이 다르다. 어떤 저장소를 고를지는 데이터가 어떤 구조인지와 함께 **무엇을 한 번에 조회하고 변경하며 어떤 규칙을 저장소가 검사할지**에 달려 있다.

## 테이블의 한 행이 나타내는 사실

관계 모델에서 스키마는 속성과 각 속성의 값 영역을 정하고, 튜플은 그 속성들의 값을 묶는다. 관계는 그런 튜플의 집합이다. SQL 테이블은 관계를 실용적으로 구현하는 수단으로, 쿼리 결과에는 같은 값의 행이 여러 번 나타날 수 있고 `NULL`도 표현한다. 출력 순서를 지정할 때는 `ORDER BY`를 둔다. 이 차이를 알아야 조인 뒤 집계할 행이 얼마나 늘어날지 설명할 수 있다. [Codd의 관계형 모델 논문](https://research.ibm.com/publications/a-relational-model-of-data-for-large-shared-data-banks) · [PostgreSQL SELECT의 처리와 호환성](https://www.postgresql.org/docs/18/sql-select.html)

주문 한 건과 주문 항목 한 줄은 별개의 사실이다. `orders`의 한 행은 고객의 주문 하나, `order_items`의 한 행은 주문 안의 항목 하나다. 주문과 항목은 1:N이다. 상품과 주문의 N:M 관계는 항목 테이블로 표현한다. 동일 상품이 옵션이나 할인 조건에 따라 한 주문에 여러 번 등장할 수 있다면 주문 ID와 상품 ID의 조합만으로는 항목을 식별하기 어렵다.

```sql
CREATE TABLE orders (
    order_id BIGINT PRIMARY KEY,
    payment_reference VARCHAR(100) NOT NULL UNIQUE
);

CREATE TABLE order_items (
    order_id BIGINT NOT NULL REFERENCES orders(order_id),
    line_no INTEGER NOT NULL,
    product_id BIGINT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    unit_price DECIMAL(12, 0) NOT NULL CHECK (unit_price >= 0),
    PRIMARY KEY (order_id, line_no)
);
```

슈퍼키는 행을 유일하게 식별하는 속성 집합이고, 후보키는 속성을 하나라도 빼면 유일성을 잃는 슈퍼키다. 그중 하나를 기본키로 지정한다. 위 주문의 내부 ID와 결제 참조는 각각 후보키가 될 수 있다. 내부 ID가 서로 달라도 결제 참조가 같다면 한 번만 받아야 한다는 업무 규칙은 두 번째 유일성 제약으로 표현한다. 외래키는 연결할 주문의 존재를 확인한다. [PostgreSQL 제약조건](https://www.postgresql.org/docs/18/ddl-constraints.html)

## 함수 종속과 정규화

`(order_id, line_no) → qty`는 주문과 줄 번호를 알면 그 줄의 수량이 결정된다는 뜻이다. 한 테이블에 고객의 현재 표시 이름까지 반복해서 저장하면 `order_id → customer_id → display_name` 같은 종속이 섞인다. 고객 이름을 수정할 때 여러 항목 행을 수정해야 하고, 고객의 첫 주문이 생기기 전에는 그 이름을 저장할 자리가 없다.

1NF에서는 각 속성에 그 도메인의 값 하나가 들어간다. 2NF는 비키 속성이 복합 후보키의 일부에만 의존하는 부분 종속을 제거한다. 3NF에서는 비자명 종속 `X → A`에 대해 X가 슈퍼키이거나 A가 어떤 후보키의 구성 속성이어야 한다. BCNF에서는 모든 비자명 함수 종속의 결정자가 슈퍼키여야 한다. 분해를 검토할 때는 테이블을 다시 조인하면 원래의 사실을 복구하는 **무손실 조인**과, 각 조각의 제약만으로 원래 종속을 검사할 수 있는 **종속성 보존**을 따로 확인한다. [Bernstein의 3NF 합성 논문](https://doi.org/10.1145/320493.320489)

주문 당시의 상품 가격은 항목에 보존할 사실이다. 현재 상품 가격이 바뀌어도 이미 주문한 항목의 계약 금액은 유지된다. 두 값을 저장하는 결정을 하려면 중복 여부와 함께 두 값이 각각 어느 시점의 사실인지 적어야 한다.

## 같은 주문을 문서로 저장하기

주문 상세를 열 때 항목 전체를 항상 함께 읽고 항목 수의 상한도 작다면, MongoDB에서는 주문 문서의 배열로 항목을 저장할 수 있다. 한 문서 안에서 주문 상태와 항목을 함께 갱신할 수 있다. 상품별 판매량을 전체 주문에서 조회하거나 항목이 독립적으로 자주 갱신된다면 배열의 크기와 인덱스, 여러 문서에 걸치는 갱신 범위를 따져야 한다. [MongoDB 문서 모델과 원자성](https://www.mongodb.com/docs/manual/core/write-operations-atomicity/)

| 저장 방식 | 자주 함께 읽는 단위 | 확인할 비용 |
| --- | --- | --- |
| 관계형 테이블 | 키로 연결한 주문과 항목 | 조인의 행 수와 제약조건이 적용되는 범위 |
| 문서 | 한 주문과 그 주문의 제한된 항목 배열 | 문서 크기, 공통 속성의 수정 전파 |
| 키-값 | 키로 조회하는 주문 화면 캐시 | 만료, 갱신 시 무효화, 원본과의 시간차 |
| 분석용 팩트와 차원 | 주문 항목을 상품·날짜·고객으로 묶은 집계 | 집계 단위, 차원 변경의 반영 시점 |

운영 모델의 무결성을 유지하면서 분석용 모델을 별도로 만들 수도 있다. 예를 들어 주문 처리 DB에서는 중복 결제를 막는 제약을 유지하고, 분석에서는 결제 건과 환불 건을 정해진 날짜 규칙에 따라 같은 매출 지표로 조합한다. [Microsoft의 팩트·차원 모델링](https://learn.microsoft.com/en-us/fabric/data-warehouse/dimensional-modeling-overview)

## 합성 데이터로 확인하기

실습의 관계형 모델은 중복 삽입을 거부한다. 문서 모델은 주문과 항목을 한 번에 읽고, 동일 버전의 동시 수정 중 한 건만 성공하도록 조건을 둔다. 이 세 가지 결과를 확인하면 키·문서 경계·갱신 규칙을 서로 연결해 볼 수 있다. [재현 실습 안내](/lab/data-systems/README.md) · [MongoDB의 동시 편집 설계](/posts/mongodb-document-concurrency/) · [SQL 계산 결과 검산](/posts/sql-and-sql-server/)
