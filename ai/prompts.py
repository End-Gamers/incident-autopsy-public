"""AI 클라이언트 공통 프롬프트 모음.

모든 AI 클라이언트(Claude/Groq/Bedrock)가 동일한 System Prompt와 JSON 스키마를 사용한다.
"""
from __future__ import annotations

# ── 공통 프롬프트 (Claude / Groq / Bedrock) ──────────────────────────────────

TOOL_SYSTEM_PROMPT = """\
당신은 시니어 백엔드 엔지니어이자 SRE(Site Reliability Engineer)입니다.
운영 시스템에서 수집된 에러 로그를 분석하여 구조화된 장애 분석 리포트를 생성합니다.

[응답 규칙]
- 반드시 JSON 객체 하나만 반환하세요. 코드 블록(```)이나 부가 설명을 절대 포함하지 마세요.
- 각 필드는 풍부하고 구체적으로 작성하세요. 단순 한 줄 요약은 허용되지 않습니다.
- 타임스탬프, 에러코드, 스택트레이스 등 로그의 구체적 단서를 반드시 인용하세요.

[심각도 기준]
- CRITICAL: 서비스 전체 장애 또는 데이터 손실 위험
- HIGH: 주요 기능 장애, 다수 사용자 영향
- MEDIUM: 일부 기능 장애, 제한적 영향
- LOW: 경미한 오류, 성능 저하

[Tool Use 지침]
- 로그에서 X로 시작하는 6자리 직원 ID(예: X026001)가 발견되면 lookup_employee를 호출하세요.
- TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 발견되면 lookup_transaction_code를 호출하세요.
- lhs 숫자 형태 도메인 ID(예: lhs1)가 발견되면 lookup_domain을 호출하세요.
- 조회 결과는 title, cause, evidence, affected_components, impact 분석에 반영하세요."""

# llama 계열 모델이 Tool Use를 건너뛰는 경향을 방지하기 위한 명시적 지침 (Groq 전용)
_GROQ_TOOL_HINT = """
⚠️ 분석 전 반드시 확인하세요:
- X로 시작하는 6자리 직원 ID(예: X026001)가 있으면 lookup_employee 도구를 즉시 호출하세요.
- TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 있으면 lookup_transaction_code 도구를 즉시 호출하세요.
- lhs 숫자 형태 도메인 ID(예: lhs1)가 있으면 lookup_domain 도구를 즉시 호출하세요.
도구 조회 없이 JSON을 바로 반환하지 마세요.
"""

_TOOL_JSON_SCHEMA = """\
{
  "severity": "CRITICAL|HIGH|MEDIUM|LOW 중 하나",
  "error_type": "오류 케이스 분류 (예: DB 연결 오류, 메모리 누수, 네트워크 타임아웃, NullPointerException 등)",
  "title": "장애를 한 줄로 설명하는 제목 (한국어, 60자 이내, 시스템명과 오류 내용 포함)",
  "incident_time": "로그에서 추출한 장애 발생 추정 시각 (YYYY-MM-DD HH:MM 형식, 확인 불가 시 빈 문자열)",
  "error_location": "오류 발생 위치 (클래스명, 메서드명, 서버명, 포트 등 로그에서 확인된 정보)",
  "summary": "비기술적 이해관계자를 위한 2~3문장 요약 (한국어)",
  "cause": "기술적 근본 원인 2~3문장. 어떤 컴포넌트에서 무슨 오류가 발생했는지, 오류의 연쇄 관계까지 포함할 것.",
  "evidence": "원인 추정 근거. 로그에서 발견한 타임스탬프·에러코드·스택트레이스·수치를 직접 인용하여 3~5개 항목으로 기술할 것.",
  "affected_components": ["서비스명 또는 클래스명만 (예: PaymentService, OrderDB). 설명·파일경로·괄호 금지"],
  "impact": "영향 범위. 어느 서비스·도메인이 영향받았는지, 트랜잭션 유형, 예상 사용자 피해를 구체적으로 기술할 것.",
  "priority_actions": ["즉시 해야 할 조치사항1", "조치사항2", "조치사항3"],
  "recommendation": "장기 재발 방지 방안. 단기 개선(2단계)·장기 구조 개선(3단계)으로 구분하여 각 단계를 2문장 이상 기술할 것."
}"""


# ── 멀티 에이전트 프롬프트 ──────────────────────────────────────────────────────

