from __future__ import annotations
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from services.sample_template_generator import CANONICAL_FIELDS

logger = logging.getLogger(__name__)


def used_plain_fields(field_usage: list) -> list:
    """field_usage에서 used=true이고 표 셀이 아닌 항목만 캐노니컬 순서 그대로 반환한다.

    Args:
        field_usage: report_types_new.requirements (1단계 analyze_template_new 결과)
    Returns:
        {"field", "label", "used", "label_text", "description", "is_table_cell"} 딕셔너리 리스트
    """
    return [f for f in (field_usage or []) if f.get("used") and not f.get("is_table_cell")]


def used_table_fields(field_usage: list) -> list:
    """field_usage에서 used=true이고 표 셀인 항목만, 표의 실제 물리적 열 순서(table_column_index)로 반환한다.

    CANONICAL_FIELDS 선언 순서(예: summary가 incident_time보다 앞)가 실제 표의 좌→우 열 순서와
    다를 수 있다 — 실사용 템플릿에서 "일자(incident_time)|시간|발생 경과(summary)" 순으로 배치된
    표를 캐노니컬 선언 순서로 AI에게 알려주면, 렌더러(물리적 열 순서로 채움)와 어긋나 열이
    뒤바뀌는 버그가 실측으로 확인됐다. table_column_index로 정렬해 항상 물리적 순서를 따른다.
    """
    fields = [f for f in (field_usage or []) if f.get("used") and f.get("is_table_cell")]
    return sorted(fields, key=lambda f: f.get("table_column_index", 0))


_BULLET_AND_PUNCT_RE = re.compile(r'^[\s\-•*▶►◆■□○·:|]+|[\s\-•*▶►◆■□○·:|]+$')


def _strip_bullet_and_punct(text: str) -> str:
    """레이블 컨텍스트 앞뒤의 글머리 기호·구두점(-, •, *, :, | 등)을 제거한다.

    "- 근거 자료 :" 같은 불릿 목록 형태의 레이블에서 플레이스홀더만 제거하면 앞뒤로
    "-"·":" 등이 남아 "레이블: '-'"처럼 의미 없는 텍스트가 되는 문제가 실측으로 확인됐다.
    """
    return _BULLET_AND_PUNCT_RE.sub("", text).strip()


def _detect_field_usage_deterministic(content: str) -> list[dict]:
    """캐노니컬 필드별 "{{field}}" 플레이스홀더 존재 여부를 문자열 검색으로 결정적으로 판별한다.

    스타터 템플릿(sample_template_generator.py)은 각 필드를 "{{field}}" 리터럴로 심어두고,
    사용자는 이 마커를 유지한 채 주변 레이블·서식만 커스터마이즈한다는 전제다. 렌더러
    (report_file_generator_new.py)도 값을 넣을 위치를 이 "{{field}}" 검색으로 찾으므로,
    1단계의 used/is_table_cell 판단을 AI 추측이 아니라 여기서도 동일한 문자열 검색으로
    내리면 두 단계가 항상 정확히 일치한다 — AI가 배열 항목을 누락·오판할 misalignment
    위험 자체가 없다.

    Args:
        content: ReportParser로 파싱된 문서 텍스트 (표 행은 report_parser.py 규칙에 따라
                 셀을 "|||"로 구분한 한 줄로 표현됨 — 이를 근거로 표 셀 여부를 판별)
    Returns:
        {"field","label","used","label_text","description","is_table_cell"} 리스트,
        CANONICAL_FIELDS와 정확히 같은 개수·순서
    """
    lines = content.split("\n")
    result = []
    for field_key, field_label in CANONICAL_FIELDS:
        placeholder = "{{" + field_key + "}}"
        found_line = next((line for line in lines if placeholder in line), None)
        if found_line is None:
            result.append({
                "field": field_key, "label": field_label,
                "used": False, "label_text": "", "description": "", "is_table_cell": False,
                "table_column_index": -1,
            })
            continue
        is_table_cell = "|||" in found_line
        # 표 셀은 위치를 표 구조(등장 순서)로 결정하므로 텍스트 컨텍스트가 필요 없다.
        # 같은 행에 다른 필드의 플레이스홀더가 함께 있을 수 있어(예: "{{a}}|||{{b}}"),
        # 자신의 플레이스홀더만 제거하면 남의 플레이스홀더 문자열이 그대로 남는 문제가 있다.
        context_text = "" if is_table_cell else _strip_bullet_and_punct(found_line.replace(placeholder, ""))
        # 표 셀이면 "|||"로 분리한 셀 중 이 플레이스홀더가 속한 실제 물리적 열 인덱스(0-based)를
        # 기록한다 — CANONICAL_FIELDS 선언 순서가 아니라 이 인덱스로 열 순서를 정해야
        # 렌더러가 채우는 물리적 순서와 항상 일치한다 (used_table_fields() 참고).
        table_column_index = (
            next((i for i, cell in enumerate(found_line.split("|||")) if placeholder in cell), 0)
            if is_table_cell else -1
        )
        result.append({
            "field": field_key, "label": field_label,
            "used": True,
            "label_text": context_text,
            "description": context_text,
            "is_table_cell": is_table_cell,
            "table_column_index": table_column_index,
        })
    return result


