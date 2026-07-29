# 보고서 양식 관리 (New) 설계 문서

기존 "보고서 타입 관리" 기능을 처음부터 새로 구현한 버전. 모든 산출물에 `_new` 접미사를 붙여 기존 구현과 구분한다. 아직 정식 서비스 이전 단계라 하위호환 없이 트레이드오프하여 새로 설계했다.

## 1. 배경 및 목표

기존 구현(`services/report_type_analyzer.py`, `routers/v1_api.py`, `static/index.html` "관리" 탭)에는 세 가지 만성 문제가 있었다.

1. **AI 응답 파싱 취약성** — AI에게 "JSON 텍스트로 답하라"고 프롬프트로 요청하면, 응답 본문에 `11:59` 같은 HH:MM 시각이나 `레이블 :` 콜론이 섞일 때 모델이 이를 JSON key-value 구분자로 오인해 구조를 깨뜨렸다.
2. **프론트 중복 구현** — 드래그앤드롭 업로드 영역이 3벌 독립적으로 구현되어 동일 버그가 반복 발생(커밋 `6320f09`).
3. **개방형 항목 추출로 인한 밀림** — 양식에서 AI가 "임의로 찾아낸" 항목을 자유 텍스트 레이블로 추출하다 보니, 실제 생성 시에도 AI가 자유 텍스트 전문을 반환하고 그 줄 수를 세어 원본 문서 단락에 순서대로 대응시켰다. AI가 특정 섹션에서 예상보다 많거나 적은 줄을 쓰면 그 지점부터 모든 후속 단락이 밀려서 채워졌다 (실제로 "참고: 유사 과거 사례" 자리에 "즉시 조치 사항" 내용이 들어가는 현상으로 확인됨).

**트레이드오프 원칙**: 정식 서비스 이전이므로 마이그레이션 부담 없이 DB 스키마·백엔드·프론트를 전부 새로 설계한다.

**핵심 목표**: ① AI 응답을 raw JSON 텍스트가 아니라 tool_use(강제 함수 호출) 구조화 출력으로 받아 콜론/시각 파싱 버그를 원천 차단하고, ② 양식 분석 대상을 "우리가 실제로 채울 수 있는 고정된 23개 캐노니컬 필드"로 좁혀 밀림 문제를 구조적으로 없앤다.

## 2. 전체 흐름

```
[1] 양식 등록          → report_types_new
        │  (AI가 23개 캐노니컬 필드의 사용 여부·위치를 분석)
        ▼
[2] 완료 보고서 등록   → completed_reports_new
        │  (AI가 사용된 필드별 실제 작성 내용 추출)
        ▼
[3] 종합 분석 실행     → synthesis_history_new
        │  (완료 보고서 누적 반영, 필드별 작성 스타일 정교화)
        ▼
[4~5] 실제 보고서 생성 (테스트 엔드포인트로 검증됨, static/report_type_analyzer_test.html)
        AI가 필드별 값을 구조화 출력 → 원본 양식에 라벨 검색으로 대체
```

프론트엔드는 단계형 마법사(wizard) UI: 신규 타입은 순서 강제, 기존 타입은 자유 이동.

## 3. 데이터 계약 — 23개 캐노니컬 필드

`services/sample_template_generator.py`의 `CANONICAL_FIELDS`(`REPORT_BODY_FIELDS` 12 + `RAG_CONTEXT_FIELDS` 7 + `META_FIELDS` 4)가 시스템 전체의 **단일 소스**다. `report_type_analyzer_new.py`·`report_content_filler_new.py`가 이 목록을 그대로 import해서 쓴다.

```
REPORT_BODY_FIELDS (12): title, summary, severity, error_type, incident_time, error_location,
                          cause, evidence, affected_components, impact, priority_actions, recommendation
RAG_CONTEXT_FIELDS (7):  rag_context.title/cause/resolution/severity/created_at/resolved_at/guide_links
META_FIELDS (4):         log_filename, ai_provider, created_at, server_metrics
```

이 23개 **밖의** 항목(양식에만 있는 고유 지표 등)은 시스템이 채울 데이터가 없으므로 분석·생성 대상에서 제외한다 — 원본 문서에 그대로 남는다.

