# v2 아키텍처 설계

작성일: 2026-05-18  
배포 환경: AWS EC2 t4g.small + S3 (v3 인프라 동일)  
목표: 플로우 설계도 6개 화면 구현 + AWS 배포

---

## v1 → v2 → v3 로드맵

```
v1 (현재)                v2 (목표)                    v3 (최종)
─────────────────────    ─────────────────────────    ─────────────────────────────
로컬 실행                AWS EC2 배포                  AWS EC2 배포
SQLite                   SQLite + S3                   SQLite + S3 + ChromaDB
동기 AI 분석             비동기 AI 분석 (Celery)        비동기 AI 분석 (Celery)
단일 AI 선택             Bedrock Claude 단일            Groq 전처리 + Bedrock 정밀
화면 3개                 화면 6개 (설계도 전체)          화면 6개 + RAG 유사사례
보고서 저장              보고서 저장 + RCA 승인          보고서 + RCA + Jira 자동등록
─                        Slack 알림                    Slack 알림
─                        GitHub Actions 자동배포        GitHub Actions 자동배포
─                        ─                             RAG (ChromaDB + Titan)
─                        ─                             Groq 전처리 (토큰 절감)
```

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
        Redis["Redis\n작업 큐 브로커"]
        SQLite["SQLite\n메타데이터 인덱스"]
        WebSocket["WebSocket\n실시간 진행상황"]
        Flower["Flower\nCelery 모니터링"]

        Nginx --> FastAPI
        FastAPI --> Celery
        FastAPI <--> WebSocket
        Celery --> Redis
        FastAPI --> SQLite
    end

    subgraph AWS["AWS 서비스"]
        S3["S3\nlogs / analysis / reports"]
        Bedrock["AWS Bedrock\nClaude 4.6 Sonnet"]
        CloudWatch["CloudWatch\n에러 로그·예산 알림"]
        SNS["SNS\nEC2 야간 자동 기동"]
        SecretsManager["Secrets Manager\nAPI 키 관리"]
        CloudFront["CloudFront\nCDN + HTTPS"]
    end

    subgraph External["외부 서비스"]
        Slack["Slack Webhook\n분석완료·승인 알림"]
        GitHub["GitHub Actions\n자동 배포"]
    end

    Browser -->|HTTPS| CloudFront
    CloudFront --> Nginx
    Celery -->|로그·보고서 저장| S3
    Celery -->|AI 분석| Bedrock
    Celery -->|알림| Slack
    FastAPI -->|API 키 조회| SecretsManager
    EC2 -->|메트릭| CloudWatch
    CloudWatch --> SNS
    SNS -->|야간 장애 시 기동| EC2
    GitHub -->|배포| EC2
```

---

## 화면별 기능 명세

```mermaid
flowchart TD
    S01["S-01 로그 업로드\n─────────────────\nWAS / 제니퍼 로그 파일 업로드\nS3 저장 → Celery 큐 등록"]
    S02["S-02 AI 분석 진행\n─────────────────\nWebSocket 실시간 진행바\n단계별 상태 표시\n(접수 → 분석중 → 완료)"]
    S03["S-03 부검 리포트\n─────────────────\n1장: 오류 내용·경과·원인\n2장: 조치·전파·개선방안\n인라인 편집 가능"]
    S04["S-04 RCA 검수·전파\n─────────────────\nRCA 담당자 검토 화면\n전파 채널 입력 (수신자)\n최종 승인 버튼"]
    S05["S-05 개선방안 관리\n─────────────────\n개선 항목 등록·추적\n담당자·기한 지정\n(Jira 연동은 v3)"]
    S06["S-06 장애 이력\n─────────────────\n인시던트 목록·검색\n상태별 필터\n보고서 다운로드"]

    S01 -->|분석 완료| S02
    S02 -->|보고서 생성| S03
    S03 -->|검토 요청| S04
    S04 -->|승인| S05
    S04 -->|Slack 전파| Slack["📨 Slack"]
    S05 --> S06
