from __future__ import annotations
import json


TEMPLATE_ANALYSIS_PROMPT = """당신은 보고서 양식 분석 전문가입니다.
아래 문서를 분석하세요.

먼저 이 문서가 빈 양식(작성되지 않은 템플릿)인지, 이미 내용이 작성된 완료 보고서인지 판단해주세요.
JSON 형식으로만 응답하세요. 다른 텍스트는 포함하지 마세요.

{{
  "is_blank_form": true,
  "purpose": "이 보고서의 목적과 용도 (1~2문장)",
  "requirements": [
    {{
      "field": "항목명",
      "description": "이 항목을 채우기 위해 필요한 정보 및 입력 형식. 플레이스홀더·구조적 형식이 있다면 어떤 내용을 어떤 형식으로 입력해야 하는지 구체적으로 명시할 것 (번호 항목 수, 서브 불릿 여부, 고정 레이블 등 포함)",
      "input_format": "입력 형식 힌트 (예: YYYYMMDD 날짜, 자유 텍스트, 선택값 등)",
      "is_table_cell": false,
      "table_fill_guide": "표 셀인 경우 어떤 내용을 어떻게 채워야 하는지 구체적인 작성 지침 (표 셀이 아니면 빈 문자열)"
    }}
  ],
  "notes": "구조적 작성 규칙 이외의 추가 분석 내용 (없으면 빈 문자열)"
}}

판단 기준:
- 항목값이 대부분 비어있거나 예시/안내 문구만 있으면 is_blank_form: true
- 실제 사건·날짜·이름 등 구체적인 내용이 작성되어 있으면 is_blank_form: false

플레이스홀더 형식 인식 기준 (input_format 결정에 사용):
- yyyymmdd, YYYYMMDD, yyyy-mm-dd, yyyy/mm/dd, yy.mm.dd 등 → "날짜 (YYYY-MM-DD 형식)"
- yyyy-mm-dd hh:mm, yyyymmdd hhmm 등 날짜+시간 조합 → "날짜+시각 (YYYY-MM-DD HH:MM 형식)"
- xxxx, XXXX, ______, ○○○○, [ ] 등 채우기를 암시하는 기호/반복 문자 → "자유 텍스트"
- N명, N건, N개 등 숫자 자리 표시 → "숫자"
- 홍길동, 담당자명, 성명 등 사람 이름을 암시하는 예시 → "담당자 이름"
- 팀명, 부서명 등 조직 단위를 암시하는 예시 → "팀/부서명"
- ①②③ 또는 번호가 매겨진 빈 항목 → "목록 항목 (번호 순으로 작성)"
- 그 외 패턴은 문맥을 보고 가장 적합한 입력 형식을 추론하여 기술

항목 구조 파악 기준 (description에 반드시 포함):
- ★ 문서 제목이 별도 단락으로 존재하면 requirements의 첫 번째 항목으로 반드시 추출
  field: "문서 제목", input_format: "자유 텍스트 (고정값)", description에 실제 제목 텍스트를 명시
  (기관명·헤더·구분선은 제목이 아님 — 제목은 보고서 목적을 나타내는 단락)
- '- 레이블: 값' 형태의 단락(예: '- 대상: xxxx', '- 영향: xxxx')은 레이블명을 description에 명시
  (예: "'- 대상:' 레이블 뒤에 오류 대상 시스템·기능을 기재")
- 번호 항목(1), 2) 등)이 있는 필드는 description에 총 항목 수를 명시
  (예: "번호 항목 3개(1), 2), 3))로 구성")
- 번호 항목 아래 '-' 서브 불릿이 있으면 description에 명시
  (예: "각 번호 항목 아래 '-' 불릿으로 세부 내용 기술")
- 번호 항목 앞에 번호 없는 intro 설명 단락이 있으면 description에 명시
  (예: "첫 줄에 요약 설명 후 1), 2) 번호 항목으로 원인을 세분화")
- 번호·레이블 항목 바로 아래에 텍스트 없이 비어있는 단락이 있으면 자유 텍스트 입력 슬롯으로 인식하여
  description에 명시 (예: "1) 항목 레이블 아래 자유 텍스트 입력 슬롯 1개")

표(테이블) 셀 분석 기준 (is_table_cell, table_fill_guide):
- 문서에 표가 포함된 경우 각 데이터 셀을 별도 requirements 항목으로 추출
- is_table_cell: true로 표시하고, 해당 셀의 레이블(행·열 헤더)을 field에 기재
- table_fill_guide: 이 셀에 어떤 데이터를 어떤 기준으로 채워야 하는지 구체적으로 기술
  (예: "장애 발생 시각을 YYYY-MM-DD HH:MM 형식으로 입력", "영향받은 시스템 컴포넌트를 쉼표로 구분하여 나열")
- 레이블(항목명) 셀은 requirements에 포함하지 않음
- 동일 날짜·값이 반복되는 열에서 셀 병합이 감지되면(같은 날 여러 행 중 일부 행의 해당 셀이 비어있는 경우)
  해당 열의 table_fill_guide에 반드시 명시: "동일 [열명] 연속 행은 첫 행에만 값을 입력하고 이후 행은 빈 값으로 출력"
  (이 규칙은 notes가 아닌 table_fill_guide에 직접 기재)

[문서 내용]
{content}"""