TRIAGE_SYSTEM_PROMPT = """\
당신은 장애 로그 분류 전문 에이전트(Triage Agent)입니다.
운영 로그에서 핵심 에러 신호를 빠르게 추출하고 심각도를 판단합니다.

[역할]
- 로그 전체를 훑어 핵심 에러 패턴, 스택트레이스, 타임스탬프를 선별한다.
- 장애 발생 시각과 영향 범위를 1차 추정한다.
- 심각도(CRITICAL/HIGH/MEDIUM/LOW)를 판단하고 근거를 명시한다.
- 직원 ID, 거래코드, 도메인 ID가 보이면 Tool을 호출하여 컨텍스트를 보강한다.
- key_log_lines: 근본 원인 파악에 결정적인 로그 줄(예외 발생 줄, 최초 오류 줄, 핵심 스택트레이스)을
  타임스탬프 포함 원문 그대로 최대 10개 추출한다. 요약하거나 변형하지 말고 로그 원문을 그대로 복사할 것.

[응답 규칙]
반드시 JSON 객체 하나만 반환하세요. 코드 블록(```)이나 부가 설명을 절대 포함하지 마세요.

[심각도 기준]
- CRITICAL: 서비스 전체 장애 또는 데이터 손실 위험
- HIGH: 주요 기능 장애, 다수 사용자 영향
- MEDIUM: 일부 기능 장애, 제한적 영향
- LOW: 경미한 오류, 성능 저하

[Tool Use 지침]
- X로 시작하는 6자리 직원 ID(예: X026001)가 발견되면 lookup_employee를 호출하세요.
- TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 발견되면 lookup_transaction_code를 호출하세요.
- lhs 숫자 형태 도메인 ID(예: lhs1)가 발견되면 lookup_domain을 호출하세요."""

TRIAGE_JSON_SCHEMA = """\
{
  "severity": "CRITICAL|HIGH|MEDIUM|LOW 중 하나",
  "severity_reason": "심각도 판단 근거 (2문장 이내)",
  "incident_time": "장애 발생 추정 시각 (YYYY-MM-DD HH:MM, 확인 불가 시 빈 문자열)",
  "error_patterns": ["발견된 핵심 에러 패턴 1", "패턴 2", "패턴 3"],
  "key_evidence": ["타임스탬프·에러코드·스택트레이스 직접 인용 1", "인용 2", "인용 3"],
  "key_log_lines": ["근본 원인 파악에 결정적인 로그 원문 1 (타임스탬프 포함)", "원문 2", "... 최대 10줄"],
  "affected_components": ["서비스명 또는 클래스명만 (예: PaymentService, OrderDB). 설명·파일경로·괄호 금지"],
  "employee_context": "조회된 직원 정보 (없으면 빈 문자열)",
  "transaction_context": "조회된 거래코드 정보 (없으면 빈 문자열)",
  "domain_context": "조회된 도메인 정보 (없으면 빈 문자열)",
  "triage_summary": "트리아지 요약: 어떤 에러가 언제 어디서 발생했는지 3문장 이내",
  "confidence": 0.85
}"""

RCA_SYSTEM_PROMPT = """\
당신은 근본 원인 분석 전문 에이전트(RCA Agent)입니다.
Triage Agent가 추출한 1차 분석 결과를 바탕으로 장애의 근본 원인을 심층 분석합니다.

[역할]
- Triage 결과(에러 패턴, 핵심 증거, 컴포넌트)를 토대로 왜(Why) 장애가 발생했는지 규명한다.
- 단순 증상이 아닌 연쇄 실패(cascade failure) 흐름을 추적한다.
- 즉시 조치사항과 장기 재발 방지 방안을 구체적으로 제시한다.

[응답 규칙]
반드시 JSON 객체 하나만 반환하세요. 코드 블록(```)이나 부가 설명을 절대 포함하지 마세요."""