`services/sample_template_generator.py`는 이 23개 필드를 `{{field}}` 플레이스홀더로 채운 스타터 템플릿(md/docx, KBFGText 폰트 적용)을 생성해 다운로드할 수 있게 한다 (`GET /api/report-management-new/sample-template?format=md|docx`, 프론트 헤더의 "📋 분석 데이터" 팝오버에서 다운로드). 사용자는 이를 받아 조직 서식에 맞게 다듬어 1단계에 업로드하는 흐름을 권장한다. CONFIDENTIAL 배너·제목·"보고 일시｜심각도｜분석 시스템" 메타 줄·구분선으로 된 헤더와 "보고 책임·배포 제한·면책 문구" 푸터로 본문(23개 필드 목록)을 감싼다 — 이 구조는 4~5단계 PDF 렌더러(`_text_to_pdf`)가 이미 인식하는 패턴(CONFIDENTIAL 배너, 제목/부제, `｜` 메타 줄, `---` 구분선, 면책 문구)과 정확히 맞아떨어져 렌더링 코드 변경 없이 KB 스타일로 그려진다.

### `{{%name%}}` — 캐노니컬 필드가 아닌 시스템 값

"보고 일시"처럼 23개 데이터 계약에 없지만 보고서 생성 시점에 항상 결정되는 값은 `{{field}}`와 구분되는 `{{%name%}}` 문법으로 표기한다. `created_at`(META_FIELDS, "분석 생성 시각" — 로그 분석이 수행된 시각)과는 별개 개념이다: "보고 일시"는 **이 보고서 문서 자체가 지금 생성되는 시점**이라 분석 시각과 다를 수 있다(분석은 며칠 전에 했는데 오늘 보고서만 다시 뽑는 경우 등).

- `report_file_generator_new.py:_system_values()`가 `{"datetime": "YYYY-MM-DD HH:MM"}`(현재 시각)을 반환 — 필요해지면 이 딕셔너리에 항목을 추가하면 된다.
- `_fill_docx_template_new()`/`_fill_text_template_new()` 둘 다, 캐노니컬 `{{field}}` 치환 뒤에 `{{%name%}}`도 동일한 "모든 occurrence 치환" 방식으로 채운다. `field_usage`의 "사용 여부"와 무관하게 항상 시도하고, 템플릿에 없어도 경고하지 않는다(선택적 값이므로).

## 4. DB 스키마 (`_new` 3테이블)

기존 4테이블(`report_types`/`report_type_templates`/`completed_reports`/`synthesis_history`) 중 type↔template은 항상 1:1이므로 병합해 3테이블로 축소.

```sql
CREATE TABLE IF NOT EXISTS report_types_new (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    template_filename TEXT NOT NULL,
    template_file_bytes BLOB NOT NULL,
    template_file_mime TEXT NOT NULL,
    purpose TEXT DEFAULT '',
    requirements TEXT NOT NULL DEFAULT '[]',   -- 1단계 field_usage(23개, 캐노니컬 순서 고정) JSON
    notes TEXT DEFAULT '',
    audience TEXT NOT NULL DEFAULT 'general',  -- "general" | "executive" (4~5단계 AI 경로 전용)
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS completed_reports_new (
    id TEXT PRIMARY KEY,
    type_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_bytes BLOB NOT NULL,
    file_mime TEXT NOT NULL,
    is_mismatched INTEGER NOT NULL DEFAULT 0,
    mismatch_reason TEXT DEFAULT '',
    is_synthesized INTEGER NOT NULL DEFAULT 0,
    analysis TEXT NOT NULL DEFAULT '{}',
    uploaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS synthesis_history_new (
    id TEXT PRIMARY KEY,
    type_id TEXT NOT NULL,
    based_on_count INTEGER NOT NULL,
    content TEXT NOT NULL,   -- field_styles(사용된 필드 순서 고정) + table_guide JSON
    created_at TEXT NOT NULL
);
```

`requirements` 컬럼명은 레거시에서 그대로 가져온 이름이지만, 실제로는 "이 양식이 23개 캐노니컬 필드를 어떻게 쓰는지"(`field_usage`)를 담는다 — 컬럼 리네임은 하지 않음(순수 저장용 이름, 실익 대비 변경 범위가 큼).

리스트 조회는 블롭 컬럼을 제외한 SELECT로 처리(`improvements` 조회 패턴, `db/sqlite_repo.py:763-776` 참고). CRUD 메서드 목록은 `db/sqlite_repo.py`/`db/base.py`의 `_new` 접미사 메서드 참고.

## 5. 1단계 — 양식 분석 (`services/report_type_analyzer_new.py:analyze_template_new`)