```

---

## 코드 디렉토리 구조

```
incident-autopsy/
│
├── app.py
│
├── routers/                         ← (v2 신규) 기능별 라우터 분리
│   ├── incident.py                  ← S-01/02: 업로드 + WebSocket
│   ├── report.py                    ← S-03: 보고서 편집
│   ├── rca.py                       ← S-04: 검수·승인·전파
│   ├── improvement.py               ← S-05: 개선방안 관리
│   └── dashboard.py                 ← S-06: 이력 대시보드
│
├── services/
│   ├── log_parser.py                ← (v1 유지)
│   ├── ai_dispatcher.py             ← (v1 유지 → Bedrock 단일로 정리)
│   ├── report_generator.py          ← (v1 유지)
│   ├── notification_service.py      ← (v2 신규) Slack 알림
│   └── settings_service.py          ← (v1 유지 → Secrets Manager 연동 추가)
│
├── ai/
│   ├── base.py                      ← (v1 유지)
│   └── bedrock_claude.py            ← (v2 신규) boto3 Bedrock
│
├── tasks/                           ← (v2 신규) Celery 비동기 작업
│   ├── celery_app.py                ← Celery + Redis 설정
│   ├── analyze_task.py              ← AI 분석 백그라운드 작업
│   └── notify_task.py               ← Slack 알림 작업
│
├── storage/                         ← (v2 신규) S3 연동
│   └── s3_client.py
│
├── db/
│   └── sqlite_repo.py               ← (v1 유지) 메타데이터 인덱스
│
└── integrations/                    ← (v2 신규)
    └── slack.py
```

---

## S3 버킷 구조

```
incident-autopsy-prod/
├── logs/
│   └── {incident_id}/original.log
├── analysis/
│   └── {incident_id}/result.json
└── reports/
    └── {incident_id}/report_v{n}.json
```

> knowledge-base/ 는 v3에서 추가 (RAG 도입 시)

---

## 인시던트 처리 플로우

```mermaid
sequenceDiagram
    actor 운영자
    actor RCA담당자
    participant FastAPI
    participant Celery
    participant Bedrock
    participant S3
    participant Slack

    운영자->>FastAPI: 로그 업로드 (S-01)
    FastAPI->>S3: 로그 파일 저장
    FastAPI->>Celery: 분석 작업 등록
    FastAPI-->>운영자: "접수됨" 즉시 응답

    loop WebSocket 실시간 진행 (S-02)
        Celery-->>운영자: 단계별 상태 업데이트
    end

    Celery->>Bedrock: 로그 분석 요청
    Bedrock-->>Celery: 분석 결과 반환
    Celery->>S3: 분석 결과 저장
    Celery->>Slack: 분석 완료 알림

    운영자->>FastAPI: 보고서 편집 (S-03)
    운영자->>FastAPI: RCA 검토 요청 (S-04)

    RCA담당자->>FastAPI: 검토 후 최종 승인
    FastAPI->>Slack: 승인 완료 전파
    FastAPI->>S3: 최종 보고서 저장
```

---

## v2 ↔ v3 차이점

| 항목 | v2 | v3 |
|------|----|----|
| AI 모델 | Bedrock Claude 단일 | Groq 전처리 + Bedrock 정밀 |
| RAG | 없음 | ChromaDB + Titan Embeddings |
| Jira 연동 | 없음 (수동) | 자동 등록 |
| 토큰 최적화 | 없음 | Groq 전처리로 90% 절감 |
| 유사 사례 검색 | 없음 | RAG 자동 매칭 |

---

## 예산 배분 (v2 기준)

| 항목 | 세부 내용 | 예산 |
|------|-----------|------|
| Bedrock (Claude 4.6 Sonnet) | 핵심 분석 (Groq 미사용으로 토큰 증가) | $120 |
| EC2 t4g.small | 12시간 스케줄링 + Redis | $20 |
| S3 & Storage | 로그·보고서 저장 | $10 |
| Secrets Manager | API 키 관리 | $1.6 |
| 기타 (Network, Tax) | 부가세·데이터 전송료 | $33.4 |
| **합계** | | **$185** |

> v3 전환 시 Groq 전처리 도입으로 Bedrock 비용 $110으로 절감, 차액 $10을 S3·ChromaDB 백업에 재배분.

---

## 미결 사항

| 항목 | 현황 | 선택지 |
|------|------|--------|
| **WebSocket 인증** | 미확정 | JWT 토큰 검증 vs 세션 기반 |
| **배포 방식** | GitHub Actions로 방향 잡음 | SSH + rsync vs CodeDeploy |
| **v1 → v2 데이터 마이그레이션** | 미확정 | SQLite 스키마 확장 스크립트 필요 |
| **Flower 외부 노출 여부** | 미확정 | Nginx 경로 보호 vs 내부망 전용 |
| **ChromaDB 백업 주기** | 미확정 | v3 설계 시 결정 |
