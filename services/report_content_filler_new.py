from __future__ import annotations
import json
import logging

from services.report_type_analyzer_new import used_plain_fields, used_table_fields

logger = logging.getLogger(__name__)

# 로그 분석 결과에 근거가 없는 항목에 사용할 고정 표기
_NO_DATA = "- [분석 내용 없음]"

# ── Tool 스펙 ────────────────────────────────────────────────────────────────
# 기존(레거시) 방식은 AI가 완성된 보고서 "전문 텍스트"를 반환하면, 그 텍스트를 줄 단위로
# peek/consume하며 원본 양식 단락에 순서대로 대응시켰다. AI가 특정 섹션에서 예상보다
# 많거나 적은 줄을 쓰면 그 지점부터 모든 후속 단락이 밀려서 채워지는 구조적 결함이 있었다.
#
# 이번 라운드부터는 "몇 번째 문단이 무슨 필드인지"를 순서로 추측하지 않는다. 1단계
# (report_type_analyzer_new.analyze_template_new)가 이미 각 캐노니컬 필드의 정확한
# label_text(레이블 원문)를 뽑아뒀으므로, 렌더러는 그 라벨 텍스트로 원본 문서에서 위치를
# "검색"해 찾는다 — 순서 소비가 아니라 라벨 매칭이므로, 캐노니컬이 아닌 문단(양식 고유
# 항목)이 중간에 섞여 있어도 자연히 건너뛰고, 밀림이 구조적으로 발생하지 않는다.
# 이 파일은 AI에게 "각 필드의 값(레이블 제외, 내용만)"만 구조화된 형태로 요청한다.
_TOOL_FIELD_VALUES = {
    "name": "submit_field_values",
    "description": "보고서 양식의 각 항목에 채울 값을 순서대로 제출한다.",
    "schema": {
        "type": "object",
        "properties": {
            "field_values": {
                "type": "array",
                "description": "표 셀이 아닌 [사용된 항목] 목록 각각에 대해 하나씩 반환한다 (누락 금지 — index로 위치 식별).",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer", "description": "[사용된 항목] 목록에서 몇 번째 항목인지 (목록의 번호와 동일, 1부터 시작)"},
                        "value": {
                            "type": "string",
                            "description": f"레이블 뒤에 들어갈 내용만 작성 (레이블 자체는 포함하지 말 것). 로그 분석 결과에 근거가 없으면 '{_NO_DATA}'를 그대로 사용",
                        },
                    },
                    "required": ["index", "value"],
                },
            },
            "table_rows": {
                "type": "array",
                "items": {"type": "array", "items": {"type": "string"}},
                "description": "표 셀 항목이 있을 때, [표 열 구성]의 열 순서에 맞춰 행별 셀 값을 채운다. 근거 있는 만큼만 행을 생성 (표 항목이 없으면 빈 배열)",
            },
        },
        "required": ["field_values", "table_rows"],
    },
}


def _to_claude_tool(tool_def: dict) -> dict:
    return {"name": tool_def["name"], "description": tool_def["description"], "input_schema": tool_def["schema"]}


def _to_bedrock_tool(tool_def: dict) -> dict:
    return {
        "toolSpec": {
            "name": tool_def["name"],
            "description": tool_def["description"],
            "inputSchema": {"json": tool_def["schema"]},
        }
    }


def _to_groq_tool(tool_def: dict) -> dict:
    return {
        "type": "function",
        "function": {
            "name": tool_def["name"],
            "description": tool_def["description"],
            "parameters": tool_def["schema"],
        },
    }


# ── 프롬프트 조립 ────────────────────────────────────────────────────────────

def _format_plain_fields(plain: list, field_styles_by_key: dict) -> str:
    """표 셀이 아닌 사용된 필드 목록을 번호 매겨 프롬프트용 텍스트로 변환한다.
    1단계에서 뽑힌 label_text/description과, 종합 분석의 작성 스타일(있으면)을 함께 보여준다.
    """
    lines = []
    for i, f in enumerate(plain, 1):
        parts = [f"{i}. {f['field']} ({f.get('label', '')})"]
        if f.get("label_text"):
            parts.append(f"레이블: '{f['label_text']}'")
        if f.get("description"):
            parts.append(f"설명: {f['description']}")
        style = field_styles_by_key.get(f["field"])
        if style:
            parts.append(f"작성 스타일: {style}")
        lines.append(" / ".join(parts))
    return "\n".join(lines) or "없음"