**AI가 아니라 문자열 검색으로 결정론적으로 판별한다.** 스타터 템플릿(`sample_template_generator.py`)은 각 캐노니컬 필드를 `{{field}}` 리터럴 플레이스홀더로 심어두고, 사용자는 이 마커를 유지한 채 주변 레이블 텍스트·서식만 자유롭게 커스터마이즈해 실제 조직 양식으로 만든다는 것이 전제다. 4~5단계 렌더러(`report_file_generator_new.py`)도 값을 넣을 위치를 이 `{{field}}` 검색으로 찾으므로, 1단계의 판별도 AI 추측이 아니라 `_detect_field_usage_deterministic()`가 동일한 `{{field}}` 문자열 검색으로 내린다 — 두 단계가 항상 정확히 일치하고, AI가 배열 응답을 누락·오판해 밀리는 misalignment 위험 자체가 없다.

```
field_usage[i] = {
  used: bool,            # 문서 어딘가에 "{{field}}" 리터럴이 있으면 true — 결정론적
  label_text: str,       # 그 줄에서 플레이스홀더를 뺀 나머지 텍스트, 글머리 기호(-,•,: 등) 제거 후 — 결정론적, 표 셀이면 빈 문자열
  description: str,      # 이 항목이 문서 어디에 위치하는지 자연어로 설명 — AI가 label_text를 근거로 작성 (사용자 신뢰감·가독성용)
  is_table_cell: bool,   # 표 행(report_parser.py가 셀을 "|||"로 합친 줄)에서 발견되면 true — 결정론적
}
```
`used`/`label_text`/`is_table_cell`은 렌더링 매칭과 직결되므로 전부 결정론적이고, `description`만 AI가 자연어로 작성한다 — 매칭에 전혀 쓰이지 않는 순수 참고용 텍스트라 여기서 AI가 오배정해도(예: 엉뚱한 문장이 붙어도) 잘못된 위치에 값이 채워지는 사고로는 이어지지 않는다. `submit_template_analysis` tool은 `is_blank_form`/`purpose`/`notes`(단일 값) + `field_descriptions[]`(사용 중인 항목 개수만큼, `index`로 `_place_by_index` 배치)를 함께 요청한다.

**AI description을 다시 도입한 이유(실사용 피드백)**: 처음엔 `description`도 `label_text`와 동일하게(결정론적으로) 채웠으나, "이전 버전(AI가 '문서 최상단 기본 정보 영역의 X 레이블 아래 위치' 식으로 자연어 설명)이 사용자에게 신뢰감을 주고 향후 종합분석에도 유용한 정보가 될 수 있다"는 피드백으로 AI 생성 방식으로 되돌렸다. 다만 매칭에 쓰이는 `used`/`label_text`/`is_table_cell`은 계속 결정론적으로 유지해, description 품질과 무관하게 렌더링 정확성은 그대로 보장된다.

**표 셀의 label_text를 비워두는 이유(실측으로 발견)**: 표의 한 행이 여러 필드의 플레이스홀더를 같이 담는 경우(예: `"{{affected_components}}|||{{impact}}"`), 자신의 플레이스홀더만 제거하고 나머지를 label_text로 삼으면 **다른 필드의 플레이스홀더 문자열이 그대로 남는** 버그가 실제로 재현됐다(`affected_components`의 label_text가 `"{{impact}}"`로 나옴). 표 셀은 어차피 위치를 라벨이 아니라 표 구조(등장 순서)로 결정하므로, 표 셀이면 애초에 컨텍스트 추출을 시도하지 않고 비워둔다(대신 description은 AI가 "문서 하단 표의 좌측 셀" 식으로 채워준다).

**글머리 기호 스트리핑 버그(실측으로 발견)**: 실사용 템플릿이 `"- 근거 자료 : {{evidence}}"`처럼 불릿 목록 형태인 경우, 플레이스홀더만 제거하면 앞뒤에 `-`·`:` 등이 남아 `label_text`가 `"- 근거 자료 :"`나 `"-"`처럼 지저분하게 나오는 문제가 있었다. `_strip_bullet_and_punct()`가 `-`·`•`·`*`·`▶`·`:`·`|` 등 흔한 글머리 기호·구두점을 앞뒤에서 제거하도록 보완했다.

