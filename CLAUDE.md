# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 참조 문서

- [docs/prototype-plan.md](docs/prototype-plan.md) — 1차 프로토타입 기획 (화면 레이아웃, API 명세, 에러 케이스, 데이터 흐름)
- [docs/DESIGN.md](docs/DESIGN.md) — UI 디자인 가이드 (컬러, 컴포넌트 스타일, 타이포그래피)
- [docs/ISSUES.md](docs/ISSUES.md) — GitHub 이슈 목록 (v2/v3 기능 구현 Todo)
- [docs/infra/ARCHITECTURE.md](docs/infra/ARCHITECTURE.md) — v2 아키텍처 설계 (인프라 구성도, 화면별 기능 명세, Celery/WebSocket 플로우)
- [docs/infra/ARCHITECTURE_V2.md](docs/infra/ARCHITECTURE_V2.md) — v3 아키텍처 설계 (Groq 전처리 + Bedrock 정밀 분석, RAG, Jira 연동, 예산)
- [docs/infra/OPERATIONS.md](docs/infra/OPERATIONS.md) — 서버 운영 가이드 (EC2 시작/종료, SSH 접속, 앱 로그, MFA 갱신, 수동 배포)
- [docs/infra/SECURITY_AUDIT.md](docs/infra/SECURITY_AUDIT.md) — 보안 취약점 감사 보고서 (nginx/Redis/cryptography CVE 및 조치 방법)
- [CONTRIBUTING.md](CONTRIBUTING.md) — 커밋 컨벤션 및 협업 규칙

## 커밋 규칙

커밋 시 반드시 [CONTRIBUTING.md](CONTRIBUTING.md)의 커밋 컨벤션을 따른다.

### 커밋 전 필수 검증

**UI 변경이 포함된 커밋은 반드시 로컬 앱을 실행하고 Playwright 스크린샷으로 화면을 직접 확인한 뒤 커밋한다.**

```python
# 검증 스크립트 패턴 (python)
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto("http://localhost:8000")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1000)  # 모달 주입 대기
    page.screenshot(path="verify.png", full_page=True)
    browser.close()
```

확인 항목:
- 변경한 탭/화면이 정상 렌더링되는지
- 모달이 열리고 닫히는지
- 레이아웃 깨짐, 흰 화면, JS 에러 없는지

검증 후 스크린샷을 읽어 이상 없음을 확인하고 커밋 허락을 요청한다.

## 프로젝트 개요

운영 장애 발생 시 제니퍼(Jennifer) AMP 로그를 AI로 분석하여 장애 원인·영향도를 파악하고 보고서를 자동 생성·저장하는 도구.
현재 로컬 프로토타입 단계이며 이후 AWS 배포 예정.

## 코드 작성 규칙

- 클래스와 함수를 생성할 때 반드시 **한글 주석**을 추가한다.
- Python 클래스: 역할과 책임을 docstring 한 줄로 설명
- Python 함수: 기능, 파라미터, 반환값을 한글로 설명
- JavaScript 함수: `/** */` JSDoc 형식으로 기능과 파라미터를 한글로 설명

```python
# Python 예시

class AIDispatcher:
    """선택된 AI 제공사에 맞는 클라이언트를 호출하는 디스패처"""

    def dispatch(self, provider: str, log_content: str) -> dict:
        """AI 제공사에 로그 분석 요청을 전달하고 결과를 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/grok/gemini/openai)
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
```

```javascript
// JavaScript 예시

/** 탭을 전환하고 해당 탭의 데이터를 로드한다.
 * @param {string} tabName - 전환할 탭 식별자 (analyze/history/manage)
 */
function switchTab(tabName) { ... }

/** 로그 분석 API를 호출하고 결과를 화면에 렌더링한다. */
async function runAnalyze() { ... }
```

## 실행 명령어

> **요구 환경**: Python 3.12.13

```bash
pip3.12 install -r requirements.txt --break-system-packages
python3.12 app.py   # http://localhost:8000
```