def _place_by_index(raw_items, target_len: int, empty_item: dict, index_key: str = "index") -> list:
    """AI가 반환한 배열을 각 항목의 index(1-based, 프롬프트 번호와 동일)로 정확한 위치에 배치한다.

    tool_choice로 강제해도 실제 모델(특히 Groq)은 특정 항목을 누락하거나 개수를 다르게
    반환할 수 있다. 배열 길이만 보고 순서(zip)로 맞추면, 중간에 하나가 빠졌을 때 그 뒤
    모든 항목이 한 칸씩 밀려 엉뚱한 캐노니컬 필드에 엉뚱한 값이 배정된다 — 이것이 바로
    이번 재설계의 발단이 된 "밀림" 버그와 동일한 클래스의 문제이며, 렌더러가 아니라
    AI 응답 재조립 단계에서 재발할 수 있다. index로 원래 위치를 식별해 배치하면
    누락·순서 뒤섞임이 있어도 밀리지 않고 해당 위치만 빈 항목으로 남는다.

    Args:
        raw_items: AI 응답의 배열 값 (각 항목에 index 포함 기대)
        target_len: 기대하는 배열 길이
        empty_item: index가 없거나 유효 범위를 벗어난 위치를 채울 기본값
        index_key: 위치 식별에 쓸 키 이름
    Returns:
        길이가 정확히 target_len인, index로 배치된 리스트
    """
    slots = [None] * target_len
    if isinstance(raw_items, list):
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            idx = item.get(index_key)
            if isinstance(idx, int) and 1 <= idx <= target_len and slots[idx - 1] is None:
                slots[idx - 1] = item
    return [slot if slot is not None else dict(empty_item) for slot in slots]


# ── Tool 스펙 원본 (provider 중립 — name/description/schema) ──────────────────
# 기존(services/report_type_analyzer.py)은 "JSON 형식으로만 응답하세요"라고 프롬프트로
# 요청해서 AI가 raw 텍스트로 JSON을 직접 타이핑했다. tool_choice로 아래 tool 호출을
# 강제해, AI가 구조화된 tool 인자로만 응답하도록 만들어 이 버그 클래스를 원천 차단한다.
#
# 이번 라운드부터는 한 걸음 더 나아가, 양식에서 "AI가 임의로 찾아낸 항목"을 자유롭게
# 추출하지 않는다. 대신 우리가 제공하는 고정된 23개 캐노니컬 필드(CANONICAL_FIELDS)를
# 기준으로 "이 양식이 그중 무엇을, 어디서, 얼마나 쓰는지"만 분석한다 — 캐노니컬 밖의
# 문서 고유 항목(사내 특화 지표 등)은 우리가 채울 데이터가 없으므로 아예 다루지 않는다.
# 이렇게 하면 이후 단계(종합분석·실제 생성)에서도 항상 같은 23개 식별자를 그대로 쓸 수 있다.
#
# 1단계(양식이 어떤 필드를 쓰는지 판별)는 렌더링·매칭에 쓰이는 부분(used/is_table_cell/
# label_text)을 AI 추측이 아니라 _detect_field_usage_deterministic()의 "{{field}}" 문자열
# 검색으로 정한다 — 렌더러(report_file_generator_new.py)와 항상 정확히 일치하고, 이 부분에는
# AI의 배열 응답 오류(누락·순서 뒤섞임)가 끼어들 여지가 없다. 반면 description(사용자에게
# "이 항목이 문서 어디에 있는지" 보여주는 참고용 설명)은 매칭에 쓰이지 않고 신뢰감·가독성이
# 중요하므로 AI가 자연어로 작성한다 — 다만 이것도 index로 위치를 식별해 병합하므로
# (used 판정 자체가 아니라 설명 문구만 담당) 오배정되어도 잘못된 위치에 값이 채워지는
# 사고로는 이어지지 않는다.

_TOOL_TEMPLATE_ANALYSIS = {
    "name": "submit_template_analysis",
    "description": "빈 양식 문서의 목적·특이사항과, 사용 중인 항목별 위치 설명을 제출한다.",
    "schema": {
        "type": "object",
        "properties": {
            "is_blank_form": {
                "type": "boolean",
                "description": "빈 양식(작성되지 않은 템플릿)이면 true, 이미 내용이 작성된 완료 보고서면 false",
            },
            "purpose": {"type": "string", "description": "이 보고서의 목적과 용도 (1~2문장)"},
            "field_descriptions": {
                "type": "array",
                "description": "전달된 [사용 중인 항목] 목록 각각에 대해 하나씩 반환 (누락 금지 — index로 위치 식별)",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer", "description": "[사용 중인 항목] 목록에서 몇 번째 항목인지 (목록의 번호와 동일, 1부터 시작)"},
                        "description": {
                            "type": "string",
                            "description": "사용자가 참고할 수 있도록, 이 항목이 문서의 어느 섹션·어떤 레이블 아래 위치하는지 자연스러운 한 문장으로 설명",
                        },
                    },
                    "required": ["index", "description"],
                },
            },
            "notes": {"type": "string", "description": "구조적 특이사항 등 추가 분석 내용 (없으면 빈 문자열)"},
        },
        "required": ["is_blank_form", "purpose", "field_descriptions", "notes"],
    },
}