def _format_table_fields(table_fields: list) -> str:
    """표 셀인 사용된 필드 목록을 열 구성 텍스트로 변환한다."""
    if not table_fields:
        return "없음 (표 없음)"
    return ", ".join(f"{f['field']} ({f.get('label', '')})" for f in table_fields)


def _format_analysis_result(analysis_result: dict) -> str:
    """로그 분석 결과를 프롬프트용 텍스트로 변환한다."""
    ar = analysis_result or {}
    components = ar.get("affected_components") or []
    components_text = ", ".join(components) if isinstance(components, list) else str(components)
    actions = ar.get("priority_actions") or []
    actions_text = "\n".join(f"  - {a}" for a in actions) if isinstance(actions, list) else str(actions)

    return (
        f"제목: {ar.get('title') or '-'}\n"
        f"심각도: {ar.get('severity') or '-'}\n"
        f"오류 유형: {ar.get('error_type') or '-'}\n"
        f"발생 시각: {ar.get('incident_time') or '-'}\n"
        f"오류 위치: {ar.get('error_location') or '-'}\n"
        f"요약: {ar.get('summary') or '-'}\n"
        f"원인: {ar.get('cause') or '-'}\n"
        f"근거: {ar.get('evidence') or '-'}\n"
        f"영향받은 컴포넌트: {components_text or '-'}\n"
        f"영향 범위: {ar.get('impact') or '-'}\n"
        f"즉시 조치 사항:\n{actions_text or '  -'}\n"
        f"권고 사항: {ar.get('recommendation') or '-'}"
    )


def _format_incident_meta(incident_meta: dict) -> str:
    """이미 알고 있는 결정론적 값(메타/유사사례)을 프롬프트용 텍스트로 변환한다.
    비어있는 값은 나열하지 않는다 (AI가 굳이 신경 쓸 필요 없도록).
    """
    lines = []
    for key, label in (
        ("log_filename", "로그 파일명"), ("ai_provider", "분석에 사용된 AI"),
        ("created_at", "분석 생성 시각"), ("server_metrics", "서버 지표"),
    ):
        value = incident_meta.get(key)
        if value:
            lines.append(f"{label}: {value}")

    rag = incident_meta.get("rag_context") or []
    if rag and isinstance(rag, list):
        first = rag[0] if isinstance(rag[0], dict) else {}
        for key, label in (
            ("title", "유사 사례 제목"), ("cause", "유사 사례 원인"), ("resolution", "유사 사례 조치 내용"),
            ("severity", "유사 사례 심각도"), ("created_at", "유사 사례 발생 시각"), ("resolved_at", "유사 사례 조치 완료 시각"),
        ):
            if first.get(key):
                lines.append(f"{label}: {first[key]}")
        links = first.get("guide_links") or []
        if links:
            joined = ", ".join(f"{g.get('name', '')} ({g.get('url', '')})" for g in links if isinstance(g, dict))
            if joined:
                lines.append(f"참고 문서 링크: {joined}")

    return "\n".join(lines) if lines else "없음"


def _deterministic_value_for_field(field_key: str, analysis_result: dict, incident_meta: dict) -> str:
    """AI 호출 없이, analysis_result/incident_meta의 원본 값을 캐노니컬 필드 키에 맞춰 그대로 꺼낸다.

    레거시 services/report_generator.py가 AI 연결 여부와 무관하게 str.format()으로 값을
    직접 대입해 항상 보고서를 만들어내던 것과 동일한 역할이다 — 다만 대상이 레거시의 임의
    필드가 아니라 23개 캐노니컬 필드(REPORT_BODY_FIELDS/RAG_CONTEXT_FIELDS/META_FIELDS) 전체다.

    Args:
        field_key: 캐노니컬 필드 키 (예: "title", "rag_context.title", "log_filename")
        analysis_result: 인시던트 로그 분석 결과
        incident_meta: 결정론적으로 이미 알고 있는 값 (log_filename/ai_provider/created_at/server_metrics/rag_context)
    Returns:
        치환할 값 문자열 (근거 없으면 _NO_DATA)
    """
    if field_key.startswith("rag_context."):
        sub_key = field_key.split(".", 1)[1]
        rag = incident_meta.get("rag_context") or []
        first = rag[0] if rag and isinstance(rag[0], dict) else {}
        if sub_key == "guide_links":
            links = first.get("guide_links") or []
            joined = ", ".join(f"{g.get('name', '')} ({g.get('url', '')})" for g in links if isinstance(g, dict))
            return joined or _NO_DATA
        value = first.get(sub_key)
        return str(value) if value else _NO_DATA

    if field_key in ("log_filename", "ai_provider", "created_at", "server_metrics"):
        value = incident_meta.get(field_key)
        return str(value) if value else _NO_DATA

    value = (analysis_result or {}).get(field_key)
    if isinstance(value, list):
        if not value:
            return _NO_DATA
        # 레거시 report_generator.py의 목록 포맷 관례를 그대로 재사용
        # (priority_actions는 번호 목록, 그 외 목록형 필드는 불릿)
        if field_key == "priority_actions":
            return "\n".join(f"{i + 1}. {v}" for i, v in enumerate(value))
        return "\n".join(f"- {v}" for v in value)
    return str(value) if value else _NO_DATA


