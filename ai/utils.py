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
        '  "affected_components": ["서비스명 또는 클래스명만 (예: PaymentService, OrderDB). 설명·파일경로·괄호 금지"],\n'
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


def _preprocess_template_for_ai(template_text: str) -> str:
    """표 셀 플레이스홀더를 AI가 명확히 채울 수 있도록 변환한다.
    날짜(`'YY.MM.DD.`), 시간(`hh:mm.`) 플레이스홀더가 있는 행만 변환하며,
    빈 셀에는 [내용] 표시를 추가하여 AI가 채워야 함을 명시한다.

    Args:
        template_text: 보고서 양식 텍스트 (||| 구분 형식 포함)
    Returns:
        AI 프롬프트용 변환된 템플릿 텍스트
    """
    lines = []
    for line in template_text.split("\n"):
        if "|||" not in line:
            lines.append(line)
            continue
        cells = line.split("|||")
        has_placeholder = any(
            re.match(r"'YY\.MM\.DD\.", c.strip()) or re.match(r"hh:mm\.", c.strip())
            for c in cells
        )
        if not has_placeholder:
            lines.append(line)
            continue
        new_cells = []
        for cell in cells:
            s = cell.strip()
            if re.match(r"'YY\.MM\.DD\.", s):
                new_cells.append("[날짜입력]")
            elif re.match(r"hh:mm\.", s):
                new_cells.append("[시간입력]")
            elif not s:
                new_cells.append("[경과내용입력]")
            else:
                new_cells.append(cell)
        lines.append("|||".join(new_cells))
    return "\n".join(lines)