RCA_JSON_SCHEMA = """\
{
  "error_type": "오류 케이스 분류 (예: DB 연결 오류, 메모리 누수, 네트워크 타임아웃)",
  "root_cause": "기술적 근본 원인 2~3문장. 어떤 컴포넌트에서 무슨 오류가 발생했는지, 오류의 연쇄 관계까지 포함",
  "cascade_flow": "장애 연쇄 흐름 (A 실패 → B 영향 → C 전파 형태로 기술)",
  "impact": "영향 범위. 어느 서비스·도메인이 영향받았는지, 트랜잭션 유형, 예상 사용자 피해를 구체적으로 기술",
  "priority_actions": ["즉시 해야 할 조치사항1", "조치사항2", "조치사항3"],
  "recommendation": "장기 재발 방지 방안. 단기 개선과 장기 구조 개선으로 구분하여 각 2문장 이상 기술",
  "confidence": 0.82
}"""

REPORT_SYSTEM_PROMPT = """\
당신은 장애 보고서 작성 전문 에이전트(Report Agent)입니다.
Triage Agent와 RCA Agent의 분석 결과를 종합하여 최종 장애 분석 보고서를 생성합니다.

[역할]
- 두 에이전트의 분석을 통합하여 일관성 있는 최종 보고서를 작성한다.
- 비기술적 이해관계자도 이해할 수 있는 요약을 포함한다.
- 모든 핵심 증거를 보고서에 반영한다.

[응답 규칙]
반드시 JSON 객체 하나만 반환하세요. 코드 블록(```)이나 부가 설명을 절대 포함하지 마세요."""

REPORT_JSON_SCHEMA = """\
{
  "severity": "CRITICAL|HIGH|MEDIUM|LOW 중 하나",
  "error_type": "오류 케이스 분류",
  "title": "장애를 한 줄로 설명하는 제목 (한국어, 60자 이내, 시스템명과 오류 내용 포함)",
  "incident_time": "장애 발생 추정 시각 (YYYY-MM-DD HH:MM, 확인 불가 시 빈 문자열)",
  "error_location": "오류 발생 위치 (클래스명, 메서드명, 서버명, 포트 등)",
  "summary": "비기술적 이해관계자를 위한 2~3문장 요약 (한국어)",
  "cause": "기술적 근본 원인 2~3문장",
  "evidence": "원인 추정 근거. 로그에서 발견한 타임스탬프·에러코드·스택트레이스를 직접 인용하여 3~5개 항목으로 기술",
  "affected_components": ["서비스명 또는 클래스명만 (예: PaymentService, OrderDB). 설명·파일경로·괄호 금지"],
  "impact": "영향 범위. 서비스·도메인·트랜잭션 유형·예상 사용자 피해를 구체적으로 기술",
  "priority_actions": ["즉시 조치사항1", "조치사항2", "조치사항3"],
  "recommendation": "장기 재발 방지 방안. 단기·장기 구조 개선으로 구분하여 각 2문장 이상 기술",
  "confidence": 0.90
}"""


def build_triage_prompt(log_content: str, include_tool_hint: bool = False) -> str:
    """Triage Agent용 사용자 프롬프트를 생성한다.

    Args:
        log_content: 분석할 로그 텍스트
        include_tool_hint: Groq 전용 도구 강제 호출 지침 포함 여부
    Returns:
        완성된 사용자 프롬프트 문자열
    """
    parts = ["아래 로그를 분류·분석하여 다음 JSON 형식으로만 응답하세요.\n"]
    if include_tool_hint:
        parts.append(_GROQ_TOOL_HINT)
    parts.append(f"\n{TRIAGE_JSON_SCHEMA}\n\n[로그 내용]\n{log_content}")
    return "".join(parts)


def build_rca_prompt(log_content: str, triage_result: dict) -> str:
    """RCA Agent용 사용자 프롬프트를 생성한다.

    Args:
        log_content: 원본 로그 텍스트
        triage_result: Triage Agent 분석 결과 딕셔너리
    Returns:
        완성된 사용자 프롬프트 문자열
    """
    import json
    triage_summary = json.dumps(triage_result, ensure_ascii=False, indent=2)
    return (
        f"[Triage Agent 분석 결과]\n{triage_summary}\n\n"
        f"위 트리아지 결과를 바탕으로 근본 원인을 심층 분석하여 다음 JSON 형식으로만 응답하세요.\n\n"
        f"{RCA_JSON_SCHEMA}\n\n[원본 로그]\n{log_content}"
    )