_TOOL_COMPLETED_SUMMARY = {
    "name": "submit_completed_report_summary",
    "description": "완료 보고서의 오류 요약·원인 분석·양식 일치 여부를 제출한다.",
    "schema": {
        "type": "object",
        "properties": {
            "summary": {
                "type": "object",
                "properties": {
                    "error_type": {"type": "string", "description": "오류 유형 분류 (예: DB 연결 오류, 메모리 부족, 네트워크 오류 등)"},
                    "incident_time": {"type": "string", "description": "오류 발생 추정 시각 (YYYY-MM-DD HH:MM, 확인 불가 시 빈 문자열)"},
                    "report_date": {"type": "string", "description": "보고일 (YYYY-MM-DD, 확인 불가 시 빈 문자열)"},
                    "brief": {"type": "string", "description": "이 보고서가 다루는 오류와 조치 결과 2~3문장 요약"},
                },
                "required": ["error_type", "incident_time", "report_date", "brief"],
            },
            "error_analysis": {
                "type": "object",
                "properties": {
                    "direct_cause": {"type": "string", "description": "직접 원인 — 어떤 컴포넌트·코드·설정에서 어떤 오류가 발생했는지"},
                    "root_cause": {"type": "string", "description": "근본 원인 — 구조적·환경적·프로세스적 배경"},
                    "impact": {"type": "string", "description": "영향도 — 영향받은 시스템·서비스·사용자·데이터 범위와 지속 시간"},
                    "immediate_action": {"type": "string", "description": "즉시 조치 — 긴급 복구·완화 조치 내용"},
                    "prevention": {"type": "string", "description": "재발 방지 — 근본 원인 해소를 위한 중장기 개선 방안"},
                },
                "required": ["direct_cause", "root_cause", "impact", "immediate_action", "prevention"],
            },
            "is_mismatched": {"type": "boolean", "description": "양식과 완전히 다른 문서인 경우에만 true"},
            "mismatch_reason": {"type": "string", "description": "불일치 판단 사유 (일치하면 빈 문자열)"},
        },
        "required": ["summary", "error_analysis", "is_mismatched", "mismatch_reason"],
    },
}

_TOOL_COMPLETED_CONTENT = {
    "name": "submit_completed_report_content",
    "description": "완료 보고서에서 캐노니컬 필드별 실제 작성 내용·규칙을 제출한다.",
    "schema": {
        "type": "object",
        "properties": {
            "report_content": {
                "type": "object",
                "properties": {
                    "title_naming_rule": {
                        "type": "string",
                        "description": "제목 네이밍 규칙 — 향후 동일 유형 보고서 제목 작성 시 따라야 할 패턴",
                    },
                    "field_writing_rules": {
                        "type": "array",
                        "description": "전달된 [항목별 작성 내용 추출 대상] 각각에 대해 하나씩 반환 (누락 금지 — index로 위치 식별)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "index": {"type": "integer", "description": "[항목별 작성 내용 추출 대상] 목록에서 몇 번째 항목인지 (목록의 번호와 동일, 1부터 시작)"},
                                "content": {
                                    "type": "string",
                                    "description": "이 항목에서 실제로 작성된 내용 (원문 그대로 인용, 불릿·번호·줄바꿈 구조 유지, 요약·재구성 금지)",
                                },
                                "writing_rule": {"type": "string", "description": "향후 이 항목 자동 작성 시 따라야 할 형식·어조·상세 수준 규칙"},
                            },
                            "required": ["index", "content", "writing_rule"],
                        },
                    },
                    "table_writing_guide": {
                        "type": "object",
                        "description": "표 셀 항목이 있을 때만 채우고, 없으면 모든 필드를 빈 문자열로 반환",
                        "properties": {
                            "format_rule": {"type": "string", "description": "열 구성·셀 작성 방법·날짜 형식 등 표 작성 규칙"},
                            "row_expansion_rule": {"type": "string", "description": "실제 이벤트 수에 따라 행을 확장하는 조건과 방법"},
                            "example_row": {"type": "string", "description": "실제 입력된 대표 행 예시 (셀 값을 ' | '로 구분)"},
                        },
                        "required": ["format_rule", "row_expansion_rule", "example_row"],
                    },
                    "writing_standards": {
                        "type": "array",
                        "description": "보고서 전체에 공통 적용되는 횡단 규칙 (날짜·시각 표기, 어조·문체, 수치·단위 표기 등)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "aspect": {"type": "string", "description": "횡단 관점 (예: 날짜·시각 표기 체계, 어조·문체, 수치·단위 표기)"},
                                "standard": {"type": "string", "description": "이 보고서 전체에서 파악된 공통 기준"},
                            },
                            "required": ["aspect", "standard"],
                        },
                    },
                },
                "required": ["title_naming_rule", "field_writing_rules", "table_writing_guide", "writing_standards"],
            },
        },
        "required": ["report_content"],
    },
}