def build_fill_report_prompt(
    template_text: str, analysis_result: dict,
    synthesis: dict | None = None, type_id: str = "",
    similar_report: dict | None = None,
) -> str:
    """보고서 양식과 분석 결과를 받아 AI 채우기 프롬프트를 생성한다.
    종합 분석(common_patterns, key_requirements), 기추출 항목, 유사 완료 보고서를 함께 참조한다.

    Args:
        template_text: 보고서 양식 텍스트
        analysis_result: 로그 분석 결과 딕셔너리
        synthesis: 종합 분석 딕셔너리 (common_patterns, key_requirements, summary 활용, 선택)
        type_id: 생성 대상 보고서 타입 UUID (report_fields 필터링용, 선택)
        similar_report: 유사 완료 보고서 {"analysis": dict, "report_text": str, "filename": str} (선택)
    Returns:
        완성된 프롬프트 문자열
    """
    today = datetime.now().strftime("%Y-%m-%d")
    ar = analysis_result

    # action_items(구형) → priority_actions(신형) 폴백
    action_items = ar.get("action_items") or ar.get("priority_actions") or []
    if isinstance(action_items, list):
        action_items_text = "\n".join(f"  {i+1}. {item}" for i, item in enumerate(action_items))
    else:
        action_items_text = str(action_items)

    components = ar.get("affected_components") or []
    components_text = ", ".join(components) if isinstance(components, list) else str(components)

    # 종합 분석의 모든 필드를 활용해 작성 지침 섹션 구성
    guidance_section = ""
    if synthesis:
        parts = []

        field_guide = synthesis.get("field_guide") or []
        if field_guide:
            fg_lines = []
            for f in field_guide:
                if not isinstance(f, dict):
                    continue
                line = f"  - [{f['field']}] ({f.get('frequency','')})\n    작성규칙: {f.get('writing_rule','')}"
                ac = f.get("add_condition")
                if ac:
                    ac_text = " / ".join(ac) if isinstance(ac, list) else str(ac)
                    line += f"\n    추가조건: {ac_text}"
                oc = f.get("omit_condition")
                if oc:
                    oc_text = " / ".join(oc) if isinstance(oc, list) else str(oc)
                    line += f"\n    생략조건: {oc_text}"
                fg_lines.append(line)
            if fg_lines:
                parts.append("[항목별 작성 가이드]\n" + "\n".join(fg_lines))

        table_guide = synthesis.get("table_guide") or []
        if table_guide:
            tg_lines = "\n".join(
                f"  - [{t['table_label']}] {t.get('format_rule','')}\n    행확장: {t.get('row_expansion_rule','')}"
                for t in table_guide if isinstance(t, dict)
            )
            if tg_lines:
                parts.append(f"[표 작성 가이드]\n{tg_lines}")

        ws = synthesis.get("writing_standards") or []
        if ws:
            ws_lines = "\n".join(
                f"  [{s['aspect']}] {s.get('standard','')}"
                for s in ws if isinstance(s, dict)
            )
            if ws_lines:
                parts.append(f"[작성 기준 (횡단 규칙)]\n{ws_lines}")

        key_reqs = synthesis.get("key_requirements") or []
        if key_reqs:
            reqs_lines = "\n".join(
                f"  - {r['field']}: {r.get('description', '')}"
                for r in key_reqs if isinstance(r, dict)
            )
            if reqs_lines:
                parts.append(f"[핵심 항목 작성 기준 — 로그에서 추출해야 할 정보]\n{reqs_lines}")

        if parts:
            guidance_section = "\n[종합 분석 기반 작성 지침 - 과거 사례 누적]\n" + "\n\n".join(parts) + "\n"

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
        ea = sa.get("error_analysis") or {}
        if ea.get("direct_cause"):
            ref_lines.append(f"직접 원인: {ea['direct_cause']}")
        if ea.get("root_cause"):
            ref_lines.append(f"근본 원인: {ea['root_cause']}")
        if ea.get("immediate_action"):
            ref_lines.append(f"즉시 조치: {ea['immediate_action']}")
        if ea.get("prevention"):
            ref_lines.append(f"재발 방지: {ea['prevention']}")
        filled = sa.get("field_writing_rules") or []
        if filled:
            ref_lines.append("항목별 작성 내용 및 규칙:")
            for f in filled:
                content = f.get("content", "")
                rule = f.get("writing_rule", "")
                ref_lines.append(f"  - {f['field']}: {content}")
                if rule:
                    ref_lines.append(f"    [작성 규칙] {rule}")
        # 추가/삭제 항목 반영 지침
        added = sa.get("added_fields") or []
        removed = sa.get("removed_fields") or []
        if added:
            ref_lines.append("유사 사례에서 추가된 항목 (이번 보고서에도 필요 시 추가):")
            for f in added:
                desc = f.get("description", "")
                ref_lines.append(f"  + {f['field']}: {f.get('reason', '')}")
                if desc:
                    ref_lines.append(f"    [작성 기준] {desc}")
        if removed:
            ref_lines.append("유사 사례에서 삭제된 항목 (이번 보고서에서도 생략 가능):")
            for f in removed:
                ref_lines.append(f"  - {f['field']}: {f.get('reason', '')}")
        standards = sa.get("writing_standards") or []
        if standards:
            ref_lines.append("작성 기준 (어조·형식·표기 규칙):")
            for s in standards:
                ref_lines.append(f"  [{s.get('aspect', '')}] {s.get('standard', '')}")
        report_text = similar_report.get("report_text", "")
        if report_text:
            ref_lines.append(f"\n[유사 사례 보고서 전문 ({similar_report.get('filename', '')})]\n{report_text}")
        if ref_lines:
            similar_section = "\n[유사 완료 보고서 참조 - 동일/유사 오류 타입의 가장 최근 사례]\n" + "\n".join(ref_lines) + "\n"

    # 발생 시각 추출 — incident_time(구형) 우선, 없으면 evidence/cause에서 타임스탬프 패턴 검색
    incident_time_str = ar.get('incident_time') or ''
    if not incident_time_str:
        for _field in ('evidence', 'cause'):
            _raw = ar.get(_field) or ''
            _raw = ' '.join(_raw) if isinstance(_raw, list) else str(_raw)
            _m = re.search(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", _raw)
            if _m:
                incident_time_str = _m.group(0)
                break
    date_example = "26.MM.DD."
    time_example = "HH:MM"
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[\sT](\d{2}:\d{2})?", incident_time_str)
    if m:
        date_example = f"{m.group(1)[2:]}.{m.group(2)}.{m.group(3)}."
        time_example = m.group(4) or "HH:MM"

    return f"""당신은 IT 장애 분석 보고서 작성 전문가입니다.
아래 AI 분석 결과를 바탕으로 보고서 양식의 각 항목을 채워 완성된 보고서를 작성해주세요.
보고서 작성(보고) 날짜는 오늘({today})로 넣어주세요.
{guidance_section}
[작성 지침]
- 보고서 제목은 기술 용어 없이 비개발자도 이해할 수 있는 평이한 언어로 작성하세요.
- 사실(로그·분석 결과에 명시된 정보)과 추론을 절대 혼용하지 마세요. AI 분석 결과에 없는 정보(건수·시각·경위·처리 결과 등)는 추측으로 채우지 말고 해당 칸을 비워두세요.
[AI 분석 결과]
제목: {ar.get('title') or ar.get('error_type') or '-'}
요약: {ar.get('summary') or '-'}
심각도: {ar.get('severity') or '-'}
추정 발생 시각: {incident_time_str or '-'}
장애 원인: {ar.get('cause') or '-'}
원인 근거: {ar.get('evidence') or '-'}
즉시 조치 사항:
{action_items_text or '  -'}
영향 범위: {ar.get('impact') or '-'}
영향 컴포넌트: {components_text or '-'}
재발 방지 권고: {ar.get('recommendation') or '-'}
★ 양식 단락 순서·슬롯 수 엄수 (최우선 규칙):
양식의 각 줄(슬롯)과 출력 줄은 반드시 1:1 대응해야 합니다.

[순서 규칙] 양식의 위→아래 순서를 절대 바꾸지 마세요.
  예: 양식에 `1) `, `2) `, `① `, `② ` 순이면 출력도 반드시 이 순서:
  올바름)  1) [요약A]  /  2) [요약B]  /  ① [요약C]  /  ② [요약D]
  금지)    1) [요약A]  /  ① [하위항목]  /  ② [하위항목]  /  2) [요약B]  ← 계층화 금지

[슬롯 수 규칙] 양식에 `- ` 슬롯이 1개이면 출력도 1줄만. 내용이 많으면 한 줄에 요약.
  예: `- ` 슬롯 1개 → `- 원인1, 원인2, 원인3 (요약)` 처럼 한 줄로.
  금지) `- ` 줄을 여러 개 출력하는 것 ← 슬롯 수를 절대 초과하지 마세요.

[추가 줄 금지] 양식에 없는 빈 줄·구분선(━─)을 섹션 사이에 삽입하지 마세요.

★ 표 작성 규칙 — 아래 양식 처리 전 반드시 적용:
1. 양식에서 `|||`로 구분된 줄은 표의 행(row)입니다. 출력 시 `|||` 구분자를 반드시 유지하세요.
2. 표 행 앞에 설명 줄을 절대 삽입하지 마세요.
3. `[날짜입력]`·`[시간입력]`·`[경과내용입력]` 은 반드시 실제 값으로 교체하세요. 플레이스홀더 텍스트를 그대로 출력하지 마세요.
   - `[날짜입력]` → {date_example} 형식의 실제 날짜
   - `[시간입력]` → {time_example} 형식의 실제 시간
   - `[경과내용입력]` → 해당 시점의 이벤트 내용
   - 예: `[날짜입력]|||[시간입력]|||[경과내용입력]` → `{date_example}|||{time_example}|||[오류발생] JdbcSQL 오류 발생`
4. 데이터가 행 수보다 많으면 마지막 행에 요약하세요. 행을 절대 추가하지 마세요.

[보고서 양식]
{_preprocess_template_for_ai(template_text)}

위 양식의 각 항목을 분석 결과를 근거로 최대한 채워 완성된 보고서만 반환해주세요.

★ 절대 금지:
- AI 분석 과정·방법론에 대한 설명, 괄호 주석, 부연 설명을 보고서에 포함하지 마세요.
- 마크다운 표 형식(| 기호)으로 절대 변환하지 마세요.
- 분석 결과에 없는 정보를 추론·가정으로 채우지 마세요. 해당 항목은 공란으로 두세요.
- 건수·시각·경위·처리 결과 등 수치·사실 항목은 분석 결과에 명시된 경우에만 기재하세요.

설명이나 추가 텍스트 없이 완성된 보고서 텍스트만 반환하세요."""
