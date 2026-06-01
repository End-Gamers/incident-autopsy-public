# v3 아키텍처 설계

작성일: 2026-05-18  
최종 수정: 2026-05-18  
예산: 월 $185 (약 250,000 KRW)

---

## 인프라 구성도

```mermaid
graph TB
    subgraph Client["클라이언트"]
        Browser["🖥️ 브라우저"]
    end

    subgraph EC2["AWS EC2 t4g.small (12h/day 스케줄)"]
        Nginx["Nginx\n리버스 프록시"]
        FastAPI["FastAPI\n(uvicorn)"]
        Celery["Celery Worker\n비동기 AI 분석"]
        SQLite["SQLite\n메타데이터 인덱스"]
        WebSocket["WebSocket\n실시간 진행상황"]

        Nginx --> FastAPI
        FastAPI --> Celery
        FastAPI --> SQLite
        FastAPI --> WebSocket
    end

    subgraph AWS["AWS 서비스"]
        S3["S3\nlogs / analysis / reports\n/ knowledge-base"]
        Bedrock["AWS Bedrock\nClaude 4.6 Sonnet\n핵심 정밀 분석"]
        CloudWatch["CloudWatch\n에러 로그·예산 알림"]
        SNS["SNS\nEC2 야간 자동 기동 트리거"]
        SecretsManager["Secrets Manager\nAPI 키 안전 관리"]
        CloudFront["CloudFront\n정적 파일 CDN + HTTPS"]
    end

    subgraph External["외부 서비스"]
        Groq["Groq API Free\nLlama 3.3-70b\n전처리·분류·요약"]
        Slack["Slack Webhook\n알림"]
        Jira["Jira REST API\n티켓 생성"]
        GitHub["GitHub Actions\n자동 배포"]
    end

    Browser -->|HTTPS| CloudFront
    CloudFront --> Nginx
    Celery -->|로그·보고서 저장| S3
    Celery -->|정밀 분석| Bedrock
    Celery -->|전처리| Groq
    Celery -->|담당자 알림| Slack
    FastAPI -->|승인 후 등록| Jira
    FastAPI -->|API 키 조회| SecretsManager
    EC2 -->|메트릭·로그| CloudWatch
    CloudWatch -->|장애 감지| SNS
    SNS -->|야간 장애 시 기동| EC2
    GitHub -->|코드 푸시 → SSH 배포| EC2
```

---

## AI 라우팅 플로우

```mermaid
flowchart TD
    Upload["📁 로그 업로드"]
    S3Store["S3 저장"]
    Queue["Celery 작업 큐 등록"]
    WS1["WebSocket: 분석 시작"]

    GroqPre["🟢 Groq 1차 전처리\n로그 분류·에러 라인 추출\n장애 시간대 특정"]
    WS2["WebSocket: 에러 패턴 추출 완료"]

    BedrockAnalysis["🔵 Bedrock Claude 2차 정밀 분석\n근본 원인 추론\n영향도 분석\nDB 조회 쿼리 가이드 생성\n유사 사례 RAG 매칭"]
    WS3["WebSocket: AI 분석 완료"]
    SlackNotify["Slack 담당자 알림"]

    ReportGen["보고서 초안 생성"]
    S3Report["S3 저장"]
    WS4["WebSocket: 보고서 준비됨"]

    RCAReview["RCA 담당자 검토·수정"]
    Approve["최종 승인"]
    Jira["Jira 자동 등록"]
    KBStore["S3 knowledge-base 저장\n(RAG 축적)"]

    Upload --> S3Store --> Queue --> WS1
    WS1 --> GroqPre --> WS2
    WS2 --> BedrockAnalysis --> WS3
    WS3 --> SlackNotify
    WS3 --> ReportGen --> S3Report --> WS4
    WS4 --> RCAReview --> Approve
    Approve --> Jira
    Approve --> KBStore
```

---

## S3 버킷 구조

```
incident-autopsy-prod/
├── logs/
│   └── {incident_id}/original.log
├── analysis/
│   └── {incident_id}/result.json
├── reports/
│   └── {incident_id}/report_v{n}.json
└── knowledge-base/
    └── past-incidents/
        └── {incident_id}/summary.json
```

---

## 코드 디렉토리 구조