_TOOL_SYNTHESIS = {
    "name": "submit_synthesis",
    "description": "누적된 완료 보고서를 반영한 캐노니컬 필드별 작성 스타일 가이드를 제출한다.",
    "schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "보고서 타입의 전반적 특성과 주요 장애 유형 2~3문장 요약"},
            "common_patterns": {"type": "string", "description": "누적 보고서에서 반복된 공통 패턴·원인·영향 범위"},
            "field_styles": {
                "type": "array",
                "description": "전달된 [이 양식이 사용하는 항목] 목록 각각에 대해 하나씩 반환 (누락 금지 — index로 위치 식별)",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer", "description": "[이 양식이 사용하는 항목] 목록에서 몇 번째 항목인지 (목록의 번호와 동일, 1부터 시작)"},
                        "writing_rule": {
                            "type": "string",
                            "description": "실제 업무담당자가 이 항목을 어떻게 작성했는지 — 날짜/시각 표기 형식, 리스트라면 번호식/불릿식 여부, 어투·존댓말 등 어휘·뉘앙스를 포함해 다음 생성 시 그대로 따라야 할 규칙",
                        },
                    },
                    "required": ["index", "writing_rule"],
                },
            },
            "table_guide": {
                "type": "object",
                "description": "표 항목이 있을 때만 채우고, 없으면 모든 필드를 빈 문자열로 반환",
                "properties": {
                    "format_rule": {"type": "string", "description": "열 구성·셀 작성 방법·날짜 형식 등 표 작성 규칙"},
                    "row_expansion_rule": {"type": "string", "description": "실제 이벤트 수에 따라 행을 확장하는 조건과 방법"},
                },
                "required": ["format_rule", "row_expansion_rule"],
            },
        },
        "required": ["summary", "common_patterns", "field_styles", "table_guide"],
    },
}


def _to_claude_tool(tool_def: dict) -> dict:
    """provider 중립 tool 정의를 Anthropic tool 스펙 형식으로 변환한다."""
    return {"name": tool_def["name"], "description": tool_def["description"], "input_schema": tool_def["schema"]}


def _to_bedrock_tool(tool_def: dict) -> dict:
    """provider 중립 tool 정의를 Bedrock Converse toolSpec 형식으로 변환한다."""
    return {
        "toolSpec": {
            "name": tool_def["name"],
            "description": tool_def["description"],
            "inputSchema": {"json": tool_def["schema"]},
        }
    }


def _to_groq_tool(tool_def: dict) -> dict:
    """provider 중립 tool 정의를 OpenAI Function Calling 형식으로 변환한다."""
    return {
        "type": "function",
        "function": {
            "name": tool_def["name"],
            "description": tool_def["description"],
            "parameters": tool_def["schema"],
        },
    }


# ── 프롬프트 ──────────────────────────────────────────────────────────────

TEMPLATE_ANALYSIS_PROMPT_NEW = """당신은 보고서 양식 분석 전문가입니다.
아래 문서를 보고 submit_template_analysis 도구로 결과를 제출하세요.

이 문서가 빈 양식(작성되지 않은 템플릿)인지, 이미 내용이 작성된 완료 보고서인지 판단하세요.
판단 기준:
- {{{{title}}}}, {{{{summary}}}}처럼 채워지지 않은 플레이스홀더가 있거나 항목값이 대부분 비어있으면 is_blank_form: true
- 실제 사건·날짜·이름 등 구체적인 내용이 작성되어 있으면 is_blank_form: false

purpose에는 이 보고서 양식의 목적과 용도를 1~2문장으로, notes에는 구조적 특이사항이 있으면 적어주세요 (없으면 빈 문자열).

[문서에서 실제로 사용 중인 것으로 확인된 항목 — 총 {count}개, field_descriptions를 반드시 이 개수만큼 반환하고 index를 목록 번호와 동일하게 기입]
{used_fields}

각 항목에 대해 description을 작성하세요: 사용자가 참고할 수 있도록, 이 항목이 문서의 어느 섹션(예: 최상단 기본 정보 영역, 하단 표 등)의 어떤 레이블 아래 위치하는지 자연스러운 한 문장으로 설명하세요.
위 목록에 이미 표시된 레이블 원문을 활용하되, 추측하지 말고 문서 내용에 근거해 작성하세요.

[문서 내용]
{content}"""