**과거 설계(현재는 폐기)**: 한때는 AI에게 23개 캐노니컬 필드를 번호와 함께 제시하고 `field_usage`를 AI가 직접 판단해 배열로 반환하게 했다. 이 방식은 실제 Groq 호출에서 응답 개수가 21~22개로 어긋나는 경우가 잦았고, 처음엔 "개수가 안 맞으면 전부 폐기", 다음엔 "길이만 맞춰 pad/truncate"로 완화했으나 후자는 "몇 번째가 빠졌는지 알 수 없어 누락 지점 이후 모든 항목이 한 칸씩 밀려 엉뚱한 필드에 엉뚱한 값이 배정"되는, 이 설계 전체의 발단이 된 "밀림" 버그를 AI 응답 재조립 단계에서 그대로 재현했다. 각 항목에 `index`를 AI가 채우게 하고 코드가 `index`로 배치하는 방식(`_place_by_index`)으로 일단 해결했었으나, 최종적으로는 "위치 판별에 AI를 아예 쓰지 않는" 현재 방식으로 대체되어 이 문제 자체가 성립하지 않게 됐다. `_place_by_index`/`index` 패턴은 2~4단계(`field_writing_rules`/`field_styles`/`field_values` — 이들은 "무엇을 쓸지"라는 진짜 판단이 필요해 AI를 계속 쓴다)에는 여전히 남아있다.

## 6. 2단계 — 완료 보고서 분석 (`analyze_completed_report_new`)

1단계에서 `used=true`인 필드만 대상으로, 실제로 어떻게 작성됐는지(`content` 원문 인용) + 향후 작성 규칙(`writing_rule`)을 추출한다. `field_writing_rules[]`도 "사용된 필드 개수·순서"와 정확히 일치하도록 강제(`submit_completed_report_content` tool). 표 셀이 있으면 `table_writing_guide`(열 구성·행 확장 조건·대표 행 예시)도 함께 추출.

## 7. 3단계 — 종합 분석 (`synthesize_incremental_new`)

완료 보고서가 누적될 때마다, 사용된 필드별 **작성 스타일 가이드**(`field_styles`)를 갱신한다. `submit_synthesis` tool 하나로 `summary`/`common_patterns`/`field_styles[]`(사용된 필드 순서 고정)/`table_guide`를 반환한다.

`writing_rule`이 담는 내용 예시(설명용 — 다른 필드에도 같은 관점 적용):
- 날짜·시각 표기 형식 (예: `2026-05-18 20:45:40` → `2026년 05월 18일, 20시 45분`)
- 목록형 항목의 리스트 형식 (번호식 `1. 2. 3.` vs 불릿식 `- `)
- 어휘·뉘앙스 (간결한 문체인지, 높임법·존댓말 포함 문체인지 등)

## 8. 4~5단계 — 실제 생성 (`services/report_content_filler_new.py` + `report_file_generator_new.py`)

**AI 호출** (`ReportContentFillerNew.fill_field_values_new`): `submit_field_values` tool로 사용된 필드 개수·순서와 동일한 `field_values[]`(레이블 제외, 값만)와 `table_rows`(행별 셀 값)를 반환받는다(`index` 필드로 `_place_by_index` 배치 — 2·3단계와 동일 패턴). 종합 분석이 있으면 그 `field_styles`를 프롬프트에 포함해 스타일을 따르게 하고, 없으면 "analysis_result를 깔끔한 문구로 정리"만 요청한다. `log_filename`/`ai_provider`/`created_at`/`server_metrics`/`rag_context`처럼 AI가 추측할 수 없는 결정론적 값은 "이미 알고 있는 값"으로 프롬프트에 명시해 그대로 쓰게 한다. **주의(실측으로 발견)**: 이 "이미 알고 있는 값"에 있는 정보는 그와 정확히 대응하는 항목이 [사용된 항목]에 있을 때만 쓰라고 명시해야 한다 — 그렇지 않으면 대응하는 캐노니컬 필드가 없는 메타 정보(예: 로그 파일명)를 AI가 임의로 다른 필드(예: 근거)의 값 안에 끼워 넣는 현상이 실제로 재현됐다.

**렌더링 — DOCX** (`ReportFileGeneratorNew._fill_docx_template_new`): 값을 원본 문서 몇 번째 단락에 넣을지 **순서로도, 레이블 텍스트로도 추측하지 않는다.** 캐노니컬 필드 키로부터 결정적으로 만들어지는 `{{field}}` 플레이스홀더 문자열을 원본 문서에서 **검색**해 찾고, 그 부분만 값으로 치환한다(문단 전체를 재구성하지 않으므로 주변 레이블 텍스트·서식·공백은 그대로 보존됨). 플레이스홀더가 없는 문단(양식 고유 항목)은 애초에 검색에 걸리지 않으므로 건드리지 않는다 — 이 방식 덕분에 "밀림"이 구조적으로 재발할 수 없다. 원본이 진짜 `.docx`가 아니면(`txt`/`md` 업로드) `_to_generic_docx`로 "레이블: 값" 목록 + 표만 그리는 최소 렌더러를 쓴다.

