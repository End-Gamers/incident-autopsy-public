from __future__ import annotations

import json
import re
from datetime import datetime


def parse_json_response(raw: str, fallback: dict) -> dict:
    """AI 응답 텍스트에서 JSON 객체를 파싱하여 반환한다.
    마크다운 코드블록 제거 후 파싱하며, 실패 시 json_repair로 보정한다.
    모두 실패하면 fallback 딕셔너리를 반환한다.

    Args:
        raw: AI 응답 텍스트
        fallback: 파싱 실패 시 반환할 기본 딕셔너리
    Returns:
        파싱된 딕셔너리 또는 fallback
    """
    text = re.sub(r'```(?:json)?\s*', '', raw).strip()
    start = text.find('{')
    end = text.rfind('}')
    if start != -1 and end != -1:
        text = text[start:end + 1]
    # 1차: 그대로 파싱
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        pass
    # 2차: json_repair로 보정 후 파싱
    try:
        from json_repair import repair_json
        result = repair_json(text, return_objects=True)
        if isinstance(result, dict):
            return result
    except Exception:
        pass
    return dict(fallback)


def build_analyze_prompt(log_content: str, all_type_requirements: list | None) -> str:
    """로그 분석 프롬프트를 생성한다.
    등록된 보고서 타입별 요구사항이 있으면 타입별로 채울 수 있는 항목을 추출하도록 요청한다.

    Args:
        log_content: 분석할 로그 텍스트
        all_type_requirements: 보고서 타입별 요구사항 리스트
            [{"type_id": str, "type_name": str, "requirements": [{"field": str, "description": str}]}]
            없으면 None
    Returns:
        완성된 프롬프트 문자열
    """
    base = (
        '당신은 IT 시스템 장애 분석 전문가입니다.\n'
        '아래 제니퍼 AMP 로그를 분석하여 다음 항목을 JSON 형식으로만 응답해주세요. 다른 텍스트는 포함하지 마세요.\n\n'
        '{\n'
        '  "error_type": "오류 케이스 분류 (예: DB 연결 오류, 메모리 누수, 네트워크 타임아웃, NullPointerException 등)",\n'
        '  "severity": "심각도 — Critical / High / Medium / Low 중 하나만 선택",\n'
        '  "error_location": "오류 발생 위치 (클래스명, 메서드명, 서버명, 포트 등 로그에서 확인된 정보)",\n'
        '  "incident_time": "로그에서 추출한 장애 발생 추정 시각 (YYYY-MM-DD HH:MM 형식, 확인 불가 시 빈 문자열)",\n'
        '  "cause": "장애 원인 (2~3문장으로 명확하게)",\n'
        '  "evidence": "원인 근거 (타임스탬프, 에러코드, 스택트레이스 등을 직접 인용하며 상세하게)",\n'
        '  "action_items": ["즉시 조치해야 할 사항 1", "즉시 조치해야 할 사항 2"],\n'
        '  "impact": "영향 범위 (서비스, 트랜잭션, 사용자 영향)",\n'
        '  "affected_components": ["영향받은 서비스/컴포넌트 1", "영향받은 서비스/컴포넌트 2"],\n'
        '  "recommendation": "재발 방지 권고사항 (장기적 관점에서 단계별로)"\n'
        '}'
    )

    if all_type_requirements:
        type_sections = []
        for t in all_type_requirements:
            req_lines = "\n".join(
                f'  - {r["field"]}: {r.get("description", "")}' for r in t["requirements"]
            )
            type_sections.append(
                f'[{t["type_name"]} (type_id: {t["type_id"]})]\n{req_lines}'
            )

        base += (
            '\n\n아래 등록된 보고서 타입별 요구사항 중 로그 내용에서 확인할 수 있는 항목만 채워주세요. '
            '로그에서 확인할 수 없는 항목은 생략해도 됩니다.\n'
            '위 JSON에 "report_fields" 키를 추가하여 함께 반환하세요.\n\n'
            + "\n\n".join(type_sections)
            + '\n\n"report_fields" 형식:\n'
            '[{"type_id": "타입ID", "type_name": "타입명", "field": "항목명", "value": "추출된 내용"}]'
        )

    base += f'\n\n[로그 내용]\n{log_content}'
    return base