## 코드 아키텍처

```
Browser (HTML/JS)
    │ REST API
    ▼
app.py (FastAPI)
    │
    ├── services/log_parser.py            ← 제니퍼 AMP 로그 파싱
    ├── services/report_parser.py         ← 보고서 양식 파일 파싱 (.md/.txt/.docx/.xlsx)
    ├── services/report_type_analyzer.py  ← 보고서 형식 파일·완료 보고서·종합 분석 (AI 3종)
    ├── services/ai_dispatcher.py         ← Strategy Pattern으로 AI 선택·호출
    ├── services/report_generator.py      ← AI 결과 → 보고서 포맷 생성
    ├── services/settings_service.py      ← API 키 CRUD (DB ↔ .env 우선순위 처리)
    │
    ├── ai/base.py                    ← AI 클라이언트 공통 인터페이스
    ├── ai/claude_client.py           ← Anthropic API 구현체
    ├── ai/grok_client.py             ← xAI API 구현체
    ├── ai/groq_client.py             ← Groq API 구현체
    ├── ai/gemini_client.py           ← Google API 구현체
    ├── ai/openai_client.py           ← OpenAI API 구현체
    ├── ai/bedrock_client.py          ← AWS Bedrock (Claude Sonnet 4.6) 구현체
    │
    ├── db/base.py                       ← DB 레포지토리 공통 인터페이스
    ├── db/sqlite_repo.py                ← SQLite 구현체 (DB_TYPE=sqlite)
    └── db/dynamo_repo.py                ← DynamoDB 구현체 (DB_TYPE=dynamodb)
```

**설계 원칙:**
- `ai/base.py`와 `db/base.py` 인터페이스를 통해 AI 제공사·DB를 교체해도 상위 레이어(`services/`) 코드 변경 없음
- `DB_TYPE` 환경변수로 SQLite(로컬)↔DynamoDB(AWS) 구현체를 런타임에 선택

## 프론트엔드 구조

```
static/
├── index.html              ← 페이지 뼈대 (HTML 탭·섹션), 모달은 포함하지 않음
├── html/
│   └── modals.html         ← 모든 모달 HTML (app.js 초기화 시 #modal-root에 주입)
├── js/
│   ├── config.js           ← PROVIDERS 상수, providerLabel, escHtml, showToast, closeModal 등 공통 유틸
│   ├── providers.js        ← loadAllAiSelects() — .ai-provider-select 클래스 전체 갱신
│   ├── stats.js            ← loadStats, updateGlobalKpi, animateCount, renderCharts
│   ├── analyzer.js         ← 로그 분석 탭 (업로드, runAnalyze, saveIncident, 로딩 애니메이션)
│   ├── history.js          ← 오류 이력 탭 (테이블, 필터, 상세 모달, 보고서 생성)
│   ├── rag.js              ← 조치 이력 관리 탭 (ChromaDB 목록, 삭제, 참고문서)
│   ├── report-types.js     ← 보고서 타입 관리 (등록·상세·완료보고서·종합분석 모달)
│   ├── settings.js         ← API 키 관리, AWS 임시 자격증명
│   └── app.js              ← 진입점: 모달 주입 → 모듈 init → 탭 전환 등록 → 초기 데이터 로드
└── css/
    ├── base.css            ← CSS 변수, reset, body
    ├── components.css      ← 공통 컴포넌트 (카드, 버튼, 모달, 뱃지 등)
    └── app.css             ← 탭별 레이아웃, 차트, 분석 결과 그리드
```

**프론트엔드 규칙:**
- **모달 추가**: `static/html/modals.html`에만 HTML을 추가하고, 관련 JS는 해당 기능 모듈(예: `report-types.js`)에 작성
- **AI 드롭다운**: AI 제공사 선택 `<select>`는 반드시 `class="ai-provider-select"` 부여 — `loadAllAiSelects()`가 자동으로 채움. 별도 fetch 코드 작성 금지
- **모달 이벤트 리스너**: 모달 요소는 `app.js`에서 `injectModals()` 완료 후 `init*()` 함수 내에서 등록
- **인라인 스타일 지양**: 다크 배경(`#1C1F2E` 등) 인라인 스타일 금지. `components.css`의 CSS 변수 기반 클래스 사용