**렌더링 — PDF** (`ReportFileGeneratorNew._fill_text_template_new` + `_text_to_pdf`): PDF도 **항상 등록된 템플릿을 사용한다** — `use_template_file`은 이제 "템플릿을 쓸지 말지"가 아니라 순수하게 출력 포맷(docx/pdf)만 정한다. 다만 docx처럼 원본 서식을 100% 시각적으로 재현하려면 LibreOffice 같은 외부 변환기가 필요하므로, 대신 레거시(`services/report_generator.py` + `services/report_file_generator.py:_to_pdf`)가 이미 검증한 무의존성 방식을 그대로 따른다:
1. `ReportParser.parse()`로 템플릿(docx/txt/md 무엇이든)을 평탄화된 텍스트로 만든다 — 원본 타입 분기가 필요 없다.
2. `_fill_text_template_new()`가 그 텍스트에서 `{{field}}`를 검색해 치환한다(DOCX 경로와 동일한 원칙). 표는 `report_parser.py`가 셀을 `"|||"`로 합친 한 줄로 표현하므로, 표 플레이스홀더가 있는 줄을 찾아 `table_rows` 행 수만큼 복제하며 각 줄의 플레이스홀더를 해당 행 값으로 바꾼다(DOCX `_fill_table`의 행 확장을 텍스트 줄 단위로 구현한 것).
3. `_text_to_pdf()`가 치환된 텍스트를 줄 단위로 그린다 — 첫 줄은 제목으로, `"|||"` 연속 줄은 표 블록으로, 나머지는 문단/불릿/번호 목록으로.

**트레이드오프**: 원본 docx의 폰트·굵기 등 런(run) 단위 서식은 텍스트로 평탄화하는 과정에서 사라진다(진짜 문서 변환기가 아니므로 당연한 대가). 대신 새 의존성 없이, 캐노니컬 필드 값은 정확히 제자리에 들어가고 가독성 있게 렌더링된다. 원본 템플릿을 파싱하지 못하는 예외적 경우에만 `_to_generic_pdf`(필드 배열 나열, 템플릿 무시)로 내부적으로 최종 폴백한다 — 사용자에게 노출되는 선택지가 아니라 안전망이다.

값이 없는 필드는 AI 프롬프트 지시(`- [분석 내용 없음]`)로 통일 표기한다.

**표의 열 순서 — CANONICAL_FIELDS 선언 순서가 아니라 실제 물리적 열 순서를 따른다(실측으로 발견)**: `used_table_fields(field_usage)`는 표 셀로 판별된 캐노니컬 필드를 CANONICAL_FIELDS 선언 순서(예: `summary`가 `incident_time`보다 앞)로 반환했었는데, 실사용 템플릿의 표는 물리적 좌→우 순서가 그와 다를 수 있다(예: "일자(incident_time)|시간|발생경과(summary)"). 이 선언 순서를 그대로 AI에게 "표 열 구성"으로 알려주면, AI는 그 순서로 `table_rows`를 채우지만 렌더러는 표의 **물리적 열 순서**대로 채우므로 열이 뒤바뀐다(실측: `summary` 값이 "일자" 열에, `incident_time` 값이 "시간" 열에 들어감). 문단 매칭에서 이미 해결한 "선언 순서 대신 실제 문서 위치를 근거로 삼는다"는 원칙을 표 열에도 적용해 해결했다:
- `_detect_field_usage_deterministic()`가 표 셀 필드마다 플레이스홀더가 속한 행을 `"|||"`로 분리해 몇 번째 셀(0-based)에 있는지 `table_column_index`로 기록.
- `used_table_fields()`가 이 `table_column_index` 오름차순으로 정렬해 반환 — `_format_table_fields()`(AI 프롬프트)와 라우터의 `table_columns` 생성이 자동으로 물리적 순서를 따르게 됨.
- 렌더러 `_fill_table()`도 `table_column_indices`(라우터가 `table_column_index`로 구성해 전달)를 받아, `table_rows`의 각 열 값을 그 물리적 열 인덱스에 배치 — 표에 캐노니컬 필드가 없는 "빈 열"(위 예의 "시간")이 중간에 있어도 값이 밀리지 않고, 매핑되지 않은 열은 원본 내용 그대로 두고 건드리지 않는다(문단과 동일한 "비매핑 콘텐츠 보존" 원칙).