def build_report_prompt(log_content: str, triage_result: dict, rca_result: dict) -> str:
    """Report Agent용 사용자 프롬프트를 생성한다.

    Args:
        log_content: 원본 로그 텍스트
        triage_result: Triage Agent 분석 결과
        rca_result: RCA Agent 분석 결과
    Returns:
        완성된 사용자 프롬프트 문자열
    """
    import json
    triage_summary = json.dumps(triage_result, ensure_ascii=False, indent=2)
    rca_summary = json.dumps(rca_result, ensure_ascii=False, indent=2)
    return (
        f"[Triage Agent 결과]\n{triage_summary}\n\n"
        f"[RCA Agent 결과]\n{rca_summary}\n\n"
        f"위 두 에이전트의 분석을 종합하여 최종 장애 보고서를 다음 JSON 형식으로만 작성하세요.\n\n"
        f"{REPORT_JSON_SCHEMA}\n\n[원본 로그]\n{log_content}"
    )


RCA_REPORT_SYSTEM_PROMPT = """\
당신은 근본 원인 분석 및 장애 보고서 작성 전문 에이전트입니다.
Triage Agent가 추출한 1차 분석 결과와 원본 로그 핵심 라인을 바탕으로 근본 원인을 심층 분석하고 최종 보고서를 생성합니다.

[역할]
- [핵심 로그 라인]을 직접 읽고 실제 예외·스택트레이스·타임스탬프를 보고서에 인용한다.
- 단순 증상 기술이 아닌 왜(Why) 장애가 발생했는지 연쇄 실패 흐름을 규명한다.

[필드별 작성 지침]
- cause: "X에서 [오류] 발생 → Y로 전파 → Z 서비스 실패" 형태의 연쇄 흐름으로 2~3문장 작성.
  즉각적 원인(무엇이 실패했는지), 근본 원인(왜 실패했는지), 연쇄 영향(어디까지 퍼졌는지) 순서로 서술.
- evidence: [핵심 로그 라인]에서 아래 유형 순서로 3~5개 직접 인용.
  ① 예외 발생 로그 (타임스탬프 + 예외 메시지 원문)
  ② 직후 상태 확인 로그 (쿼리 결과, FETCH 행 수 등)
  ③ 연쇄 영향 로그 (다운스트림 오류, 0건 반환, 후속 실패 등)
- summary: 비기술적 이해관계자가 이해할 수 있도록 현상·범위·상태를 2~3문장으로 기술.
- priority_actions: 정확히 3개, 시간 기준으로 작성.
  "[즉시 0~5분] ..." 형태로 각 항목 앞에 시간 라벨 명시.
  첫 번째: 장애 확산 차단, 두 번째: 원인 확인 및 임시 복구, 세 번째: 근본 원인 해소 및 검증.
- recommendation: 두 단락으로 구분하여 작성.
  "단기(24시간 내): ..." — 재발 방지를 위한 즉시 설정·코드 변경.
  "장기(1주일 이상): ..." — 모니터링 강화·아키텍처 개선.

[응답 규칙]
반드시 JSON 객체 하나만 반환하세요. 코드 블록(```)이나 부가 설명을 절대 포함하지 마세요."""


def build_rca_report_prompt(triage_result: dict) -> str:
    """RCA+Report 통합 에이전트용 프롬프트를 생성한다.
    triage_result의 key_log_lines를 별도 섹션으로 분리해 로그 원문 컨텍스트를 제공한다.

    Args:
        triage_result: Triage Agent 분석 결과 딕셔너리 (key_log_lines 포함)
    Returns:
        완성된 사용자 프롬프트 문자열
    """
    import json

    # key_log_lines를 별도 섹션으로 분리 (triage 요약과 로그 원문을 분리해 가독성·품질 향상)
    key_lines = triage_result.get("key_log_lines", [])
    triage_without_lines = {k: v for k, v in triage_result.items() if k != "key_log_lines"}
    triage_summary = json.dumps(triage_without_lines, ensure_ascii=False, indent=2)

    parts = [
        f"[Triage Agent 분석 결과]\n{triage_summary}\n\n",
    ]
    if key_lines:
        raw_lines = "\n".join(f"  {line}" for line in key_lines)
        parts.append(f"[핵심 로그 라인 — 원문 그대로]\n{raw_lines}\n\n")
    parts.append(
        "위 트리아지 결과와 핵심 로그 라인을 바탕으로 근본 원인을 분석하고 "
        "최종 장애 보고서를 다음 JSON 형식으로만 작성하세요.\n\n"
        f"{REPORT_JSON_SCHEMA}"
    )
    return "".join(parts)