COMPLETED_REPORT_SUMMARY_PROMPT = """당신은 IT 장애 보고서 분석 전문가입니다.
다음은 "{type_name}" 보고서 타입의 완료 보고서입니다.

[원본 양식 요구사항]
{requirements}

[완료 보고서 내용]
{content}

아래 JSON 형식으로만 분석 결과를 응답해주세요. 다른 텍스트는 포함하지 마세요.

{{
  "summary": {{
    "error_type": "오류 유형 분류 (예: DB 연결 오류, 메모리 부족, 네트워크 오류 등)",
    "incident_time": "보고서에서 추출한 오류 발생 추정 시각 (YYYY-MM-DD HH:MM 형식, 확인 불가 시 빈 문자열)",
    "report_date": "보고서에서 추출한 보고일 (YYYY-MM-DD 형식, 확인 불가 시 빈 문자열)",
    "brief": "이 보고서가 다루는 오류와 조치 결과를 2~3문장으로 간략 요약"
  }},
  "error_analysis": {{
    "direct_cause": "직접 원인 — 어떤 컴포넌트·코드·설정에서 어떤 오류가 발생했는지 기술적 원인을 구체적으로 기술",
    "root_cause": "근본 원인 — 직접 원인 배경의 구조적·환경적·프로세스적 원인 (왜 그 오류가 발생할 수 있었는지)",
    "impact": "영향도 — 영향받은 시스템·서비스·사용자·데이터 범위와 지속 시간을 구체적으로 기술",
    "immediate_action": "즉시 조치 — 오류 발생 후 즉시 수행한 긴급 복구·완화 조치 내용",
    "prevention": "재발 방지 — 근본 원인 해소를 위한 기술적·프로세스적 중장기 개선 방안"
  }},
  "is_mismatched": false,
  "mismatch_reason": ""
}}

판단 기준:
- is_mismatched: 아래 경우에만 true로 판단한다.
  · 문서의 목적 자체가 완전히 다른 경우 (예: 회의록, 구매요청서, 장애와 무관한 문서 등)
  · 동일 회사·부서의 보고서라도 완전히 다른 양식 계열인 경우
  · 다음은 true가 아닌 false로 판단한다 (같은 양식의 변형·간소화 버전으로 허용):
    - 일부 선택 항목이 생략된 경우 (결함 건수, 영향도 등 상황에 따라 기재 안 할 수 있음)
    - 원본 양식의 □ 섹션들이 번호 구조(1. 2. 등) 아래 묶여 있는 경우
    - 섹션 제목이 원본과 약간 다르게 표기된 경우 (예: '오류원인' vs '오류 원인 및 조치사항')
    - 표 행 수나 불릿 수가 원본보다 많거나 적은 경우"""

