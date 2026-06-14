# 채팅 기능 요구사항

## 개요

기존 장애 분析 도구에 Claude 앱 스타일의 채팅 기능을 독립 페이지(`chat.html`)로 추가한다.
기존 기능과 즉시 통합하지 않으며, 연결 고리는 이후 단계에서 만든다.

---

## 목표 기능

| # | 기능 | 설명 |
|---|------|------|
| 1 | **기본 채팅** | 프로젝트 AI(Claude/Groq/Bedrock)와 대화하는 인터페이스 |
| 2 | **GUID 어시스턴트** | 자연어로 과거 인시던트 검색 + Loki 로그 역추적 |
| 3 | **분析결과 대화형 UI** | JSON 분析 결과를 채팅으로 설명·수정·저장 |

---

## Phase 1 — 기본 채팅 (구현 완료)

### 파일 구성

| 파일 | 역할 |
|------|------|
| `chat.html` | 독립 채팅 페이지 (바닐라 JS) |
| `routers/chat.py` | `POST /api/chat/stream` SSE 스트리밍, `GET /api/chat/providers` |
| `app.py` | `/chat` 경로 등록, chat 라우터 등록 |

### 기능 명세

- **AI 제공사**: 프로젝트 설정 그대로 사용 (Claude / Groq / Bedrock)
- **대화 내역**: 세션 내에서만 유지 (새로고침 시 초기화, DB 저장 없음)
- **마크다운 렌더링**: `marked.js` 사용 (코드블록·헤딩·표 등)
- **스트리밍**: SSE (`text/event-stream`) 방식, 타이핑 효과로 실시간 출력
- **시스템 프롬프트**: "제니퍼 AMP 로그 분析 전문 어시스턴트" 역할 부여
- **중단**: 스트리밍 중 버튼 클릭으로 즉시 중단 가능

### API

```
POST /api/chat/stream
Body: { messages: [{role, content}], ai_provider: "claude"|"groq"|"bedrock" }
Response: text/event-stream
  data: {"text": "chunk"}
  data: [DONE]

GET /api/chat/providers
Response: { providers: ["claude", "groq", "bedrock"] }
```

---

## Phase 2 — GUID 어시스턴트 (예정)

### GUID 획득 루트

| 루트 | 설명 |
|------|------|
| **직접 입력** | 직원이 단말 오류 응답에서 GUID를 직접 알아온 경우 |
| **직원 ID 역추적** | `X026091` 형식의 직원 ID로 Loki 로그 검색 → GUID 추출 |
| **고객번호 역추적** | 회사 룰에 따른 고객번호로 Loki 로그 검색 → GUID 추출 |

로그 형식: `[직원ID][...][GUID][...]` — Loki `|=` 필터로 직원 ID, 고객번호 모두 검색 가능

### 예상 Tool 정의

| Tool | 동작 | 내부 구현 |
|------|------|---------|
| `search_loki` | 식별자(GUID/직원ID/고객번호)로 Loki 로그 검색 | `POST /api/loki/query` 재사용 |
| `search_incidents` | 과거 이력 DB 키워드 검색 | `GET /api/reports` |
| `lookup_employee` | 직원 ID → 이름/부서 조회 | MCP `reference_mcp` 재사용 |

### 예상 AI 동작 흐름

1. 사용자: `"X026091 직원 오늘 오전 결제 오류 있어?"`
2. AI → Tool `search_loki` 호출 (`identifier=X026091, hours=12`)
3. Loki 응답에서 GUID 추출 → 요약 제시
4. 사용자: `"이 GUID 분析해줘"` → 기존 분析 흐름 연결

---

## Phase 3 — 분析결과 대화형 UI (예정)

- 분析 완료 후 "채팅으로 계속 →" 버튼 제공
- 채팅 화면에 분析 결과 JSON을 첫 메시지로 카드 형태 요약 표시
- 후속 질문: `"원인 더 자세히"`, `"한국어로 정리"` 등
- 수정 요청 후 "저장" 클릭 시 `POST /api/reports` DB 저장

---

## 기술 스택

| 구분 | 선택 | 이유 |
|------|------|------|
| 백엔드 | FastAPI SSE | 기존 서버 재사용 |
| AI 클라이언트 | Claude: `AsyncAnthropic`, Groq/Bedrock: 스레드 래핑 | 제공사 추상화 유지 |
| 프론트엔드 | 바닐라 JS | 기존 프로젝트 스타일 통일 |
| 마크다운 | `marked.js` CDN | 경량, 설정 불필요 |