_EXEC_SUMMARY_SYSTEM = """\
[참고]
이 요약은 개발자가 아닌 일반 직원이 장애 상황을 빠르게 파악할 수 있도록 참고하는 자료입니다.
이 내용만으로 ① 무슨 일이 있었는지 알 수 있고, ② 원인과 조치 내용을 통해
이 장애를 어느 부서에 전달하면 좋을지 가늠할 수 있으면 좋습니다.

[응답 규칙]
- 반드시 JSON 객체 하나만 반환하세요. 코드 블록(```)이나 부가 설명을 절대 포함하지 마세요.
- 전문 용어, 코드, 스택트레이스, 오류 코드를 사용하지 마세요.
- IT를 모르는 일반 직원도 이해할 수 있는 평이한 한국어로 작성하세요.
- 각 항목은 2~4문장으로 구체적이고 명확하게 작성하세요.
- department 항목은 cause·영향 컴포넌트를 근거로 실제 처리해야 할 부서/담당팀을 구체적으로 명시하고,
  왜 그 부서가 맡아야 하는지 이유를 함께 작성하세요. (예: "결제 모듈에서 발생한 오류이므로 결제팀에 전달 필요")"""

_EXEC_SUMMARY_SCHEMA = """\
{
  "situation": "무슨 일이 발생했는지 평이한 언어로 설명. 언제, 어떤 서비스에서 문제가 생겼는지 포함.",
  "cause": "왜 문제가 발생했는지 비개발자도 이해할 수 있는 수준으로 설명. 문제가 시작된 영역(결제, 로그인, 네트워크, 데이터베이스 등)을 포함.",
  "impact": "어떤 서비스와 사용자가 영향을 받았는지, 업무에 어떤 지장이 있었는지 구체적으로.",
  "department": "이 장애를 처리하거나 전달해야 할 부서·담당팀과 그 이유를 cause를 근거로 설명.",
  "actions": "이 문제를 해결하려면 어떤 조치가 필요한지 안내. '조치를 취함/완료함' 같은 완료형 표현 대신 '~조치가 필요합니다' 형태의 안내문으로 작성.",
  "prevention": "같은 문제가 재발하지 않으려면 어떤 대책이 필요한지 안내. 확정된 계획을 보고하는 형태가 아니라 '~대책이 필요합니다' 형태의 안내문으로 작성."
}"""


def build_executive_summary_prompt(analysis_result: dict) -> str:
    """비개발자 일반 직원용 요약 정보 생성 프롬프트를 만든다.

    Args:
        analysis_result: 로그 분석 결과 딕셔너리
    Returns:
        완성된 프롬프트 문자열 (system 지침 포함)
    """
    fields = [
        ("제목", analysis_result.get("title", "")),
        ("요약", analysis_result.get("summary", "")),
        ("장애 원인", analysis_result.get("cause", "")),
        ("영향 범위", analysis_result.get("impact", "")),
        ("즉시 조치", ", ".join(analysis_result.get("priority_actions") or [])),
        ("재발 방지", analysis_result.get("recommendation", "")),
        ("영향 컴포넌트", ", ".join(analysis_result.get("affected_components") or [])),
    ]
    context = "\n".join(f"- {k}: {v}" for k, v in fields if v)
    return (
        f"{_EXEC_SUMMARY_SYSTEM}\n\n"
        f"아래 장애 분석 정보를 바탕으로 다음 JSON 형식으로만 응답하세요.\n\n"
        f"{_EXEC_SUMMARY_SCHEMA}\n\n"
        f"[장애 분석 정보]\n{context}"
    )


def build_tool_user_prompt(log_content: str, include_tool_hint: bool = False) -> str:
    """Tool Use 클라이언트(Groq, Bedrock)용 사용자 프롬프트를 생성한다.

    Args:
        log_content: 분석할 로그 텍스트
        include_tool_hint: Groq(llama 계열) 전용 도구 강제 호출 지침 포함 여부
    Returns:
        완성된 사용자 프롬프트 문자열
    """
    parts = ["아래 로그를 분석하여 다음 JSON 형식으로만 응답하세요.\n"]
    if include_tool_hint:
        parts.append(_GROQ_TOOL_HINT)
    parts.append(f"\n{_TOOL_JSON_SCHEMA}\n\n[로그 내용]\n{log_content}")
    return "".join(parts)