_EXECUTIVE_AUDIENCE_INSTRUCTION = (
    "이 보고서는 비IT 임원·경영진이 읽습니다. 전문적인 IT 용어(예외 클래스명, SQL 오류 코드, "
    "컬럼·테이블명, 프로토콜/기술 용어 등)를 그대로 쓰지 말고, 기술을 모르는 사람도 이해할 수 "
    "있는 쉬운 말로 풀어써서 설명하세요. 다만 사실관계·수치·인과관계는 왜곡하지 말고 정확하게 "
    "전달하세요."
)


def _build_fill_prompt(
    type_name: str, plain: list, table_fields: list, field_styles_by_key: dict,
    has_synthesis: bool, analysis_result: dict, incident_meta: dict, audience: str = "general",
) -> str:
    """양식 항목을 채우기 위한 프롬프트를 조립한다."""
    style_instruction = (
        "각 항목의 [작성 스타일]을 반드시 그대로 따라 값을 작성하세요 (날짜·시각 표기 형식, "
        "목록이면 번호식/불릿식 여부, 어투·존댓말 등 어휘·뉘앙스 포함)."
        if has_synthesis else
        "종합 분석이 아직 없으므로, 로그 분석 결과를 보고서에 어울리는 깔끔한 문구로 정리해서 작성하세요."
    )
    # 문체·형식(style_instruction)과는 독립적인 축이라 함께 적용된다 — 종합 분석 스타일을
    # 따르면서도 동시에 전문 용어만 쉬운 말로 풀어쓸 수 있다.
    audience_instruction = f"\n- {_EXECUTIVE_AUDIENCE_INSTRUCTION}" if audience == "executive" else ""
    return f"""당신은 IT 장애 분석 보고서 작성 전문가입니다.
"{type_name}" 보고서 양식의 각 항목을 아래 정보를 근거로 채워 submit_field_values 도구로 제출하세요.

[사용된 항목] (총 {len(plain)}개 — field_values를 반드시 이 개수·순서와 동일하게 반환)
{_format_plain_fields(plain, field_styles_by_key)}

[표 열 구성] (표 셀 항목이 있는 경우 이 순서로 table_rows를 채움)
{_format_table_fields(table_fields)}

[로그 분석 결과]
{_format_analysis_result(analysis_result)}

[이미 알고 있는 값 — 추측하지 말고 그대로 사용]
{_format_incident_meta(incident_meta)}

작성 지침:
- {style_instruction}{audience_instruction}
- value에는 레이블 뒤에 이어질 내용만 작성하세요 (레이블 자체는 포함하지 마세요 — 원본 양식에 이미 있습니다).
- field_values는 반드시 [사용된 항목] 개수만큼 빠짐없이 반환하고, 각 항목의 index에 그 목록의 번호를 정확히 기입하세요.
- 목록형·표 항목은 실제 근거 개수만큼 반복 구조(줄바꿈 나열 또는 표 행)로 채우세요.
- 로그 분석 결과에 없는 정보는 추측하지 말고 해당 항목의 value를 "{_NO_DATA}"로 채우세요.
- [이미 알고 있는 값]에 있는 정보는 그와 정확히 대응하는 항목이 [사용된 항목]에 있을 때만 그 항목의 value로 사용하세요.
  대응하는 항목이 [사용된 항목]에 없으면 그 정보는 완전히 무시하세요 — 다른 항목(예: 근거, 요약)의 value에 끼워 넣지 마세요.
- 사실과 추론을 혼용하지 마세요."""


# ── AI 호출 (report_type_analyzer_new.py와 동일한 tool_use 강제 패턴) ──────────

