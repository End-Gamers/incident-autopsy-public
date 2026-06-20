# 사내 거래코드 정의서

## 거래코드 규칙

```
도메인약어(4) + 거래특성(2) + 일련번호(4)   →   총 10자리
```

### 도메인약어

| 약어 | 대상 도메인 |
|------|------------|
| CUST | 고객 (PartyDirectory, CustomerRelationship, PartyDataManagement) |
| PDIR | 상품 (ProductDirectory) |
| ACCT | 계좌 (CurrentAccount, SavingsAccount) |
| SETL | 결제/원장 (PaymentExecution, PositionKeeping) |
| NOTI | 고객 알림 (CustomerNotification) |

### 거래특성

| 코드 | 의미 |
|------|------|
| 01 | 등록 |
| 02 | 변경 |
| 03 | 삭제 |
| 04 | 조회 |

---

## core-app (:8080)

### 고객 도메인 (CUST)

| 거래코드 | HTTP | 엔드포인트 | 기능 |
|---------|------|-----------|------|
| CUST010001 | POST | /PartyReferenceDataDirectory/Register | Party 등록 |
| CUST010002 | POST | /CustomerRelationship/Initiate | Party → 고객 전환 등록 |
| CUST020001 | PUT  | /CustomerRelationship/Update | 고객 등급/상태 변경 |
| CUST020002 | PUT  | /PartyDataManagement/Update | Party 상세정보 등록/수정 |
| CUST040001 | GET  | /CustomerRelationship/Retrieve | 고객 단건 조회 |
| CUST040002 | GET  | /CustomerRelationship/RetrieveAll | 고객 목록 조회 |
| CUST040003 | GET  | /PartyReferenceDataDirectory/Retrieve | Party 단건 조회 |
| CUST040004 | GET  | /PartyReferenceDataDirectory/RetrieveAll | Party 목록 조회 |
| CUST040005 | GET  | /PartyDataManagement/Retrieve | Party 상세정보 조회 |

### 상품 도메인 (PDIR)

| 거래코드 | HTTP | 엔드포인트 | 기능 |
|---------|------|-----------|------|
| PDIR010001 | POST | /ProductDirectory/Register | 상품 등록 |
| PDIR040001 | GET  | /ProductDirectory/Retrieve | 상품 조회 |

### 계좌 도메인 (ACCT)

| 거래코드 | HTTP | 엔드포인트 | 기능 |
|---------|------|-----------|------|
| ACCT010001 | POST | /CurrentAccount/Initiate | 입출금 계좌 개설 |
| ACCT010002 | POST | /CurrentAccount/Deposit/Record | 입금 기록 |
| ACCT010003 | POST | /CurrentAccount/Payment/Execute | 지급 실행 |
| ACCT010004 | POST | /SavingsAccount/Initiate | 적금 계좌 개설 |
| ACCT010005 | POST | /SavingsAccount/Deposit/Execute | 적금 납입 실행 |
| ACCT020001 | PUT  | /CurrentAccount/Update | 계좌 정보 변경 |
| ACCT040001 | GET  | /CurrentAccount/Retrieve | 입출금 계좌 조회 |
| ACCT040002 | GET  | /CurrentAccount/RetrieveAll | 입출금 계좌 목록 조회 |
| ACCT040003 | GET  | /SavingsAccount/Retrieve | 적금 계좌 조회 |

---

## core-customer-notification (:8083)

### 통지 도메인 (NOTI)

| 거래코드 | HTTP | 엔드포인트 | 기능 |
|---------|------|-----------|------|
| NOTI010001 | POST | /CustomerNotification/Initiate | 고객 알림 발송 |
| NOTI040001 | GET  | /CustomerNotification/Retrieve | 알림 단건 조회 |

---

## core-payment-execution (:8082)

### 결제/원장 도메인 (SETL)

| 거래코드 | HTTP | 엔드포인트 | 기능 |
|---------|------|-----------|------|
| SETL010001 | POST | /PaymentExecution/Execute | Debit·Credit 원자적 실행 |

---

## core-position-keeping (:8081)

### 결제/원장 도메인 (SETL)

| 거래코드 | HTTP | 엔드포인트 | 기능 |
|---------|------|-----------|------|
| SETL010002 | POST | /PositionKeeping/Initiate | 포지션 원장 개설 |
| SETL010003 | POST | /PositionKeeping/TransactionRecord/Record | 거래 기록 및 잔액 갱신 |
| SETL020001 | PUT  | /PositionKeeping/Update | 포지션 정보 변경 |
| SETL040001 | GET  | /PositionKeeping/Retrieve | 포지션 원장 조회 |