def build_fill_report_prompt(
    template_text: str, analysis_result: dict,
    ai_guidance: str = "", type_id: str = "",
    similar_report: dict | None = None,
) -> str:
    """보고서 양식과 분석 결과를 받아 AI 채우기 프롬프트를 생성한다.
    종합 분석 지침, 기추출 항목, 유사 완료 보고서를 함께 참조한다.

    Args:
        template_text: 보고서 양식 텍스트
        analysis_result: 로그 분석 결과 딕셔너리
        ai_guidance: 종합 분석에서 추출한 보고서 작성 지침 (선택)
        type_id: 생성 대상 보고서 타입 UUID (report_fields 필터링용, 선택)
        similar_report: 유사 완료 보고서 {"analysis": dict, "report_text": str, "filename": str} (선택)
    Returns:
        완성된 프롬프트 문자열
    """
    today = datetime.now().strftime("%Y-%m-%d")
    ar = analysis_result

    action_items = ar.get("action_items") or []
    if isinstance(action_items, list):
        action_items_text = "\n".join(f"  {i+1}. {item}" for i, item in enumerate(action_items))
    else:
        action_items_text = str(action_items)

    components = ar.get("affected_components") or []
    components_text = ", ".join(components) if isinstance(components, list) else str(components)

    guidance_section = f"""
[보고서 작성 지침 - 과거 사례 종합 분석 기반]
{ai_guidance}
""" if ai_guidance else ""

    # 로그 분석 시 기추출된 해당 타입의 report_fields
    pre_filled = [
        f for f in (ar.get("report_fields") or [])
        if isinstance(f, dict) and f.get("type_id") == type_id and f.get("value")
    ] if type_id else []

    pre_filled_section = ""
    if pre_filled:
        lines = "\n".join(f'  - {f["field"]}: {f["value"]}' for f in pre_filled)
        pre_filled_section = f"\n[로그 분석 시 기추출된 보고서 항목]\n{lines}\n"

    # 유사 완료 보고서 참조 섹션
    similar_section = ""
    if similar_report:
        sa = similar_report.get("analysis") or {}
        ref_lines = []
        if sa.get("error_type"):
            ref_lines.append(f"오류 타입: {sa['error_type']}")
        if sa.get("solution"):
            ref_lines.append(f"해결 방안: {sa['solution']}")
        if sa.get("ai_reference"):
            ref_lines.append(f"AI 참고: {sa['ai_reference']}")
        filled = sa.get("requirements_filled") or []
        if filled:
            ref_lines.append("항목별 작성 내용:")
            for f in filled:
                ref_lines.append(f"  - {f['field']}: {f.get('value', '')}")
        # 추가/삭제 항목 반영 지침
        added = sa.get("added_fields") or []
        removed = sa.get("removed_fields") or []
        if added:
            ref_lines.append("유사 사례에서 추가된 항목 (이번 보고서에도 필요 시 추가):")
            for f in added:
                ref_lines.append(f"  + {f['field']}: {f.get('reason', '')}")
        if removed:
            ref_lines.append("유사 사례에서 삭제된 항목 (이번 보고서에서도 생략 가능):")
            for f in removed:
                ref_lines.append(f"  - {f['field']}: {f.get('reason', '')}")
        report_text = similar_report.get("report_text", "")
        if report_text:
            ref_lines.append(f"\n[유사 사례 보고서 전문 ({similar_report.get('filename', '')})]\n{report_text}")
        if ref_lines:
            similar_section = "\n[유사 완료 보고서 참조 - 동일/유사 오류 타입의 가장 최근 사례]\n" + "\n".join(ref_lines) + "\n"

    return f"""당신은 IT 장애 분석 보고서 작성 전문가입니다.
아래 AI 분석 결과를 바탕으로 보고서 양식의 각 항목을 채워 완성된 보고서를 작성해주세요.
보고서 작성(보고) 날짜는 오늘({today})로 넣어주세요.
{guidance_section}
[AI 분석 결과]
오류 케이스: {ar.get('error_type') or '-'}
심각도: {ar.get('severity') or '-'}
발생 위치: {ar.get('error_location') or '-'}
추정 발생 시각: {ar.get('incident_time') or '-'}
장애 원인: {ar.get('cause') or '-'}
원인 근거: {ar.get('evidence') or '-'}
즉시 조치 사항:
{action_items_text or '  -'}
영향 범위: {ar.get('impact') or '-'}
영향 컴포넌트: {components_text or '-'}
재발 방지 권고: {ar.get('recommendation') or '-'}
{pre_filled_section}{similar_section}
[보고서 양식]
{template_text}

위 양식의 각 항목을 분석 결과를 근거로 최대한 채워 완성된 보고서만 반환해주세요.

★ 구조 규칙 (최우선, 반드시 준수):
- 양식 텍스트의 각 줄은 문서의 단락 또는 표 셀 단락에 1:1 대응됩니다. 줄 수와 순서를 절대 변경하지 마세요.
- 표(테이블) 데이터를 마크다운 표 형식(| 기호로 열 구분)으로 절대 변환하지 마세요. 각 셀의 내용은 독립된 줄로 그대로 반환하세요.
- 표 구조: 각 행에서 첫 번째 셀은 항목 레이블(예: "담당자", "조치일시")이고, 두 번째 셀부터 해당 항목의 데이터를 채웁니다. 레이블 텍스트는 절대 수정하지 마세요.
- 표의 데이터 셀에 이미 내용이 있는 경우(예: "홍길동", "YYYY-MM-DD HH:MM", "팀장") 이는 입력 형식 참조용 예시입니다. 동일한 형식으로 실제 분석 결과 데이터를 채워 넣으세요. 채울 실제 데이터가 없으면 빈 줄로 두세요. 예시 텍스트를 그대로 남기지 마세요.
- 채울 수 있는 데이터가 없는 표 행의 데이터 셀은 빈 줄로 두세요. 억측하여 임의로 채우지 마세요.
- 공백·들여쓰기·줄 간격 등 기존 텍스트의 형식을 그대로 유지하세요.

★ 절대 금지 (보고서 내용 오염 방지):
- AI 분석 과정·방법론에 대한 설명을 보고서에 절대 포함하지 마세요.
- 날짜 불일치, 데이터 부재 등에 대한 괄호 주석이나 부연 설명을 추가하지 마세요. 예: "(보고 날짜가 장애 발생일과 상이하나...)", "(로그에서 확인 불가)", "(AI 분석 기준)"
- 확인되지 않은 내용은 해당 칸을 빈 상태로 두세요. 설명 문장을 채워 넣지 마세요.

반드시 아래 규칙도 따르세요:
1. 양식의 구조, 형식, 레이아웃을 최대한 그대로 유지하세요. 항목 제목이나 표 구조를 임의로 변경하지 마세요.
2. 보고서에 제목 항목이 있다면 이번 장애의 구체적인 시스템명과 오류 내용을 담은 짧은 제목을 생성하세요. 날짜·연도·기간은 절대 포함하지 마세요. "오류 경과 보고", "장애 보고서" 같은 일반적인 표현은 사용하지 마세요. [] 괄호는 사용하지 마세요. 예: "결제 서비스 카드 승인 타임아웃", "공통 UC 모듈 전기차 보험료 과다산출"
2-1. 보고서 양식에 "제목"이라는 플레이스홀더 텍스트가 있다면(예: 셀에 "제목" 한 단어만 있는 경우), 그 텍스트를 생성된 실제 제목으로 교체하세요.
3. 분석 결과에서 확인할 수 없는 항목은 해당 칸을 빈 상태로 두세요. "-"나 임의의 내용을 채워넣지 마세요.
4. 유사 사례에서 추가된 항목이 있으면, 이번 보고서 내용과 관련이 있을 경우 동일하게 추가하세요.
5. 유사 사례에서 삭제된 항목이 있으면, 이번 보고서에서도 불필요하다고 판단될 경우 생략하세요.
6. 설명이나 추가 텍스트 없이 완성된 보고서 텍스트만 반환하세요."""