COMPLETED_REPORT_SUMMARY_PROMPT_NEW = """당신은 IT 장애 보고서 분석 전문가입니다.
다음은 "{type_name}" 보고서 타입의 완료 보고서입니다. submit_completed_report_summary 도구로 결과를 제출하세요.

[이 양식이 사용하는 항목]
{used_fields}

[완료 보고서 내용]
{content}

판단 기준:
- is_mismatched: 아래 경우에만 true로 판단한다.
  · 문서의 목적 자체가 완전히 다른 경우 (예: 회의록, 구매요청서, 장애와 무관한 문서 등)
  · 동일 회사·부서의 보고서라도 완전히 다른 양식 계열인 경우
  · 다음은 true가 아닌 false로 판단한다 (같은 양식의 변형·간소화 버전으로 허용):
    - 일부 선택 항목이 생략된 경우
    - 섹션 제목이 원본과 약간 다르게 표기된 경우
    - 표 행 수나 불릿 수가 원본보다 많거나 적은 경우"""

COMPLETED_REPORT_CONTENT_PROMPT_NEW = """당신은 IT 장애 보고서 작성 전문가입니다.
이미 완료된 보고서를 분석하여, 당신이 다음에 동일 유형의 보고서를 자동 작성할 때 참조할 항목별 작성 내용·규칙을 도출해야 합니다.
다음은 "{type_name}" 보고서 타입의 완료 보고서입니다. submit_completed_report_content 도구로 결과를 제출하세요.

[항목별 작성 내용 추출 대상 — 총 {count}개, field_writing_rules를 반드시 이 순서·개수로 반환]
{used_fields}

[완료 보고서 내용]
{content}

판단 기준:
- field_writing_rules: 위 목록의 각 항목에 대해 실제로 작성된 내용을 원문 그대로 인용(content)하고, 향후 작성 규칙(writing_rule)을 도출하세요.
  불릿·번호 기호·줄바꿈 구조를 변경하지 말고 요약·재구성하지 마세요. 반드시 목록의 항목 수만큼 빠짐없이 반환하고,
  각 항목의 index에 위 목록의 번호를 정확히 기입하세요 (작성 내용이 없는 항목도 index와 빈 content로 반환).
- table_writing_guide: 표 셀 항목이 있으면 열 구성·작성 방법·행 확장 조건·대표 행 예시를 채우고, 없으면 모두 빈 문자열로 반환하세요.
- writing_standards: 아래 ①②③은 보고서에 해당 내용이 있으면 반드시 포함한다 (날짜와 시각을 별도 항목으로 분리하지 말고 하나로 통합):
  ① aspect = "날짜·시각 표기 체계": 보고서에서 사용된 모든 날짜/시각 형식을 하나의 항목에 통합 정리
  ② aspect = "어조·문체": 종결어미 규칙, 경어체 여부, 특수 기호 사용 패턴
  ③ aspect = "수치·단위 표기": 건수·금액·비율 등 표기 방식
  그 외 식별자 형식·태그 규칙 등 반복되는 관례가 있으면 추가로 포함 (없으면 생략)"""

SYNTHESIS_PROMPT_NEW = """당신은 IT 장애 보고서 자동 생성 전문가입니다.
"{type_name}" 보고서 타입에 새 완료 보고서가 등록되었습니다 (누적 {total_count}건).
이 종합 분석은 향후 AI가 로그 분석 결과를 토대로 보고서를 자동 생성할 때, 실제 업무담당자가 각 항목을 어떻게 작성했는지 그대로 따라 쓰기 위한 가이드입니다.

[보고서 원본 양식 구조]
목적: {purpose}
이 양식이 사용하는 항목 (총 {count}개, field_styles를 반드시 이 순서·개수로 반환):
{used_fields}
비고: {notes}

[기존 종합 분석 ({prev_count}건 기반)]
{previous_synthesis}

[신규 완료 보고서 분석 내용]
오류 유형: {error_type}
항목별 실제 작성 내용:
{field_writing_rules}
표 작성 가이드:
{table_guide}
작성 기준 (횡단 규칙):
{writing_standards}

[지시사항]
각 항목에 대해, 실제 업무담당자가 어떻게 작성했는지를 규칙화(writing_rule)하세요. 예를 들면:
- 날짜·시각 표기 형식 (예: "2026-05-18 20:45:40"을 "2026년 05월 18일, 20시 45분" 형태로 변환해 작성)
- 목록형 항목이면 번호식(1. 2. 3.)인지 불릿식(- )인지 리스트 형식
- 어휘·뉘앙스 (깔끔하고 간결한 문체인지, 높임법·존댓말이 포함된 문체인지 등)
위는 설명을 위한 예시일 뿐이며, 다른 항목에도 각 항목 특성에 맞는 동일한 관점을 적용하세요.
field_styles는 반드시 [이 양식이 사용하는 항목] 개수만큼 빠짐없이 반환하고, 각 항목의 index에 그 목록의 번호를 정확히 기입하세요.
summary/common_patterns은 보고서 타입 전반의 특성을 요약하고, table_guide는 표 항목이 있을 때만 채우세요."""


