# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 참조 문서

- [docs/prototype-plan.md](docs/prototype-plan.md) — 1차 프로토타입 기획 (화면 레이아웃, API 명세, 에러 케이스, 데이터 흐름)
- [docs/DESIGN.md](docs/DESIGN.md) — UI 디자인 가이드 (컬러, 컴포넌트 스타일, 타이포그래피)
- [CONTRIBUTING.md](CONTRIBUTING.md) — 커밋 컨벤션 및 협업 규칙

## 커밋 규칙

커밋 시 반드시 [CONTRIBUTING.md](CONTRIBUTING.md)의 커밋 컨벤션을 따른다.

## 프로젝트 개요

운영 장애 발생 시 제니퍼(Jennifer) AMP 로그를 AI로 분석하여 장애 원인·영향도를 파악하고 보고서를 자동 생성·저장하는 도구.
현재 로컬 프로토타입 단계이며 이후 AWS 배포 예정.

## 코드 작성 규칙

- 클래스와 함수를 생성할 때 반드시 **한글 주석**을 추가한다.
- 클래스: 역할과 책임을 docstring 한 줄로 설명
- 함수: 기능, 파라미터, 반환값을 한글로 설명

```python
# 예시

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

## 실행 명령어

```bash
pip install -r requirements.txt
python app.py   # http://localhost:8000
```

## 코드 아키텍처

```
Browser (HTML/JS)
    │ REST API
    ▼
app.py (FastAPI)
    │
    ├── services/log_parser.py        ← 제니퍼 AMP 로그 파싱
    ├── services/ai_dispatcher.py     ← Strategy Pattern으로 AI 선택·호출
    ├── services/report_generator.py  ← AI 결과 → 보고서 포맷 생성
    ├── services/settings_service.py  ← API 키 CRUD (DB ↔ .env 우선순위 처리)
    │
    ├── ai/base.py                    ← AI 클라이언트 공통 인터페이스
    ├── ai/claude_client.py           ← Anthropic API 구현체
    ├── ai/grok_client.py             ← xAI API 구현체
    ├── ai/gemini_client.py           ← Google API 구현체
    ├── ai/openai_client.py           ← OpenAI API 구현체
    │
    ├── db/base.py                    ← DB 레포지토리 공통 인터페이스
    ├── db/sqlite_repo.py             ← SQLite 구현체 (DB_TYPE=sqlite)
    └── db/dynamo_repo.py             ← DynamoDB 구현체 (DB_TYPE=dynamodb)
```

**설계 원칙:**
- `ai/base.py`와 `db/base.py` 인터페이스를 통해 AI 제공사·DB를 교체해도 상위 레이어(`services/`) 코드 변경 없음
- `DB_TYPE` 환경변수로 SQLite(로컬)↔DynamoDB(AWS) 구현체를 런타임에 선택

## 환경 설정

### 환경 변수 (`.env`)

```env
ANTHROPIC_API_KEY=
XAI_API_KEY=
GEMINI_API_KEY=
OPENAI_API_KEY=
DB_TYPE=sqlite        # sqlite | dynamodb
```

### API 키 우선순위

UI(설정 화면)에서 등록한 키가 `.env` 파일보다 **우선 적용**됨.

```
DB(api_settings 테이블)에 키 존재  →  DB 키 사용
DB에 키 없음                       →  .env 환경변수 폴백
```

`.env`는 개발 초기 편의용이며, 프로덕션에서는 UI 등록 또는 Secrets Manager만 사용.

### git 제외 파일

`.gitignore`에 반드시 포함:
```
.env
incident_autopsy.db
```

## DB 스키마

### `incident_reports` — 장애 분석 이력

| 필드 | 타입 | 설명 |
|------|------|------|
| `id` | UUID | 고유 식별자 |
| `created_at` | TIMESTAMP | 등록 시각 |
| `log_filename` | VARCHAR | 업로드된 로그 파일명 |
| `ai_provider` | VARCHAR | `claude` / `grok` / `gemini` / `openai` |
| `status` | VARCHAR | `analyzing` / `completed` / `failed` |
| `analysis_result` | JSON | AI 분석 결과 (구조는 AI마다 다를 수 있음) |
| `report_content` | TEXT | 최종 생성 보고서 |

### `api_settings` — AI API 키 저장

| 필드 | 타입 | 설명 |
|------|------|------|
| `provider` | VARCHAR | `claude` / `grok` / `gemini` / `openai` (PK) |
| `api_key` | VARCHAR | API 키 값 (프로토타입: 평문 / AWS: Secrets Manager로 대체) |
| `updated_at` | TIMESTAMP | 마지막 수정 시각 |

## AI 제공사 값 매핑

| `ai_provider` 값 | 환경변수 | 구현체 파일 |
|-----------------|---------|------------|
| `claude` | `ANTHROPIC_API_KEY` | `ai/claude_client.py` |
| `grok` | `XAI_API_KEY` | `ai/grok_client.py` |
| `gemini` | `GEMINI_API_KEY` | `ai/gemini_client.py` |
| `openai` | `OPENAI_API_KEY` | `ai/openai_client.py` |

## AWS 배포 구조 (예정)

```
Route53 → CloudFront → S3 (HTML/JS 정적)
                     → API Gateway → Lambda or ECS (app.py)
                                           │
                                     Secrets Manager (.env + api_settings 대체)
                                     DynamoDB (DB_TYPE=dynamodb)
```