**부수적으로 발견한 사전 존재 이슈(이번 범위 밖)**: 표 셀은 문단과 달리 플레이스홀더 부분만 치환하는 게 아니라 셀 전체 텍스트를 값으로 덮어쓴다(`_set_cell_text`) — 그래서 `"{{incident_time}}\n%Y%m%d"`처럼 플레이스홀더 옆에 형식 힌트가 함께 있는 셀은 힌트 텍스트가 통째로 사라진다. 문단 수준(플레이스홀더만 치환, 나머지 보존)과의 이 비대칭은 이번 열 순서 수정 범위 밖이라 남겨둔다.

**문단 안에 소프트 줄바꿈이 있으면(`report_parser.py`)**: 표 셀 안에 `<w:br/>` 등 소프트 줄바꿈이 있으면 `.text`에 개행 문자가 섞여, 그 행 전체를 `"|||"`로 합친 한 줄이 개행 지점에서 둘로 쪼개지며 뒤 셀들의 `"|||"` 구분자가 별도의 줄로 떨어져 나가 표 열 순서를 알 수 없게 되는 문제가 실측으로 확인됐다(`ReportParser._iter_docx_texts`가 셀·단락 텍스트의 개행을 공백으로 치환하도록 수정해 해결).

### AI 없이도 항상 생성됨 — 결정론적 폴백 (`fill_field_values_deterministic`)

레거시(`routers/v1_api.py` 517~547행, `services/report_generator.py`)는 AI가 아예 연결되지 않았거나 AI 호출이 실패해도, `analysis_result` 값을 템플릿의 `{field}`(홑중괄호) 자리에 `str.format()`으로 직접 대입해 항상 보고서를 만들어냈다. `report_management_new`도 동일한 보장을 제공한다.

- `ReportContentFillerNew.fill_field_values_deterministic(field_usage, analysis_result, incident_meta)` — `fill_field_values_new`와 동일한 `{"field_values":[...], "table_rows":[...]}` shape을 AI 호출 없이 만든다.
- `_deterministic_value_for_field(field_key, analysis_result, incident_meta)`가 필드 키에 따라 원본 값을 그대로 꺼낸다: `rag_context.*`는 `incident_meta["rag_context"][0]`에서, META_FIELDS(`log_filename`/`ai_provider`/`created_at`/`server_metrics`)는 `incident_meta`에서, 나머지(REPORT_BODY_FIELDS)는 `analysis_result`에서. 리스트 값은 레거시와 동일한 포맷 관례로 줄바꿈 결합(`priority_actions`는 번호 목록, 그 외는 불릿). 스타일(날짜 포맷·문체 등)은 반영하지 않고 원본을 그대로 옮긴다는 점만 AI 경로와 다르다.
- 표 셀은 `_build_deterministic_table_rows()`가 채운다: 표 필드 중 리스트 값을 가진 필드(예: `affected_components`)의 최대 길이를 행 수로 삼고, 그 필드는 인덱스별 값을, 스칼라 필드(예: `impact`)는 모든 행에 동일한 값을 반복한다.
- 라우터(`test_generate_report`)는 이제 `ai_provider`를 더 이상 필수로 요구하지 않는다. `ai_provider`+API 키가 있으면 `fill_field_values_new`(AI)를 `try`로 시도하고, 없거나 예외가 나면 `fill_field_values_deterministic`으로 폴백한다. 이를 위해 `ReportContentFillerNew._call_ai_tool`의 내부 예외 삼킴(실패 시 `_NO_DATA`로 채운 빈 결과를 조용히 반환하던 동작)을 제거했다 — 그 로컬 폴백은 이제 "실제 값이 채워진" 라우터 레벨 폴백보다 못하므로, 예외를 그대로 전파해 라우터가 잡도록 한다.

### 독자 대상(`audience`) — 비IT 임원·경영진용 쉬운 설명

`report_types_new.audience`("general" 기본 | "executive")는 1단계 등록 시 타입별로 고정 설정하는 속성이다. `executive`면 `_build_fill_prompt()`가 작성 지침에 "전문 IT 용어를 쉬운 말로 풀어쓰라"는 지시를 추가한다 — 종합 분석의 문체·형식 지침(`style_instruction`)과는 독립적인 축이라 함께 적용된다(존댓말 + 쉬운 설명 동시 가능).