```
incident-autopsy/
│
├── app.py
├── routers/
│   ├── incident.py          ← S-01/02: 업로드 + WebSocket 진행상황
│   ├── report.py            ← S-03: 보고서 편집
│   ├── rca.py               ← S-04: 검수·승인·전파
│   ├── improvement.py       ← S-05: 개선방안·Jira
│   └── dashboard.py         ← S-06: 이력
│
├── services/
│   ├── log_parser.py        ← (v1 유지)
│   ├── ai_router.py         ← (신규) Groq→Bedrock 라우팅 오케스트레이터
│   ├── report_generator.py  ← (v1 유지)
│   ├── rag_service.py       ← (신규) S3 과거사례 유사도 검색
│   ├── notification_service.py ← (신규) Slack
│   └── jira_service.py      ← (신규) Jira
│
├── ai/
│   ├── base.py              ← (v1 유지)
│   ├── bedrock_claude.py    ← (신규) boto3 Bedrock
│   └── groq_client.py       ← (신규) Groq Free Tier
│
├── tasks/
│   ├── analyze_task.py      ← Celery: AI 분석 백그라운드 작업
│   └── notify_task.py       ← Celery: Slack·Jira 알림
│
├── storage/
│   └── s3_client.py         ← (신규) S3 읽기·쓰기
│
├── db/
│   └── sqlite_repo.py       ← 메타데이터 인덱스만 유지
│
├── rag/
│   ├── chroma_client.py     ← (신규) ChromaDB 벡터 저장·검색
│   └── embedder.py          ← (신규) 텍스트 임베딩 (Bedrock Titan)
│
└── integrations/
    ├── slack.py
    └── jira.py
```

---

## 추가 서비스 구성

### 무료 서비스

| 서비스 | 용도 | 비용 |
|--------|------|------|
| AWS CloudWatch | EC2·Celery 에러 로그 수집, 예산 초과 알림 | 무료 (기본 메트릭) |
| AWS SNS | 야간 장애 감지 시 EC2 자동 기동 트리거 | 100만 건 무료 |
| AWS CloudFront | 프론트엔드 정적 파일 CDN + HTTPS 자동화 | 무료 티어 충분 |
| GitHub Actions | EC2 자동 배포 (코드 푸시 → SSH 배포) | 무료 |
| Flower | Celery 작업 모니터링 웹 UI | 오픈소스 무료 |
| ChromaDB | RAG 벡터 DB (EC2 내부 설치) | 무료 |

### 유료 서비스

| 서비스 | 용도 | 비용 |
|--------|------|------|
| AWS Secrets Manager | API 키 안전 관리 (키 4개) | ~$1.6/월 |

---

## 예산 배분

| 항목 | 세부 내용 | 예산 |
|------|-----------|------|
| Bedrock (Claude 4.6 Sonnet) | 핵심 정밀 분석 | $110 |
| Groq API | Llama 3.3-70b Free Tier | $0 |
| EC2 t4g.small | 12시간 스케줄링 | $20 |
| S3 & Storage | Intelligent-Tiering + ChromaDB 백업 | $15 |
| Secrets Manager | API 키 4개 | $1.6 |
| 기타 (Network, Tax) | 부가세·데이터 전송료 | $38.4 |
| **합계** | | **$185** |

---

## 인시던트 타임라인

| 시점 | 이벤트 | 담당 |
|------|--------|------|
| T+0 | 로그 업로드 → S3 저장 → 분석 시작 | 운영자 |
| T+2 | Groq 전처리 완료 → Slack 알림 | AI |
| T+5 | Bedrock 정밀 분석 완료 → DB 쿼리 가이드 생성 | AI |
| T+10 | 보고서 초안 S3 저장 | AI |
| T+25 | RCA 담당자 검토·수정 | RCA 담당자 |
| T+30 | 최종 승인 → Jira 등록 → knowledge-base 축적 | RCA 담당자 |

---

## RAG 파이프라인

ChromaDB + Bedrock Titan Embeddings 조합으로 확정.

```
[인시던트 승인 시 — 저장]
보고서 텍스트 추출
    → Bedrock Titan Embeddings (벡터 변환)
    → ChromaDB 저장 (EC2 로컬 디스크)
    → S3 주기적 백업

[새 인시던트 분석 시 — 검색]
현재 로그 요약 텍스트
    → Titan으로 벡터 변환
    → ChromaDB 유사도 검색 (top 3)
    → Bedrock Claude에 유사 사례와 함께 전달
```

---

## 미결 사항 (고민 중)

설계 과정에서 확정하지 못한 항목들. 구현 전 결정 필요.

| 항목 | 현황 | 선택지 |
|------|------|--------|
| **RAG 벡터 DB** | ✅ 확정 | ChromaDB (EC2 내부 설치) |
| **RAG 임베딩 모델** | ✅ 확정 | Bedrock Titan Embeddings |
| **WebSocket 인증** | 미확정 | JWT 토큰 검증 vs 세션 기반 |
| **EC2 야간 장애 대응** | SNS 트리거로 방향 잡음 | CloudWatch Alarm → SNS → EC2 Start |
| **배포 방식** | GitHub Actions로 방향 잡음 | SSH + rsync vs CodeDeploy |
| **v1 → v3 데이터 마이그레이션** | 미확정 | SQLite 데이터 S3 변환 스크립트 작성 필요 |
| **ChromaDB 백업 주기** | 미확정 | 일 1회 S3 sync vs 인시던트 저장 시마다 |
| **Flower 외부 노출 여부** | 미확정 | Nginx 경로 보호 vs VPN 내부망 전용 |