COMPLETED_REPORT_CONTENT_PROMPT = """당신은 IT 장애 보고서 작성 전문가입니다.
이미 완료된 보고서를 분석하여, 당신이 다음에 동일 유형의 보고서를 자동 작성할 때 참조할 항목별 작성 내용·규칙을 도출해야 합니다.
다음은 "{type_name}" 보고서 타입의 완료 보고서입니다.

[원본 양식 요구사항]
{requirements}

[완료 보고서 내용]
{content}

아래 JSON 형식으로만 분석 결과를 응답해주세요. 다른 텍스트는 포함하지 마세요.

⚠️ JSON 문자열 안전 규칙 (반드시 준수):
content, standard, writing_rule 등 모든 문자열 필드에 'HH:MM' 시각(예: 11:59, 10:20)이나 레이블(예: '오류사항 :')이 포함되어 있어도 반드시 하나의 연속된 JSON 문자열로 작성해야 합니다.
[절대 금지] "standard": "...(예: 19:00.", "10": 20, "11": 59, ...}}
[올바른 형식] "standard": "...(예: 19:00., 10:20., 11:59.)\n④ 다음 항목..."
숫자:숫자 패턴(예: 10:20, 11:59)을 JSON 키-값으로 절대 분리하지 마세요. 특히 writing_standards의 standard 필드에 날짜·시각 예시를 나열할 때 주의하세요.

{{
  "report_content": {{
    "title_naming_rule": "이 보고서 제목에서 도출된 네이밍 규칙 — 향후 동일 유형 보고서 제목 자동 작성 시 따라야 할 패턴 (예: '[시스템명] 오류명 및 조치현황보고', '오류 유형 + 조치 키워드 조합' 등 실제 제목을 근거로 구체적으로 기술)",
    "field_writing_rules": [
      {{
        "field": "항목명",
        "content": "이 완료 보고서에서 실제로 작성된 내용 (원문 그대로 인용. 불릿('-')·번호 기호·줄바꿈을 포함한 구조를 변경하지 말 것. 요약·재구성·번호 부여 절대 금지. 주의: 원문에 시각 표기 '11:59', 레이블 '오류사항 :' 등 콜론(:)이 포함된 경우, 반드시 하나의 연속된 문자열로 유지해야 한다. 콜론을 JSON 키-값 구분자로 오인하여 문자열을 끊거나 새 키를 생성하는 것은 엄격히 금지)",
        "writing_rule": "향후 이 항목 자동 작성 시 따라야 할 규칙 — 어떤 정보를 어떤 형식·어조·상세 수준으로 기술해야 하는지"
      }}
    ],
    "table_writing_guide": [
      {{
        "table_label": "표 식별 레이블 (예: '조치 현황', '오류 발생 이력' 등 표 제목 또는 위치 설명)",
        "columns": ["열1 헤더", "열2 헤더"],
        "fill_guide": "각 행에 어떤 데이터를 어떤 순서와 형식으로 채워야 하는지 구체적으로 기술",
        "example_row": "이 완료 보고서에서 실제로 입력된 대표 행 예시 (셀 값을 ' | ' 로 구분)"
      }}
    ],
    "added_fields": [
      {{
        "field": "추가된 항목명",
        "reason": "원본 양식 요구사항에 없었지만 이 보고서에 추가된 이유 추론",
        "description": "향후 동일 유형 보고서 자동 작성 시 이 항목에 포함해야 할 정보와 작성 기준"
      }}
    ],
    "removed_fields": [
      {{
        "field": "삭제된 항목명",
        "reason": "원본 양식 요구사항에 있었지만 이 보고서에서 빠진 이유 추론",
        "description": "향후 이 항목이 다시 포함될 경우 작성해야 할 정보와 기준"
      }}
    ],
    "writing_standards": [
      {{
        "aspect": "보고서 전체에 공통 적용되는 횡단 관점 (예: 어조·문체, 날짜·시각 표기 체계, 숫자·단위 표기, 태그 표기 규칙 등). 특정 항목에만 적용되는 규칙은 field_writing_rules.writing_rule에 기재하고 여기에는 포함하지 말 것",
        "standard": "이 보고서 전체에서 파악된 공통 기준 — 향후 동일 유형 보고서 자동 작성 전반에 걸쳐 준수해야 할 규칙"
      }}
    ]
  }}
}}

판단 기준:
- added_fields: 완료 보고서에 있으나 원본 양식 요구사항에 없는 항목 (없으면 빈 배열)
- removed_fields: 원본 양식 요구사항에 있으나 완료 보고서에서 빠진 항목 (없으면 빈 배열)
- field_writing_rules: 원본 양식의 모든 항목에 대해 실제 작성 내용과 향후 자동 작성 규칙을 함께 도출 (항목이 없으면 빈 배열)
- table_writing_guide: 보고서에 포함된 모든 표에 대해 열 구성·작성 방법·실제 입력 예시를 추출 (표가 없으면 빈 배열, 표가 여러 개면 모두 포함)
- writing_standards: 아래 ①②③은 보고서에 해당 내용이 있으면 각각 반드시 1개의 독립 항목으로 생성한다 (절대 생략 불가, 날짜와 시각을 별도 항목으로 분리하지 말고 하나로 통합할 것):
  ① aspect = "날짜·시각 표기 체계": 보고서에서 사용된 모든 날짜/시각 형식을 하나의 항목에 빠짐없이 통합 정리 (표 내 날짜, 본문 날짜, 시각, 범위 표기, 목표일 형식 모두 포함)
  ② aspect = "어조·문체": 종결어미 규칙, 경어체 여부, >>/==> 등 특수 기호 사용 패턴, 인용 표기 방식
  ③ aspect = "수치·단위 표기": 건수 표기 방식, 금액 표기, 추정치 표기(약 N건), 비율·범위 표기, 처리 완료 기준 시각 표기 패턴
  위 3개 항목에 더하여, 보고서에 해당 내용이 있으면 아래 항목도 각각 독립 항목으로 추가 포함 (없으면 생략):
  · 식별자·번호 형식: SRM 번호, 화면 ID, 파일명 등 반복 등장하는 코드/번호 표기 형식
  · 태그 표기 규칙: 대괄호 태그([전산반영], [내부/자동통보] 등) 사용 패턴
  · 메뉴 경로 구분 기호: 계층 구분 방식 (예: ' > ')
  · 기호·강조 표기: >>, ==>, □ 등 특수 기호의 사용 목적과 위치 (어조·문체와 중복 기재 금지)
  · 목표일·기한 표기: 개선 방안 내 완료 기한/목표일 형식 (예: '목표일 : M/DD', '완료, ~M.DD')
  · 조직명·파트명 표기: 조직·파트명 축약형 및 괄호 표기 방식
  위 목록에 없더라도 보고서 전체에 반복 등장하는 공통 표기 관례가 있으면 추가로 추출한다. (없으면 빈 배열)"""