이 기능은 **AI가 실제로 문장을 다시 쓰는 `fill_field_values_new` 경로에서만** 동작한다. `fill_field_values_deterministic`(AI 미연결/실패 시 폴백)은 `analysis_result` 원본 값을 그대로 옮기므로 전문 용어가 그대로 남는다 — AI 없이는 용어 순화 자체가 불가능하므로 당연한 한계로 받아들인다.

### PDF 렌더링 — 레거시 `_to_pdf`를 그대로 이식 (`_text_to_pdf`)

레거시 `services/report_file_generator.py:_to_pdf()`는 자유 텍스트(마크다운/DEFAULT_TEMPLATE)를 파싱해 H1~H3 헤더·표 자동 높이 계산·수평 구분선·인용 블록·불릿/번호 목록·CONFIDENTIAL 배너·메타 정보 줄·HTML 정리(`_clean_html_for_pdf`)까지 갖춘, 이미 검증된 렌더러다. 실사용 템플릿이 "레이블: {{field}}" 단순 구조를 넘어 HTML+마크다운이 섞인 훨씬 풍부한 문서일 수 있음이 실측으로 확인되어(예: `<div>`/`<h1>`/`<code>` 태그, 진짜 마크다운 `|...|` 표, `##`/`###` 헤더), 축소판 대신 레거시 `_to_pdf`를 **그대로** `_text_to_pdf`로 이식했다(margins 22/28/22, PURPLE/GRAY/DARK 색상 등 레거시 고유 값 포함).

- `_clean_html_for_pdf()`도 레거시 그대로 이식 — HTML 태그 제거, 엔티티 언이스케이프, 마크다운 볼드 제거, Python list 리터럴을 불릿로 변환.
- report_parser.py 고유 규칙인 `"|||"`(docx 표를 한 줄로 평탄화)만 추가로 판별한다 — 진짜 마크다운 표(`|`로 줄 시작)와는 서로 겹치지 않아 둘 다 지원된다.
- **실측으로 발견한 버그 3건도 함께 수정**: (1) 같은 필드의 플레이스홀더가 문서에 여러 번 나오면(예: 상단 요약 + 하단 상세 표에 모두 `{{severity}}`) 기존엔 첫 번째만 채우고 끝났다 — `.format()`처럼 발견되는 모든 곳을 채우도록 `_fill_text_template_new`/`_fill_docx_template_new` 둘 다 수정. (2) HTML 정리 누락으로 `<div>` 등 태그가 그대로 텍스트로 렌더링되던 문제. (3) 레거시의 "메타 정보 줄" 판별 분기(`'분석 일시'`/`'로그 파일'`/`'분석 AI'`/`'심각도'`/`'보고 일시'` 키워드가 줄 안에 부분 문자열로 하나라도 있으면 중앙 정렬 회색으로 렌더링)가, 레거시의 한 줄짜리 고정 헤더를 감지하려던 것인데 캐노니컬 필드 레이블("유사 사례 심각도:", "로그 파일명:" 등)이 이 키워드를 우연히 부분 문자열로 포함해 일반 본문 줄까지 오탐되는 문제가 실측으로 확인됐다 — 이 분기를 제거했다(우리 메타 줄은 `"｜"` 판별 분기가 이미 정확히 처리하므로 잃는 기능 없음).
- `_to_generic_pdf`(필드 배열만 나열하는 최소 렌더러, `sf`/`hrule`/`render_value`/`render_table` 헬퍼 공유)는 템플릿 텍스트를 아예 못 만든 예외적 경우에만 쓰이는 내부 안전망으로 남아 있다.

**과거 설계(현재는 폐기)**: 한때는 1단계 AI가 뽑은 `label_text`(레이블 원문)로 문단을 검색해 찾고, 그 문단 전체를 `f"{label_text} {value}"`로 재구성했다. 실사용 템플릿(스타터 템플릿을 커스터마이즈해 `{{field}}` 마커를 유지한 실제 양식)으로 검증한 결과, 레이블 주변 공백·정렬용 다중 공백(`"제     목 :"` 같은) 등을 AI가 실제 문서와 완전히 동일하게 재현하지 못하면 매칭이 실패하거나, 성공해도 문단을 통째로 새로 쓰면서 원본의 미묘한 서식이 사라지는 문제가 있었다. `{{field}}` 플레이스홀더는 AI 관여 없이 코드가 결정적으로 만들 수 있는 문자열이라 이 문제가 아예 성립하지 않는다.

