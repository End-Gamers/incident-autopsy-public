# 보고서 생성 가이드

보고서 양식 등록부터 보고서 자동 생성까지의 전체 흐름과 각 단계에서 참조되는 정보를 설명합니다.

---

## 전체 흐름 개요

```
[1] 양식 등록          → report_types + report_type_templates (DB)
        ↓
[2] 완료 보고서 등록   → completed_reports (DB)
        ↓
[3] 종합 분석 실행     → synthesis_history (DB)
        ↓
[4] 로그 분석          → incidents (DB)
        ↓
[5] 보고서 생성        → generated_reports (DB) + .docx 파일
```

---

## 단계 1 — 양식 등록

**UI:** 관리 탭 > 보고서 타입 > "타입 추가"

**API:** `POST /api/report-types`

### 입력

| 항목 | 설명 |
|------|------|
| 타입명 | 보고서 종류를 구분하는 이름 (예: "IT 장애 보고서") |
| 양식 파일 | 빈 양식 파일 (`.docx` / `.txt` / `.md`) |
| AI 제공사 | 양식 분석에 사용할 AI (Claude / Groq / AWS Bedrock) |

> 양식 파일에 내용이 채워진 경우 등록이 거부됩니다. **반드시 빈 양식**을 업로드하세요.

### 처리 흐름

1. `services/report_parser.py` — 파일 바이트를 텍스트로 파싱
2. `services/report_type_analyzer.py:analyze_template()` — AI로 양식 분석
   - 프롬프트: `TEMPLATE_ANALYSIS_PROMPT`
3. AI 분석 결과를 DB에 저장

### AI가 추출하는 정보 (`report_type_templates.analysis`)

| 키 | 설명 |
|----|------|
| `is_blank_form` | 빈 양식 여부 (false면 등록 거부) |
| `purpose` | 보고서의 작성 목적 |
| `requirements` | 항목 목록 — 각 항목의 이름·필수 여부·형식 |
| `notes` | 양식에서 파악한 특이사항 |

### DB 저장 위치

- `report_types` 테이블 — 타입명·ID
- `report_type_templates` 테이블 — 양식 파일 바이트·AI 분석 결과

---

## 단계 2 — 완료 보고서 등록

**UI:** 관리 탭 > 보고서 타입 상세 > "완료 보고서 추가"

**API:** `POST /api/report-types/{type_id}/completed-reports`

### 입력

| 항목 | 설명 |
|------|------|
| 완료 보고서 파일 | 실제로 작성된 보고서 파일 (`.docx` / `.txt` / `.md`) |
| AI 제공사 | 분석에 사용할 AI |

### 처리 흐름

1. 파일 파싱 (`report_parser.parse()`)
2. 단계 1의 양식 분석 결과(`requirements`)를 함께 전달하여 AI로 완료 보고서 분석
   - 프롬프트: `COMPLETED_REPORT_SUMMARY_PROMPT` + `COMPLETED_REPORT_CONTENT_PROMPT`
3. DB 저장

### AI가 추출하는 정보 (`completed_reports.analysis`)

| 키 | 설명 |
|----|------|
| `summary.error_type` | 오류 유형 분류 |
| `summary.incident_time` | 오류 발생 추정 시각 |
| `error_analysis` | 직접 원인 / 근본 원인 / 영향도 / 즉시 조치 / 재발 방지 |
| `report_content.title_naming_rule` | 제목 작성 패턴 |
| `report_content.field_writing_rules` | 항목별 실제 작성 내용과 자동 작성 규칙 |
| `report_content.table_writing_guide` | 표 열 구성·셀 작성 방법·행 예시 |
| `report_content.writing_standards` | 날짜·어조·수치 등 횡단 표기 기준 |
| `is_mismatched` | 양식과 타입 불일치 여부 |

> `is_mismatched: true`인 보고서는 종합 분석에 반영할 수 없습니다.

### DB 저장 위치

- `completed_reports` 테이블 — 파일 바이트·AI 분석 결과·불일치 여부

---

## 단계 3 — 종합 분석 실행

**UI:** 관리 탭 > 보고서 타입 상세 > 완료 보고서 행 > "종합 분석"

**API:** `POST /api/completed-reports/{report_id}/synthesize`

### 처리 흐름

1. 해당 보고서 타입의 **이전 종합 분석 결과**를 불러옴 (없으면 첫 번째 실행)
2. 양식 분석(`template_analysis`)과 완료 보고서 분석(`report.analysis`)을 결합
3. 3개 프롬프트를 **병렬 실행** (`ThreadPoolExecutor`)하여 종합 분석 생성
4. 결과를 DB에 누적 저장 (이전 종합 분석을 덮어쓰지 않고 이력 유지)
5. 해당 완료 보고서를 `is_synthesized = true`로 마크

### 3개 병렬 프롬프트

| 프롬프트 | 생성하는 키 |
|----------|------------|
| `SYNTHESIS_PROMPT_PART1` | `summary`, `common_patterns`, `key_requirements` |
| `SYNTHESIS_PROMPT_PART2` | `writing_standards`, `table_guide` |
| `SYNTHESIS_PROMPT_PART3` | `field_guide` |

### 종합 분석 결과 구조 (`synthesis_history.content`)

| 키 | 설명 | 보고서 생성 시 활용 |
|----|------|-------------------|
| `summary` | 보고서 타입 전반 특성·주요 장애 유형 요약 | 배경 컨텍스트 제공 |
| `common_patterns` | 누적 보고서의 반복 패턴·원인·영향 범위 | 패턴 인식 참고 |
| `key_requirements` | 항목별 로그에서 추출할 정보 명세 | 각 항목 채우기 기준 |
| `writing_standards` | 날짜·어조·수치·식별자 등 횡단 표기 기준 | 표기 방식 통일 |
| `table_guide` | 표 열 구성·셀 작성·행 확장 조건 | 표 채우기 규칙 |
| `field_guide` | 항목별 필수 여부·작성 규칙·추가/생략 조건 | 항목별 세부 기준 |