class ReportContentFillerNew:
    """등록된 보고서 양식의 캐노니컬 필드를 실제 인시던트 데이터로 채우는 서비스 (신규 구현).
    AI에게 완성된 보고서 "전문 텍스트"를 요청하는 대신, tool_use로 항목별 값(레이블 제외)만
    구조화된 형태로 요청한다. 값을 원본 문서 어디에 넣을지는 이 서비스가 아니라 렌더러
    (report_file_generator_new.py)가 1단계에서 뽑힌 label_text로 검색해 결정한다.
    """

    def fill_field_values_new(
        self, type_name: str, field_usage: list, synthesis: dict | None,
        analysis_result: dict, incident_meta: dict,
        provider: str, api_key: str, aws_credentials: dict | None = None,
        audience: str = "general",
    ) -> dict:
        """캐노니컬 필드를 채운 구조화된 값을 반환한다.

        Args:
            type_name: 보고서 타입명
            field_usage: 1단계 analyze_template_new 결과 (23개 캐노니컬 필드, 순서 고정)
            synthesis: 최신 종합 분석 결과 (field_styles 포함, 없으면 None)
            analysis_result: 인시던트 로그 분석 결과
            incident_meta: 결정론적으로 이미 알고 있는 값 (log_filename/ai_provider/created_at/server_metrics/rag_context)
            provider: AI 제공사 식별자 (claude/groq/bedrock)
            api_key: API 키
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
            audience: 독자 대상 ("general" 실무자/일반, "executive" 비IT 임원·경영진 —
                전문 용어를 쉬운 말로 풀어쓰도록 지시. 결정론적 폴백(fill_field_values_deterministic)은
                원본 값을 그대로 옮기므로 이 개념이 적용되지 않는다)
        Returns:
            {"field_values": [{"field","label","label_text","value"}], "table_rows": [[...]]}
        """
        plain = used_plain_fields(field_usage)
        table_fields = used_table_fields(field_usage)
        field_styles_by_key = {
            f["field"]: f["writing_rule"]
            for f in (synthesis.get("field_styles") if synthesis else []) or []
            if isinstance(f, dict) and f.get("writing_rule")
        }
        # logger.info("plain=%s, table_fields=%s, field_styles_by_key=%s", plain, table_fields, field_styles_by_key)

        prompt = _build_fill_prompt(
            type_name, plain, table_fields, field_styles_by_key,
            has_synthesis=bool(synthesis), analysis_result=analysis_result, incident_meta=incident_meta,
            audience=audience,
        )
        # logger.info("[report_content_filler_new] fill_field_values_new prompt:\n%s", prompt)

        result = self._call_ai_tool(provider, api_key, prompt, aws_credentials=aws_credentials)

        # logger.info("[report_content_filler_new] fill_field_values_new result: %s", result)

        slots = [None] * len(plain)
        if isinstance(result.get("field_values"), list):
            for item in result["field_values"]:
                if not isinstance(item, dict):
                    continue
                idx = item.get("index")
                if isinstance(idx, int) and 1 <= idx <= len(plain) and slots[idx - 1] is None:
                    slots[idx - 1] = item
        fv = [slot if slot is not None else {"value": _NO_DATA} for slot in slots]

        # 렌더러가 원본 문서에서 위치를 찾을 수 있도록, 1단계에서 뽑힌 캐노니컬 키·라벨 원문을 그대로 붙인다
        # (AI에게 되돌려 받지 않는다 — 값 생성과 위치 식별 책임을 분리해 오류 여지를 줄인다)
        enriched_fv = [
            {"field": f["field"], "label": f.get("label", ""), "label_text": f.get("label_text", ""), "value": item.get("value", "")}
            for f, item in zip(plain, fv)
        ]

        return {"field_values": enriched_fv, "table_rows": result.get("table_rows", [])}

    def fill_field_values_deterministic(self, field_usage: list, analysis_result: dict, incident_meta: dict) -> dict:
        """AI 호출 없이, analysis_result/incident_meta 원본 값을 캐노니컬 필드에 그대로 채운다.

        레거시 services/report_generator.py가 AI 연결 여부와 무관하게 str.format() 대입만으로
        항상 보고서를 만들어내던 것과 동일한 보장을 제공한다 — AI가 아예 연결되지 않았거나
        호출이 실패했을 때의 최종 폴백. 스타일(날짜 포맷·문체 등)은 반영하지 않고 원본 값을
        그대로 옮긴다는 점만 AI 경로(fill_field_values_new)와 다르다.

        Args:
            field_usage: 1단계 analyze_template_new 결과 (23개 캐노니컬 필드, 순서 고정)
            analysis_result: 인시던트 로그 분석 결과
            incident_meta: 결정론적으로 이미 알고 있는 값
        Returns:
            {"field_values": [...], "table_rows": [...]} — fill_field_values_new와 동일한 shape
        """
        plain = used_plain_fields(field_usage)
        table_fields = used_table_fields(field_usage)

        field_values = [
            {
                "field": f["field"], "label": f.get("label", ""), "label_text": f.get("label_text", ""),
                "value": _deterministic_value_for_field(f["field"], analysis_result, incident_meta),
            }
            for f in plain
        ]
        table_rows = self._build_deterministic_table_rows(table_fields, analysis_result, incident_meta)
        return {"field_values": field_values, "table_rows": table_rows}

    @staticmethod
    def _build_deterministic_table_rows(table_fields: list, analysis_result: dict, incident_meta: dict) -> list[list[str]]:
        """표 셀 필드를 행별로 채운다.

        리스트 값을 가진 필드(예: affected_components)의 최대 길이를 행 수로 삼고, 그 필드는
        인덱스별 값을, 스칼라 값을 가진 필드(예: impact)는 모든 행에 동일한 값을 반복한다.
        """
        if not table_fields:
            return []
        analysis_result = analysis_result or {}

        list_values: dict[str, list] = {}
        row_count = 1
        for f in table_fields:
            raw = analysis_result.get(f["field"])
            if isinstance(raw, list):
                list_values[f["field"]] = raw
                row_count = max(row_count, len(raw))

        rows = []
        for i in range(row_count):
            row = []
            for f in table_fields:
                items = list_values.get(f["field"])
                if items is not None:
                    row.append(str(items[i]) if i < len(items) and items[i] else _NO_DATA)
                else:
                    row.append(_deterministic_value_for_field(f["field"], analysis_result, incident_meta))
            rows.append(row)
        return rows

    def _call_ai_tool(self, provider: str, api_key: str, prompt: str, max_tokens: int = 8192, aws_credentials: dict | None = None) -> dict:
        """AI에게 submit_field_values 호출을 강제해 구조화된 결과를 받는다.

        실패해도 여기서 삼키지 않고 그대로 예외를 전파한다 — 호출부(routers/report_management_new.py)가
        이 예외를 잡아 fill_field_values_deterministic()(실제 analysis_result 값)로 폴백하므로,
        여기서 "_NO_DATA로 채운 빈 결과"를 반환해 실패를 감추는 것보다 실제 값이 채워진 폴백으로
        넘기는 편이 항상 더 낫다.
        """
        if provider == "claude":
            return self._call_claude_tool(api_key, prompt, max_tokens)
        if provider == "groq":
            return self._call_groq_tool(api_key, prompt, max_tokens)
        if provider == "bedrock":
            return self._call_bedrock_tool(api_key, prompt, max_tokens, aws_credentials)
        raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

    def _call_claude_tool(self, api_key: str, prompt: str, max_tokens: int) -> dict:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=max_tokens,
            tools=[_to_claude_tool(_TOOL_FIELD_VALUES)],
            tool_choice={"type": "tool", "name": _TOOL_FIELD_VALUES["name"]},
            messages=[{"role": "user", "content": prompt}],
        )
        for block in msg.content:
            if block.type == "tool_use":
                return block.input
        raise ValueError("tool_use 응답을 찾을 수 없습니다")

    def _call_groq_tool(self, api_key: str, prompt: str, max_tokens: int) -> dict:
        from groq import Groq
        client = Groq(api_key=api_key)
        resp = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            tools=[_to_groq_tool(_TOOL_FIELD_VALUES)],
            tool_choice={"type": "function", "function": {"name": _TOOL_FIELD_VALUES["name"]}},
            max_tokens=max_tokens,
        )
        tool_calls = resp.choices[0].message.tool_calls
        if not tool_calls:
            raise ValueError("tool_calls 응답을 찾을 수 없습니다")
        return json.loads(tool_calls[0].function.arguments)

    def _call_bedrock_tool(self, api_key: str, prompt: str, max_tokens: int, aws_credentials: dict | None) -> dict:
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
                    "tools": [_to_bedrock_tool(_TOOL_FIELD_VALUES)],
                    "toolChoice": {"tool": {"name": _TOOL_FIELD_VALUES["name"]}},
                },
            },
            [{"role": "user", "content": [{"text": prompt}]}],
        )
        for block in resp["output"]["message"]["content"]:
            if "toolUse" in block:
                return block["toolUse"]["input"]
        raise ValueError("toolUse 응답을 찾을 수 없습니다")