**검증용 엔드포인트**: `POST /api/report-management-new/test/generate` (`static/report_type_analyzer_test.html`) — `generated_reports_new` 같은 저장 테이블 없이 파일을 바로 응답으로 반환하는 비영속 테스트 경로.

## 9. AI 호출 공통 패턴

Provider별 tool_choice 강제 방식은 모든 서비스(`report_type_analyzer_new.py`, `report_content_filler_new.py`)가 동일하게 자체 구현한다 (파일 간 소규모 중복은 허용 — 기존 파일을 건드리지 않기 위함).

| Provider | 방식 |
|---|---|
| Claude | `tools=[...]`, `tool_choice={"type":"tool","name":"..."}` |
| Bedrock | `toolConfig.tools[].toolSpec`, `toolConfig.toolChoice={"tool":{"name":"..."}}` |
| Groq | `tools=[...]`, `tool_choice={"type":"function","function":{"name":"..."}}` |
| Ollama | 미지원 (로컬 모델 tool calling 신뢰도 낮음, provider 선택지에서 제외) |

`_call_ai_tool()`이 tool_use 응답의 `input`(Claude)/`toolUse.input`(Bedrock)/`function.arguments`(Groq, `json.loads` 1회)을 그대로 dict로 반환한다 — 마크다운 펜스 제거나 `json_repair` 복구가 필요 없다. Groq(llama-3.3-70b)는 TPM 12,000 제한이 있어 항목이 매우 많은 양식은 413 에러가 날 수 있다(별개의 요금제 제약).

## 10. API 명세 (`routers/report_management_new.py`, prefix `/api/report-management-new`)

| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/sample-template` | 스타터 템플릿 다운로드 (`?format=md\|docx`) |
| POST | `/types` | 양식 등록 (multipart: name, file, ai_provider) |
| GET | `/types` | 타입 목록 |
| GET | `/types/{id}` | 타입 상세 (완료보고서·최신 종합분석 포함) |
| PATCH | `/types/{id}/name` | 타입명 수정 |
| DELETE | `/types/{id}` | 타입 삭제 (cascade) |
| GET | `/types/{id}/template/download` | 양식 원본 다운로드 |
| POST | `/types/{id}/completed-reports` | 완료보고서 등록+분석 |
| GET | `/completed-reports/{id}/download` | 다운로드 |
| DELETE | `/completed-reports/{id}` | 삭제 |
| POST | `/completed-reports/{id}/synthesize` | 종합분석 실행 |
| DELETE | `/types/{id}/synthesis` | 종합분석 이력 삭제 |
| POST | `/test/generate` | (검증용) 실제 생성 테스트, 비영속. `ai_provider` 선택 사항 — 없거나 실패 시 결정론적 폴백 |

`GET /api/available-providers`(기존 `routers/v1_api.py`)는 그대로 재사용.

## 11. 프론트엔드 구조

- `static/report_management_new.html` — `chat.html` 분리 패턴 재사용(`app.py`의 `GET /report-management-new`). 좌측 타입 목록 + 우측 단계형 마법사(`[1.양식등록]→[2.완료보고서등록]→[3.종합분석]`). 헤더의 "📋 분석 데이터" 팝오버에 23개 필드 설명 + 샘플 템플릿 다운로드 버튼. 공용 드래그앤드롭 컴포넌트 `initDropZone()`으로 업로드 통합(기존 3중복 버그 재발 방지).
- `static/report_type_analyzer_test.html` — 4~5단계(실제 생성) 검증 전용 테스트 페이지. 인시던트·타입·AI 선택 후 PDF/DOCX 생성 결과를 바로 다운로드.

## 12. 알려진 한계 / 향후 과제

- 표는 "문서 내 논리적 표 1개"만 가정한다 (여러 표가 있으면 첫 번째만 채움).
- 원본 양식에 `{{field}}` 리터럴 플레이스홀더가 실제로 남아있어야 매칭된다 — 사용자가 스타터 템플릿을 커스터마이즈하면서 마커 자체를 지워버리면 해당 필드는 채워지지 않고 조용히 건너뛴다(경고 로그만 남음). 1단계 분석도 같은 검색 방식이라 등록 시점에 `used: false`로 미리 알 수 있다.
- 플레이스홀더와 값이 같은 문단(한 줄) 안에 있는 구조를 가정한다 — 플레이스홀더와 그 값이 서로 다른 줄/셀에 있는 복잡한 레이아웃은 지원 범위 밖.