## 환경 설정

### 환경 변수 (`.env`)

```env
ANTHROPIC_API_KEY=
XAI_API_KEY=
GROQ_API_KEY=
GEMINI_API_KEY=
OPENAI_API_KEY=
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
AWS_REGION=us-east-1
DB_TYPE=sqlite        # sqlite | dynamodb
```

### API 키 우선순위

UI(설정 화면)에서 등록한 키가 `.env` 파일보다 **우선 적용**됨.

```
DB(api_settings 테이블)에 키 존재  →  DB 키 사용
DB에 키 없음                       →  .env 환경변수 폴백
```

`.env`는 개발 초기 편의용이며, 프로덕션에서는 UI 등록 또는 Secrets Manager만 사용.

## AI 제공사 값 매핑

| `ai_provider` 값 | 환경변수 | 구현체 파일 |
|-----------------|---------|------------|
| `claude` | `ANTHROPIC_API_KEY` | `ai/claude_client.py` |
| `grok` | `XAI_API_KEY` | `ai/grok_client.py` |
| `groq` | `GROQ_API_KEY` | `ai/groq_client.py` |
| `gemini` | `GEMINI_API_KEY` | `ai/gemini_client.py` |
| `openai` | `OPENAI_API_KEY` | `ai/openai_client.py` |
| `bedrock` | `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY` + `AWS_REGION` | `ai/bedrock_client.py` |

## MCP 레퍼런스 서버

로그 분석 시 등장하는 직원 ID / 거래코드 / 도메인 ID를 실시간으로 조회하는 MCP 서버.
Claude Code / Claude Desktop에서 자동 연결되어 로그 분석 컨텍스트를 보강한다.

### 디렉토리 구조

```
reference_mcp/
├── server.py                  ← FastMCP 서버 진입점 (STDIO)
├── data/
│   ├── employees.json         ← 직원 마스터 데이터
│   ├── transaction_codes.json ← 거래코드 마스터 데이터
│   └── domains.json           ← 도메인 마스터 데이터
└── repositories/
    ├── base.py                ← 레포지토리 추상 인터페이스
    └── json_repo.py           ← JSON 파일 기반 구현체
```

### 제공 Tool

| Tool | 인자 | 설명 |
|------|------|------|
| `lookup_employee` | `employee_id` | 직원 ID → 이름/부서/역할/이메일 |
| `lookup_transaction_code` | `code` | 거래코드 → 거래명/시스템/중요도 |
| `lookup_domain` | `domain_id` | 도메인 ID → 도메인명/담당팀/연락처 |
| `list_all_employees` | — | 전체 직원 목록 |
| `list_all_transaction_codes` | — | 전체 거래코드 목록 |
| `list_all_domains` | — | 전체 도메인 목록 |

### 실행 및 테스트

```bash
# 직접 실행 (테스트용)
python3.12 reference_mcp/server.py

# 단위 테스트
python3.12 -c "
from reference_mcp.repositories.json_repo import JsonReferenceRepo
r = JsonReferenceRepo()
assert r.find_employee('EMP001') is not None
assert r.find_employee('emp001') is not None
assert r.find_employee('EMP999') is None
print('OK')
"
```

### Claude Code 연동

`.claude/settings.json`에 MCP 서버가 등록되어 있어 Claude Code 시작 시 자동 연결된다.
`/mcp` 명령으로 연결 상태를 확인할 수 있다.

### 데이터 소스 교체

`reference_mcp/repositories/base.py`의 `BaseReferenceRepo`를 구현하는 새 클래스를 작성한 뒤
`reference_mcp/server.py`의 `_repo = JsonReferenceRepo()` 줄만 교체한다.