class ReportTypeAnalyzerNew:
    """보고서 양식·완료보고서·종합분석을 tool_use 강제 구조화 출력으로 수행하는 서비스 (신규 구현).
    개방형 항목 추출 대신, 고정된 23개 캐노니컬 필드(CANONICAL_FIELDS)를 기준으로
    "이 양식이 그중 무엇을 어떻게 쓰는지"만 분석한다 — 이후 단계(종합분석·실제 생성)도
    항상 같은 23개 식별자를 순서로 공유하므로, 임의 레이블 불일치로 인한 오류가 없다.
    """

    def analyze_template_new(self, content: str, provider: str, api_key: str, aws_credentials: dict | None = None) -> dict:
        """빈 양식 파일을 분석해 목적과 캐노니컬 필드별 사용 여부·위치를 반환한다.

        Args:
            content: 파싱된 보고서 텍스트
            provider: AI 제공사 식별자 (claude/groq/bedrock)
            api_key: API 키
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
        Returns:
            {"is_blank_form": bool, "purpose": str,
             "field_usage": [{"field","label","used","label_text","description","is_table_cell"}, ...], "notes": str}
        """
        field_usage = _detect_field_usage_deterministic(content)
        used = [f for f in field_usage if f["used"]]

        prompt = TEMPLATE_ANALYSIS_PROMPT_NEW.format(
            count=len(used), used_fields=self._format_used_for_description(used), content=content,
        )
        fallback = {
            "is_blank_form": True, "purpose": "", "notes": "",
            "field_descriptions": [{"description": f["label_text"]} for f in used],
        }
        result = self._call_ai_tool(provider, api_key, prompt, _TOOL_TEMPLATE_ANALYSIS, fallback, aws_credentials=aws_credentials)

        fd = _place_by_index(result.get("field_descriptions"), len(used), {"description": ""})
        desc_by_field = {f["field"]: (item.get("description") or f["label_text"]) for f, item in zip(used, fd)}
        for f in field_usage:
            if f["field"] in desc_by_field:
                f["description"] = desc_by_field[f["field"]]

        result["field_usage"] = field_usage
        return result

    @staticmethod
    def _format_used_for_description(used: list) -> str:
        """설명 생성용 프롬프트에 보여줄, 사용 중인 항목 목록을 번호 매겨 텍스트로 변환한다."""
        lines = []
        for i, f in enumerate(used, 1):
            parts = [f"{i}. {f['field']} ({f.get('label', '')})"]
            if f.get("label_text"):
                parts.append(f"레이블: '{f['label_text']}'")
            if f.get("is_table_cell"):
                parts.append("표 셀")
            lines.append(" / ".join(parts))
        return "\n".join(lines) or "없음"

    def analyze_completed_report_new(
        self, content: str, type_name: str, template_analysis: dict,
        provider: str, api_key: str, has_template: bool = True,
        aws_credentials: dict | None = None,
    ) -> dict:
        """완료 보고서를 분석해 오류 요약·캐노니컬 필드별 작성 내용·규칙을 반환한다.

        Args:
            content: 완료 보고서 텍스트
            type_name: 보고서 타입명
            template_analysis: 해당 보고서 타입의 양식 분석 결과 (field_usage 포함)
            provider: AI 제공사 식별자
            api_key: API 키
            has_template: 양식 분석이 존재하는지 여부 (False면 항목 비교 없이 분석)
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
        Returns:
            {"summary": {...}, "error_analysis": {...}, "report_content": {...},
             "is_mismatched": bool, "mismatch_reason": str}
        """
        field_usage = template_analysis.get("field_usage", []) if has_template else []
        plain = used_plain_fields(field_usage)
        used_fields_text = self._format_used_fields(plain) if plain else "없음"

        fmt_args = dict(type_name=type_name, used_fields=used_fields_text, content=content, count=len(plain))
        summary_prompt = COMPLETED_REPORT_SUMMARY_PROMPT_NEW.format(**fmt_args)
        content_prompt = COMPLETED_REPORT_CONTENT_PROMPT_NEW.format(**fmt_args)

        summary_fallback = {
            "summary": {"error_type": "", "incident_time": "", "report_date": "", "brief": "분석 실패"},
            "error_analysis": {"direct_cause": "", "root_cause": "", "impact": "", "immediate_action": "", "prevention": ""},
            "is_mismatched": False,
            "mismatch_reason": "",
        }
        content_fallback = {
            "report_content": {
                "title_naming_rule": "",
                "field_writing_rules": [{"content": "", "writing_rule": ""} for _ in plain],
                "table_writing_guide": {"format_rule": "", "row_expansion_rule": "", "example_row": ""},
                "writing_standards": [],
            }
        }

        # summary/error_analysis 와 report_content 를 병렬 호출하여 분석 시간을 단축한다
        with ThreadPoolExecutor(max_workers=2) as executor:
            f_summary = executor.submit(
                self._call_ai_tool, provider, api_key, summary_prompt,
                _TOOL_COMPLETED_SUMMARY, summary_fallback, 8192, aws_credentials,
            )
            f_content = executor.submit(
                self._call_ai_tool, provider, api_key, content_prompt,
                _TOOL_COMPLETED_CONTENT, content_fallback, 8192, aws_credentials,
            )
            summary_result = f_summary.result()
            content_result = f_content.result()

        rc = content_result.get("report_content", content_fallback["report_content"])
        fwr = _place_by_index(rc.get("field_writing_rules"), len(plain), {"content": "", "writing_rule": ""})
        rc["field_writing_rules"] = [
            {"field": f["field"], "label": f.get("label", ""), "content": item.get("content", ""), "writing_rule": item.get("writing_rule", "")}
            for f, item in zip(plain, fwr)
        ]

        return {
            "summary": summary_result.get("summary", summary_fallback["summary"]),
            "error_analysis": summary_result.get("error_analysis", summary_fallback["error_analysis"]),
            "report_content": rc,
            "is_mismatched": summary_result.get("is_mismatched", False),
            "mismatch_reason": summary_result.get("mismatch_reason", ""),
        }

    def synthesize_incremental_new(
        self, type_name: str, template_analysis: dict,
        new_analysis: dict, previous_synthesis: dict | None,
        total_count: int, provider: str, api_key: str,
        aws_credentials: dict | None = None,
    ) -> dict:
        """완료 보고서 분석 1건과 이전 종합 분석을 합쳐, 캐노니컬 필드별 작성 스타일 가이드를 갱신한다.

        Args:
            type_name: 보고서 타입명
            template_analysis: 양식 분석 결과 (field_usage 포함)
            new_analysis: 방금 등록된 완료 보고서 분석 결과
            previous_synthesis: 직전 종합 분석 딕셔너리 (없으면 None)
            total_count: 현재까지 누적된 유효 완료 보고서 총 건수
            provider: AI 제공사 식별자
            api_key: API 키
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
        Returns:
            {"summary": str, "common_patterns": str,
             "field_styles": [{"field","label","writing_rule"}, ...], "table_guide": {...}}
        """
        field_usage = template_analysis.get("field_usage", [])
        plain = used_plain_fields(field_usage)
        used_fields_text = self._format_used_fields(plain) if plain else "없음"

        prev_count = total_count - 1
        if previous_synthesis:
            prev_text = self._format_previous_synthesis(previous_synthesis)
        else:
            prev_text = "없음 (첫 번째 완료 보고서)"
            prev_count = 0

        rc = new_analysis.get("report_content") or {}
        sm = new_analysis.get("summary") or {}
        tg = rc.get("table_writing_guide") or {}
        table_guide_text = (
            f"열 구성: {tg.get('format_rule', '')} / 행확장: {tg.get('row_expansion_rule', '')}"
            if tg.get("format_rule") else "없음"
        )

        fmt_args = dict(
            type_name=type_name,
            total_count=total_count,
            prev_count=prev_count,
            purpose=template_analysis.get("purpose", ""),
            used_fields=used_fields_text,
            notes=template_analysis.get("notes", ""),
            previous_synthesis=prev_text,
            error_type=sm.get("error_type", ""),
            field_writing_rules=self._fwr_text(rc.get("field_writing_rules") or []),
            table_guide=table_guide_text,
            writing_standards=self._ws_text(rc.get("writing_standards") or []),
            count=len(plain),
        )
        prompt = SYNTHESIS_PROMPT_NEW.format(**fmt_args)

        fallback = {
            "summary": "종합 분석 실패", "common_patterns": "",
            "field_styles": [{"writing_rule": ""} for _ in plain],
            "table_guide": {"format_rule": "", "row_expansion_rule": ""},
        }
        result = self._call_ai_tool(provider, api_key, prompt, _TOOL_SYNTHESIS, fallback, aws_credentials=aws_credentials)

        fs = _place_by_index(result.get("field_styles"), len(plain), {"writing_rule": ""})

        return {
            "summary": result.get("summary", ""),
            "common_patterns": result.get("common_patterns", ""),
            "field_styles": [
                {"field": f["field"], "label": f.get("label", ""), "writing_rule": item.get("writing_rule", "")}
                for f, item in zip(plain, fs)
            ],
            "table_guide": result.get("table_guide", fallback["table_guide"]),
        }

    # ── AI 호출 (provider별 tool_choice 강제) ──────────────────────────────

    def _call_ai_tool(
        self, provider: str, api_key: str, prompt: str, tool_def: dict, fallback: dict,
        max_tokens: int = 8192, aws_credentials: dict | None = None,
    ) -> dict:
        """AI에게 지정된 tool 호출을 강제해 구조화된 결과를 dict로 받는다.
        실패 시 예외를 전파하지 않고 fallback을 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/groq/bedrock)
            api_key: API 키
            prompt: 분석 요청 프롬프트
            tool_def: {"name", "description", "schema"} 형태의 provider 중립 tool 정의
            fallback: 호출 실패 시 반환할 기본값
            max_tokens: 최대 출력 토큰 수
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
        Returns:
            tool 호출 인자 딕셔너리 또는 fallback
        """
        try:
            if provider == "claude":
                return self._call_claude_tool(api_key, prompt, tool_def, max_tokens)
            if provider == "groq":
                return self._call_groq_tool(api_key, prompt, tool_def, max_tokens)
            if provider == "bedrock":
                return self._call_bedrock_tool(api_key, prompt, tool_def, max_tokens, aws_credentials)
            raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")
        except Exception as e:
            logger.warning("[report_management_new] AI tool 호출 실패 (provider=%s, tool=%s): %s", provider, tool_def["name"], e)
            return fallback

    def _call_claude_tool(self, api_key: str, prompt: str, tool_def: dict, max_tokens: int) -> dict:
        """Claude에게 tool_choice로 지정 tool 호출을 강제하고 tool input을 반환한다."""
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=max_tokens,
            tools=[_to_claude_tool(tool_def)],
            tool_choice={"type": "tool", "name": tool_def["name"]},
            messages=[{"role": "user", "content": prompt}],
        )
        for block in msg.content:
            if block.type == "tool_use":
                return block.input
        raise ValueError("tool_use 응답을 찾을 수 없습니다")

    def _call_groq_tool(self, api_key: str, prompt: str, tool_def: dict, max_tokens: int) -> dict:
        """Groq에게 tool_choice로 지정 function 호출을 강제하고 arguments를 반환한다."""
        from groq import Groq
        client = Groq(api_key=api_key)
        resp = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            tools=[_to_groq_tool(tool_def)],
            tool_choice={"type": "function", "function": {"name": tool_def["name"]}},
            max_tokens=max_tokens,
        )
        tool_calls = resp.choices[0].message.tool_calls
        if not tool_calls:
            raise ValueError("tool_calls 응답을 찾을 수 없습니다")
        return json.loads(tool_calls[0].function.arguments)

    def _call_bedrock_tool(self, api_key: str, prompt: str, tool_def: dict, max_tokens: int, aws_credentials: dict | None) -> dict:
        """Bedrock에게 toolChoice로 지정 tool 호출을 강제하고 toolUse.input을 반환한다."""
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
                "toolConfig": {
                    "tools": [_to_bedrock_tool(tool_def)],
                    "toolChoice": {"tool": {"name": tool_def["name"]}},
                },
            },
            [{"role": "user", "content": [{"text": prompt}]}],
        )
        for block in resp["output"]["message"]["content"]:
            if "toolUse" in block:
                return block["toolUse"]["input"]
        raise ValueError("toolUse 응답을 찾을 수 없습니다")

    # ── 프롬프트 조립 헬퍼 ──────────────────────────────────────────────────

    @staticmethod
    def _format_used_fields(used_fields: list) -> str:
        """used=true인 캐노니컬 필드 목록을 번호 매겨 프롬프트용 텍스트로 변환한다."""
        lines = []
        for i, f in enumerate(used_fields, 1):
            parts = [f"{i}. {f['field']} ({f.get('label', '')})"]
            if f.get("label_text"):
                parts.append(f"라벨: '{f['label_text']}'")
            if f.get("description"):
                parts.append(f"설명: {f['description']}")
            lines.append(" / ".join(parts))
        return "\n".join(lines) or "없음"

    @staticmethod
    def _format_previous_synthesis(previous_synthesis: dict) -> str:
        """이전 종합 분석 결과를 프롬프트용 텍스트로 변환한다."""
        fs_lines = [
            f"  [{f.get('field', '')}] {f['writing_rule']}"
            for f in (previous_synthesis.get("field_styles") or [])
            if isinstance(f, dict) and f.get("writing_rule")
        ]
        fs_text = "\n".join(fs_lines) or "없음"
        tg = previous_synthesis.get("table_guide") or {}
        tg_text = (
            f"열 구성: {tg.get('format_rule', '')} / 행확장: {tg.get('row_expansion_rule', '')}"
            if tg.get("format_rule") else "없음"
        )
        return (
            f"요약: {previous_synthesis.get('summary', '')}\n"
            f"공통 패턴: {previous_synthesis.get('common_patterns', '')}\n"
            f"항목별 작성 스타일:\n{fs_text}\n"
            f"표 가이드: {tg_text}"
        )

    @staticmethod
    def _fwr_text(items) -> str:
        return "\n".join(
            f"  [{f.get('field', '')}] 작성내용: {f.get('content', '')} / 규칙: {f.get('writing_rule', '')}"
            for f in items if isinstance(f, dict)
        ) or "없음"

    @staticmethod
    def _ws_text(items) -> str:
        return "\n".join(
            f"  [{s.get('aspect', '')}] {s.get('standard', '')}"
            for s in items if isinstance(s, dict)
        ) or "없음"
