# Incident Autopsy

> Jennifer APM · Spring Boot · KB Framework 등 **다중 소스 로그**를 AI로 교차 분석해 장애 원인·영향도를 파악하고 보고서를 자동 생성하는 운영 도구

![landing](screenshots/landing.png)



---

## 개요

운영 장애 발생 시 수작업으로 여러 시스템의 로그를 뒤지던 과정을 자동화합니다.

하나의 인시던트는 **Jennifer APM 트랜잭션 로그, Spring Boot REST 로그, KB Framework 앱로그, Log4j** 등 여러 소스에 흩어져 있습니다. Incident Autopsy는 이 로그들을 한꺼번에 업로드하면 AI가 **장애 원인 추론 → 증거 추출 → 영향 범위 분석 → 재발 방지 권고**를 20–60초 안에 반환하고, 결과는 보고서로 저장·관리됩니다.

---

## 스크린샷

| 로그 분석 | 오류 이력 |
|---------|---------|
| ![analyze](screenshots/app_analyze.png) | ![history](screenshots/app_history.png) |

| 모니터링 | 관리 |
|---------|------|
| ![monitoring](screenshots/app_monitoring.png) | ![manage](screenshots/app_manage.png) |

---

## 주요 기능

| 기능 | 설명 |
|------|------|
| **멀티 AI 지원** | Claude · Groq · AWS Bedrock 중 선택 |
| **다중 소스 로그 분석** | Jennifer APM · Spring Boot · KB Framework · Log4j 로그 업로드 → AI 교차 분석 → 원인·증거·영향도·권고사항 구조화 반환 |
| **멀티 에이전트 파이프라인** | Triage → RCA+Report 통합 에이전트 2단계로 분석 (API 호출 30회 → 14회), SSE로 실시간 노드 상태 시각화 |
| **Human-in-the-loop** | 분석 결과를 검토·승인한 뒤 보고서 생성 단계로 진행하는 승인 게이트 |
| **보고서 관리** | PDF 보고서 생성 (KB 스타일 레이아웃) / 등록된 양식 파일(docx)을 AI로 채운 양식 보고서 생성·저장·삭제 |
| **오류 이력** | 전체 분석 이력, AI 제공사별 도넛 차트, 심각도 분포, 7일 추이 라인 차트 |
| **모니터링** | Grafana 대시보드 임베드 + Prometheus 서버 메트릭(CPU·메모리·JVM 등) 자동 수집 및 스냅샷 저장 |
| **유사 사례 검색** | ChromaDB RAG — 과거 유사 장애 사례를 새 분석에 자동 참조, 유사도·원인·조치를 카드 패널로 시각화 |
| **MCP 레퍼런스 서버** | 로그 내 직원 ID · 거래코드 · 도메인 ID 실시간 조회 (Claude Code 자동 연결) |

---

## 기술 스택

**Backend**
- Python 3.12 · FastAPI · Uvicorn
- Strategy Pattern으로 AI 제공사 교체 시 상위 레이어 코드 변경 없음
- `DB_TYPE` 환경변수 하나로 SQLite(로컬) ↔ DynamoDB(AWS) 런타임 전환

**AI**
- Anthropic Claude · Groq · AWS Bedrock (Haiku 4.5 기본 / Sonnet 4.6 폴백)
- RCA+Report 통합 에이전트로 API 호출 횟수 최소화
- v3 목표: Groq 1차 전처리 → Bedrock 2차 정밀 분석 (토큰 ~90% 절감)

**Frontend**
- Vanilla JS SPA · Chart.js · Pretendard / JetBrains Mono
- 라이트 글래스모피즘 디자인 · shimmer 스켈레톤 · 카운트업 애니메이션 · 스태거 진입

**MCP**
- FastMCP STDIO 서버 — Claude Code / Claude Desktop 자동 연결

**Infra (v2 목표)**
- AWS EC2 t4g.small · S3 · Bedrock · CloudFront · Secrets Manager
- Celery + Redis 비동기 분석 · WebSocket 실시간 진행 · GitHub Actions 자동 배포

---

## 아키텍처

```
Browser (HTML/JS)
    │ REST API
    ▼
app.py (FastAPI)
    │
    ├── services/log_parser.py            ← 로그 파싱
    ├── services/ai_dispatcher.py         ← Strategy Pattern, AI 선택·호출
    ├── services/report_generator.py      ← 보고서 포맷 생성
    ├── services/report_file_generator.py ← PDF·docx 파일 생성 (KB 스타일)
    ├── services/rag_service.py           ← ChromaDB 유사 사례 검색 (지연 초기화)
    ├── services/settings_service.py      ← API 키 CRUD (DB ↔ .env 우선순위)
    │
    ├── ai/{claude,groq,bedrock}_client.py
    │
    ├── db/sqlite_repo.py                 ← 로컬 (server_metrics 컬럼 포함)
    └── db/dynamo_repo.py                 ← AWS
```

---

## 실행

```bash
# 의존성 설치
pip install -r requirements.txt

# 환경변수 설정 (.env)
ANTHROPIC_API_KEY=sk-ant-...
DB_TYPE=sqlite

# 서버 시작
python app.py   # http://localhost:8000
```

> API 키는 `.env` 없이 UI 관리 탭에서 직접 등록 가능. UI 등록 키가 `.env`보다 우선 적용됩니다.

---

## 로드맵

```
v1 (완료)     로컬 실행 · SQLite · 동기 분석 · RAG 조치 이력 관리
v2 (완료)     멀티 에이전트 파이프라인 · Human-in-the-loop · SSE 실시간 스트리밍
              모니터링 탭(Grafana + Prometheus) · 신뢰도 점수 · 감사 로그
              RCA+Report 통합 에이전트 · Bedrock Haiku 4.5 스트리밍
              PDF·Word 보고서 KB 스타일 레이아웃 · 서버 메트릭 스냅샷 저장
              유사 사례 패널 UI · RAG 지연 초기화
v3 (계획)     AWS 배포 · Groq 전처리 + Bedrock 정밀 분석 · Jira 자동 등록
```

자세한 설계: [v2 아키텍처](docs/infra/ARCHITECTURE_V2.md) · [v3 아키텍처](docs/infra/ARCHITECTURE.md)

---

## 샘플 파일

`samples/` 폴더에 기능 테스트에 사용하는 샘플 파일을 보관합니다.
앱 코드에서 직접 참조하지 않으며, 팀원 간 공유 및 재현 가능한 테스트 환경 구성 목적으로만 사용합니다.

---

## 문서

- [기획 문서](docs/prototype-plan.md) — 화면 레이아웃, API 명세, 에러 케이스
- [디자인 가이드](docs/DESIGN.md) — 컬러 팔레트, 컴포넌트 스타일
- [운영 가이드](docs/infra/OPERATIONS.md) — EC2 시작·종료, 배포, MFA
- [보안 감사](docs/infra/SECURITY_AUDIT.md) — nginx/Redis/cryptography CVE 조치
- [이슈 목록](docs/ISSUES.md) — v2/v3 구현 Todo
- [기여 가이드](CONTRIBUTING.md) — 커밋 컨벤션

---

<p align="center">
  <sub>로그 AI 분석 도구 · End-Gamers</sub>
</p>