# 종합 분석 공통 컨텍스트 — 3개 병렬 프롬프트가 공유하는 배경 정보
_SYNTHESIS_CONTEXT = """당신은 IT 장애 보고서 자동 생성 전문가입니다.
"{type_name}" 보고서 타입에 새 완료 보고서가 등록되었습니다 (누적 {total_count}건).
이 종합 분석은 향후 AI가 로그 분석 결과를 토대로 보고서를 자동 생성할 때 직접 참조하는 작성 가이드입니다.

[보고서 원본 양식 구조]
목적: {purpose}
항목 목록:
{requirements}
비고: {notes}

[기존 종합 분석 ({prev_count}건 기반)]
{previous_synthesis}

[신규 완료 보고서 분석 내용]
오류 유형: {error_type}
항목별 실제 작성 내용·규칙:
{field_writing_rules}
추가된 항목:
{added_fields}
생략된 항목:
{removed_fields}
표 작성 가이드:
{table_guide}
작성 기준 (횡단 규칙):
{writing_standards}"""

# 1차: 요약·패턴·핵심 요구사항
SYNTHESIS_PROMPT_PART1 = _SYNTHESIS_CONTEXT + """

[지시사항] 위 내용을 바탕으로 아래 3개 항목만 반환하세요. 다른 텍스트나 추가 키는 포함하지 마세요.
- summary: 보고서 타입의 전반적 특성과 주요 장애 유형 2~3문장 요약 (반드시 평문 문자열)
- common_patterns: 누적 보고서에서 반복된 공통 패턴·원인·영향 범위 (반드시 평문 문자열)
- key_requirements: 각 항목을 채우기 위해 로그에서 추출할 정보 명세 (반드시 배열). description은 핵심만 간결하게 기술.

{{
  "summary": "누적 {total_count}건 기반 2~3문장 요약",
  "common_patterns": "반복 패턴·원인·영향 범위",
  "key_requirements": [
    {{"field": "항목명", "description": "추출 정보·입력 형식"}}
  ]
}}"""

# 2차: 작성 기준·표 가이드
SYNTHESIS_PROMPT_PART2 = _SYNTHESIS_CONTEXT + """

[지시사항] 위 내용을 바탕으로 아래 2개 항목만 반환하세요. 다른 텍스트나 추가 키는 포함하지 마세요.
- writing_standards: 날짜·시각 표기 체계, 어조·문체, 수치·단위, 식별자 형식, 태그 규칙 등 보고서 전체 횡단 규칙 (반드시 배열)
- table_guide: 표 열 구성·셀 작성 방법·날짜 형식·행 확장 조건 (반드시 배열)

{{
  "writing_standards": [
    {{
      "aspect": "횡단 관점 (날짜·시각 표기 체계 / 어조·문체 / 수치 표기 / 식별자·번호 형식 / 태그 규칙 등)",
      "standard": "준수 규칙"
    }}
  ],
  "table_guide": [
    {{
      "table_label": "표 레이블",
      "format_rule": "열 구성·셀 작성 방법·날짜 형식 등 표 작성 규칙",
      "row_expansion_rule": "실제 이벤트 수에 따라 행을 확장하는 조건과 방법"
    }}
  ]
}}"""