> 완료 보고서가 추가될수록 종합 분석이 누적·정교화되어 보고서 품질이 향상됩니다.

### DB 저장 위치

- `synthesis_history` 테이블 — 종합 분석 JSON 이력 (최신 1건을 보고서 생성에 사용)

---

## 단계 4 — 로그 분석

**UI:** 로그 분석 탭 > 파일 업로드 > AI 선택 > "분석 시작"

### 처리 흐름

1. `services/log_parser.py` — Jennifer AMP 로그 파싱
2. `services/ai_dispatcher.py` → 선택한 AI 클라이언트 호출
   - Claude: `ai/claude_client.py:analyze()` → `ai/prompts.py:build_simple_prompt()`
   - Groq: `ai/groq_client.py:analyze()`
   - Bedrock: `ai/bedrock_client.py:analyze()`
3. 분석 결과를 DB에 저장 (`POST /api/reports`)

### AI 분석 결과 구조 (`incidents.analysis_result`)

| 키 | 설명 |
|----|------|
| `severity` | 심각도 (CRITICAL / HIGH / MEDIUM / LOW) |
| `title` | 장애 제목 |
| `summary` | 장애 요약 |
| `cause` | 장애 원인 |
| `evidence` | 원인 근거 (로그에서 추출) |
| `affected_components` | 영향받은 컴포넌트 목록 (배열) |
| `impact` | 영향 범위 |
| `priority_actions` | 즉시 조치 사항 목록 (배열) |
| `recommendation` | 재발 방지 권고사항 |

### DB 저장 위치

- `incidents` 테이블 — 로그 파일명·AI 제공사·분석 결과 JSON

---

## 단계 5 — 보고서 생성

**UI:** 이력 탭 > 이력 항목 "보기" > 보고서 타입·AI 선택 > "양식 보고서 생성"

**API:** `POST /api/reports/{report_id}/generated`  
  (`use_template_file: true` 전달 시 양식 파일 기반 생성)

### 참조하는 정보

```
incidents.analysis_result       ← 단계 4에서 저장된 로그 분석 결과
synthesis_history.content       ← 단계 3에서 생성된 최신 종합 분석
report_type_templates.file_bytes ← 단계 1에서 등록된 원본 양식 파일
```

### 처리 흐름

1. 원본 양식 파일 바이트를 파싱하여 텍스트 추출
2. `ai/utils.py:build_fill_report_prompt()` — AI 프롬프트 조립
   - **[작성 지침]**: 제목 평이한 언어 사용, 사실·추론 혼용 금지, 정보 없으면 공란
   - **[AI 분석 결과]**: 단계 4의 분석 결과 (severity, title, summary, cause, evidence, impact, priority_actions, recommendation)
   - **[종합 분석 가이드]**: 단계 3의 synthesis 6개 키 (summary, common_patterns, key_requirements, writing_standards, table_guide, field_guide)
   - **[양식 원문]**: 원본 양식 텍스트
3. AI가 양식의 각 항목을 채운 보고서 텍스트 반환
4. `services/report_file_generator.py:_fill_docx_template()` — 원본 양식의 서식(폰트·정렬·볼드)을 유지하면서 텍스트 교체
   - 불릿 항목 부족 시 단락 자동 복제·삽입
   - 멀티컬럼 표는 실제 데이터 행 수에 맞춰 행 자동 추가
5. 생성된 .docx 파일 바이트를 DB에 저장

### DB 저장 위치

- `generated_reports` 테이블 — 보고서 텍스트·파일 바이트·파일명

---

## 핵심 파일 참조

| 파일 | 역할 |
|------|------|
| [routers/v1_api.py](../routers/v1_api.py) | API 엔드포인트 전체 |
| [services/report_type_analyzer.py](../services/report_type_analyzer.py) | 양식 분석·완료 보고서 분석·종합 분석 프롬프트 |
| [services/report_parser.py](../services/report_parser.py) | .docx/.txt/.md 텍스트 추출 |
| [ai/utils.py](../ai/utils.py) | 보고서 채우기 프롬프트 조립 (`build_fill_report_prompt`) |
| [ai/prompts.py](../ai/prompts.py) | 로그 분석 프롬프트 (`build_simple_prompt`) |
| [services/report_file_generator.py](../services/report_file_generator.py) | 원본 서식 보존 .docx 생성 |
| [db/sqlite_repo.py](../db/sqlite_repo.py) | SQLite DB 조회·저장 |

---

## 종합 분석이 보고서 품질에 미치는 영향

종합 분석 없이 생성 시에도 단계 4의 로그 분석 결과만으로 보고서를 채울 수 있지만, 종합 분석이 있을 때 아래 항목이 추가로 적용됩니다.

| 종합 분석 없음 | 종합 분석 있음 |
|--------------|--------------|
| AI 분석 결과만으로 채움 | 팀 표기 규칙(날짜·어조·수치) 준수 |
| 표 행 수 불확실 | 표 열 구성·행 확장 기준 명확 |
| 항목 누락·추가 가능성 있음 | 항목별 필수/선택·생략 조건 반영 |

**권장:** 같은 양식의 완료 보고서를 3건 이상 등록하고 종합 분석을 실행한 뒤 보고서를 생성하면 가장 높은 품질의 결과를 얻을 수 있습니다.