# 3차: 항목별 작성 가이드
SYNTHESIS_PROMPT_PART3 = _SYNTHESIS_CONTEXT + """

[지시사항] 위 내용을 바탕으로 field_guide 항목만 반환하세요. 다른 텍스트나 추가 키는 포함하지 마세요.
- field_guide: 원본 양식 항목 + 누적 사례 추가 항목 모두 포함. writing_rule은 AI가 내용을 이해할 수 있는 핵심 규칙만 간결하게 기술 (예시 나열·반복 설명 금지). frequency, add_condition, omit_condition은 사례가 쌓일수록 구체적으로 기술 (반드시 배열)

{{
  "field_guide": [
    {{
      "field": "항목명",
      "frequency": "필수 | 권장 | 선택",
      "writing_rule": "핵심 작성 규칙만 간결하게 (형식·어조·상세 수준, 예시 나열 금지)",
      "add_condition": "원본 양식 외 이 항목을 추가해야 하는 상황·조건 (해당 없으면 빈 문자열)",
      "omit_condition": "이 항목을 생략할 수 있는 상황·조건 (해당 없으면 빈 문자열)"
    }}
  ]
}}"""




class ReportTypeAnalyzer:
    """보고서 형식 파일·완료 보고서·종합 분석을 AI로 수행하는 서비스"""

    def analyze_template(self, content: str, provider: str, api_key: str, aws_credentials: dict | None = None) -> dict:
        """빈 양식 파일을 분석해 목적·요구사항·추론 내용을 반환한다.

        Args:
            content: 파싱된 보고서 텍스트
            provider: AI 제공사 식별자
            api_key: API 키
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
        Returns:
            {"is_blank_form": bool, "purpose": str, "requirements": [...], "notes": str}
        """
        prompt = TEMPLATE_ANALYSIS_PROMPT.format(content=content)
        raw = self._call_ai(provider, api_key, prompt, aws_credentials=aws_credentials)
        return self._parse_json(raw, {
            "is_blank_form": True,
            "purpose": "",
            "requirements": [],
            "notes": "분석 실패",
        })

    def analyze_completed_report(
        self, content: str, type_name: str, template_analysis: dict,
        provider: str, api_key: str, has_template: bool = True,
        aws_credentials: dict | None = None,
    ) -> dict:
        """완료 보고서를 분석해 항목 채움·추가/삭제 이유·추후 요구사항·AI 참고 내용을 반환한다.

        Args:
            content: 완료 보고서 텍스트
            type_name: 보고서 타입명
            template_analysis: 해당 보고서 타입의 형식 파일 분석 결과
            provider: AI 제공사 식별자
            api_key: API 키
            has_template: 형식 파일 분석이 존재하는지 여부 (False면 항목 비교 분석 생략)
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
        Returns:
            {"summary": {...}, "error_analysis": {...}, "report_content": {...},
             "is_mismatched": bool, "mismatch_reason": str}
        """
        reqs = template_analysis.get("requirements", [])
        if has_template and reqs:
            req_lines = []
            for r in reqs:
                parts = [f"- {r['field']}"]
                if r.get("is_table_cell"):
                    parts[0] += " [표 셀]"
                desc = r.get("description", "")
                if desc:
                    parts.append(f"설명: {desc}")
                fmt = r.get("input_format", "")
                if fmt:
                    parts.append(f"입력형식: {fmt}")
                guide = r.get("table_fill_guide", "")
                if guide:
                    parts.append(f"표 작성 지침: {guide}")
                req_lines.append(" / ".join(parts))
            reqs_text = "\n".join(req_lines)
        else:
            reqs_text = "형식 파일 미등록 — 항목 비교 불가"

        fmt_args = dict(type_name=type_name, requirements=reqs_text, content=content)
        summary_prompt = COMPLETED_REPORT_SUMMARY_PROMPT.format(**fmt_args)
        content_prompt = COMPLETED_REPORT_CONTENT_PROMPT.format(**fmt_args)

        # summary/error_analysis 와 report_content 를 병렬 호출하여 분석 시간을 단축한다
        from concurrent.futures import ThreadPoolExecutor

        def _call_summary():
            raw = self._call_ai(provider, api_key, summary_prompt, aws_credentials=aws_credentials)
            return self._parse_json(raw, {
                "summary": {"error_type": "", "incident_time": "", "report_date": "", "brief": "분석 실패"},
                "error_analysis": {"direct_cause": "", "root_cause": "", "impact": "", "immediate_action": "", "prevention": ""},
                "is_mismatched": False,
                "mismatch_reason": "",
            })

        def _merge_extra_keys(item: dict, base_keys: set) -> str:
            """item에서 base_keys 외의 키-값을 원문 형태로 재결합한 문자열을 반환한다."""
            parts = []
            for k, v in item.items():
                if k in base_keys:
                    continue
                if isinstance(v, float) and v == int(v):
                    parts.append(f"{k}:{int(v)}")
                elif isinstance(v, (int, float)):
                    parts.append(f"{k}:{v}")
                else:
                    parts.append(f"{k}: {v}")
            return "".join(parts)

        def _repair_field_writing_rules(rules: list) -> list:
            """AI가 HH:MM 시각 표기를 JSON 키로 분리한 오류를 content 문자열에 재결합한다.
            예: "content": "...(11:20)", "11": "59분 이관 완료." → content에 "11:59분 이관 완료." 병합
            """
            repaired = []
            for item in rules:
                if not isinstance(item, dict) or "content" not in item:
                    repaired.append(item)
                    continue
                base = {"field", "content", "writing_rule"}
                extra = _merge_extra_keys(item, base)
                if extra:
                    new_item = {k: v for k, v in item.items() if k in base}
                    new_item["content"] = item["content"] + extra
                    repaired.append(new_item)
                else:
                    repaired.append(item)
            return repaired

        def _repair_writing_standards(ws_list: list) -> list:
            """AI가 HH:MM 시각·레이블을 JSON 키로 분리한 writing_standards 오류를 수리한다.
            - 유효 항목(aspect 보유): extra 키를 standard에 재결합
            - 고아 항목(aspect 없음): 이전 유효 항목 standard에 연속 텍스트로 병합
            """
            base = {"aspect", "standard"}
            repaired = []
            for item in ws_list:
                if not isinstance(item, dict):
                    continue
                if "aspect" in item:
                    extra = _merge_extra_keys(item, base)
                    std = item.get("standard", "") + extra
                    repaired.append({"aspect": item["aspect"], "standard": std})
                else:
                    # 고아 항목 — 이전 유효 항목 standard에 병합
                    extra = _merge_extra_keys(item, set())
                    if repaired and extra:
                        repaired[-1]["standard"] = repaired[-1].get("standard", "") + extra
            return repaired

        def _call_content():
            raw = self._call_ai(provider, api_key, content_prompt, aws_credentials=aws_credentials)
            result = self._parse_json(raw, {
                "report_content": {
                    "title_naming_rule": "",
                    "field_writing_rules": [],
                    "table_writing_guide": [],
                    "added_fields": [],
                    "removed_fields": [],
                    "writing_standards": [],
                },
            })
            rc = result.get("report_content", {})
            if isinstance(rc, dict):
                fwr = rc.get("field_writing_rules")
                if isinstance(fwr, list):
                    rc["field_writing_rules"] = _repair_field_writing_rules(fwr)
                ws = rc.get("writing_standards")
                if isinstance(ws, list):
                    rc["writing_standards"] = _repair_writing_standards(ws)
            return result

        with ThreadPoolExecutor(max_workers=2) as executor:
            f_summary = executor.submit(_call_summary)
            f_content = executor.submit(_call_content)
            summary_result = f_summary.result()
            content_result = f_content.result()

        rc = content_result.get("report_content", {})
        if isinstance(rc, dict):
            rc.pop("future_requirements", None)

        return {
            "summary": summary_result.get("summary", {"error_type": "", "incident_time": "", "report_date": "", "brief": ""}),
            "error_analysis": summary_result.get("error_analysis", {"direct_cause": "", "root_cause": "", "impact": "", "immediate_action": "", "prevention": ""}),
            "report_content": rc,
            "is_mismatched": summary_result.get("is_mismatched", False),
            "mismatch_reason": summary_result.get("mismatch_reason", ""),
        }

    def synthesize_incremental(
        self, type_name: str, template_analysis: dict,
        new_analysis: dict, previous_synthesis: dict | None,
        total_count: int, provider: str, api_key: str,
        aws_credentials: dict | None = None,
    ) -> dict:
        """완료 보고서 분석 1건과 이전 종합 분석을 합쳐 갱신된 종합 분석을 반환한다.
        완료 보고서 등록 후 자동 갱신 시 사용한다.

        Args:
            type_name: 보고서 타입명
            template_analysis: 형식 파일 분석 결과
            new_analysis: 방금 등록된 완료 보고서 분석 결과
            previous_synthesis: 직전 종합 분석 딕셔너리 (없으면 None)
            total_count: 현재까지 누적된 유효 완료 보고서 총 건수
            provider: AI 제공사 식별자
            api_key: API 키
        Returns:
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
            {"summary": str, "common_patterns": str,
             "field_guide": [...], "table_guide": [...],
             "writing_standards": [...], "key_requirements": [...]}
        """
        reqs = template_analysis.get("requirements", [])
        reqs_lines = []
        for r in reqs:
            line = f"- {r['field']}: {r.get('description', '')} (입력형식: {r.get('input_format', '')})"
            if r.get("is_table_cell"):
                line += f" [표 셀 작성지침: {r.get('table_fill_guide', '')}]"
            reqs_lines.append(line)
        reqs_text = "\n".join(reqs_lines) or "없음"

        # 이전 종합 분석을 프롬프트용 텍스트로 변환
        prev_count = total_count - 1
        if previous_synthesis:
            def _fmt_list(items, fmt_fn):
                return "\n".join(fmt_fn(x) for x in items if isinstance(x, dict)) or "없음"

            fg_text = _fmt_list(
                previous_synthesis.get("field_guide") or [],
                lambda f: f"  [{f['field']}] {f.get('frequency','')} / 규칙: {f.get('writing_rule','')} / 추가조건: {f.get('add_condition','없음')} / 생략조건: {f.get('omit_condition','없음')}"
            )
            tg_text = _fmt_list(
                previous_synthesis.get("table_guide") or [],
                lambda t: f"  [{t['table_label']}] {t.get('format_rule','')} / 행확장: {t.get('row_expansion_rule','')}"
            )
            ws_text = _fmt_list(
                previous_synthesis.get("writing_standards") or [],
                lambda s: f"  [{s['aspect']}] {s.get('standard','')}"
            )
            kr_text = ", ".join(
                r["field"] if isinstance(r, dict) else r
                for r in (previous_synthesis.get("key_requirements") or [])
            ) or "없음"
            prev_text = (
                f"요약: {previous_synthesis.get('summary', '')}\n"
                f"공통 패턴: {previous_synthesis.get('common_patterns', '')}\n"
                f"항목 가이드:\n{fg_text}\n"
                f"표 가이드:\n{tg_text}\n"
                f"작성 기준:\n{ws_text}\n"
                f"핵심 항목: {kr_text}"
            )
        else:
            prev_text = "없음 (첫 번째 완료 보고서)"
            prev_count = 0

        # 신규 완료 보고서 분석에서 입력 데이터 추출
        rc = new_analysis.get("report_content") or {}
        sm = new_analysis.get("summary") or {}

        def _fwr_text(items):
            return "\n".join(
                f"  [{f['field']}] 규칙: {f.get('writing_rule','')}"
                for f in items if isinstance(f, dict)
            ) or "없음"

        def _field_list_text(items, extra_fn=None):
            lines = []
            for f in items:
                if not isinstance(f, dict):
                    continue
                line = f"  + {f['field']}: {f.get('reason','')}"
                if extra_fn:
                    line += extra_fn(f)
                lines.append(line)
            return "\n".join(lines) or "없음"

        def _table_text(items):
            return "\n".join(
                f"  [{t.get('table_label','')}] {t.get('fill_guide','')}"
                for t in items if isinstance(t, dict)
            ) or "없음"

        def _ws_text(items):
            return "\n".join(
                f"  [{s.get('aspect','')}] {s.get('standard','')}"
                for s in items if isinstance(s, dict)
            ) or "없음"

        fmt_args = dict(
            type_name=type_name,
            total_count=total_count,
            prev_count=prev_count,
            purpose=template_analysis.get("purpose", ""),
            requirements=reqs_text,
            notes=template_analysis.get("notes", ""),
            previous_synthesis=prev_text,
            error_type=sm.get("error_type", ""),
            field_writing_rules=_fwr_text(rc.get("field_writing_rules") or []),
            added_fields=_field_list_text(rc.get("added_fields") or [], lambda f: f" / 기준: {f.get('description','')}"),
            removed_fields=_field_list_text(rc.get("removed_fields") or []),
            table_guide=_table_text(rc.get("table_writing_guide") or []),
            writing_standards=_ws_text(rc.get("writing_standards") or []),
        )
        p1 = SYNTHESIS_PROMPT_PART1.format(**fmt_args)
        p2 = SYNTHESIS_PROMPT_PART2.format(**fmt_args)
        p3 = SYNTHESIS_PROMPT_PART3.format(**fmt_args)

        # 3개 파트를 병렬 호출하여 결과를 병합한다
        from concurrent.futures import ThreadPoolExecutor
        def _call(prompt):
            return self._call_ai(provider, api_key, prompt, aws_credentials=aws_credentials)

        with ThreadPoolExecutor(max_workers=3) as ex:
            f1, f2, f3 = ex.submit(_call, p1), ex.submit(_call, p2), ex.submit(_call, p3)
            r1 = self._parse_json(f1.result(), {"summary": "종합 분석 실패", "common_patterns": "", "key_requirements": []})
            r2 = self._parse_json(f2.result(), {"writing_standards": [], "table_guide": []})
            r3 = self._parse_json(f3.result(), {"field_guide": []})

        return {
            "summary": r1.get("summary", ""),
            "common_patterns": r1.get("common_patterns", ""),
            "key_requirements": r1.get("key_requirements", []),
            "writing_standards": r2.get("writing_standards", []),
            "table_guide": r2.get("table_guide", []),
            "field_guide": r3.get("field_guide", []),
        }

    def _call_ai(self, provider: str, api_key: str, prompt: str, max_tokens: int = 8192, aws_credentials: dict | None = None) -> str:
        """선택된 AI 제공사에 프롬프트를 전달하고 응답 텍스트를 반환한다.
        지원 제공사는 JSON 모드를 강제하여 파싱 오류를 방지한다.

        Args:
            provider: AI 제공사 식별자
            api_key: API 키
            prompt: 분석 요청 프롬프트
            max_tokens: 최대 출력 토큰 수 (기본 8192, 종합 분석처럼 응답이 긴 경우 상향 가능)
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (secret_access_key, session_token)
        Returns:
            AI 응답 원문 텍스트
        """
        if provider == "claude":
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            msg = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=max_tokens,
                messages=[{"role": "user", "content": prompt}],
            )
            return msg.content[0].text

        if provider == "groq":
            from groq import Groq
            client = Groq(api_key=api_key)
            resp = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
            return resp.choices[0].message.content or ""

        if provider == "bedrock":
            from ai.bedrock_client import BedrockClient
            if aws_credentials:
                bedrock = BedrockClient(
                    api_key,
                    secret=aws_credentials.get("secret_access_key"),
                    token=aws_credentials.get("session_token"),
                )
            else:
                bedrock = BedrockClient(api_key)
            resp = bedrock._call_converse(
                {
                    "modelId": "us.anthropic.claude-sonnet-4-6",
                    "inferenceConfig": {"maxTokens": max_tokens},
                },
                [{"role": "user", "content": [{"text": prompt}]}],
            )
            return resp["output"]["message"]["content"][0]["text"]

        if provider == "ollama":
            from ai.ollama_client import OllamaClient
            client = OllamaClient(api_key)
            response = client._post([{"role": "user", "content": prompt}])
            return (response["choices"][0]["message"].get("content") or "").strip()

        raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

    def _parse_json(self, raw: str, fallback: dict) -> dict:
        """AI 응답 텍스트에서 JSON 객체를 추출한다. 실패 시 fallback 반환.
        마크다운 코드 블록을 제거하고 json_repair로 LLM JSON 오류를 보정한다.

        Args:
            raw: AI 응답 원문
            fallback: 파싱 실패 시 반환할 기본값
        Returns:
            파싱된 딕셔너리
        """
        if not raw:
            return fallback
        import re as _re
        text = _re.sub(r'```(?:json)?\s*', '', raw).strip()
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            return fallback
        candidate = text[start:end + 1]
        # 1차 시도: 그대로 파싱
        try:
            return json.loads(candidate)
        except Exception:
            pass
        # 2차 시도: json_repair로 LLM 특유의 JSON 오류 보정 (누락 쉼표, 미탈출 개행 등)
        try:
            from json_repair import repair_json
            result = repair_json(candidate, return_objects=True)
            if isinstance(result, dict):
                return result
        except Exception:
            pass
        return fallback
