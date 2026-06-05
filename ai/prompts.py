"""AI 클라이언트 공통 프롬프트 모음.

단순 클라이언트(Claude/Grok/OpenAI/Gemini)와
Tool Use 클라이언트(Groq/Bedrock)의 프롬프트를 한 곳에서 관리한다.
"""
from __future__ import annotations

# ── 단순 클라이언트 (Claude / Grok / OpenAI / Gemini) ──────────────────────

_SIMPLE_TEMPLATE = """\
당신은 IT 시스템 장애 분석 전문가입니다.
아래 로그를 분석하여 다음 항목을 JSON 형식으로만 응답하세요. 다른 텍스트는 포함하지 마세요.

심각도 기준: Critical(전체 장애·데이터 손실) / High(주요 기능 장애·다수 영향) / Medium(일부 기능 장애) / Low(경미한 오류·성능 저하)

{{"error_type": "오류 케이스 분류 (예: DB 연결 오류, 메모리 누수, 네트워크 타임아웃, NullPointerException 등)", "severity": "Critical | High | Medium | Low 중 하나만 선택", "title": "장애를 한 줄로 설명하는 제목 (60자 이내, 시스템명과 오류 내용을 포함)", "summary": "비기술 이해관계자를 위한 2~3문장 요약 (평이한 언어로 장애 개요 설명)", "error_location": "오류 발생 위치 (클래스명, 메서드명, 서버명, 포트 등 로그에서 확인된 정보)", "incident_time": "로그에서 추출한 장애 발생 추정 시각 (YYYY-MM-DD HH:MM 형식, 확인 불가 시 빈 문자열)", "cause": "장애 원인 (2~3문장으로 명확하게)", "evidence": "원인 근거 (타임스탬프, 에러코드, 스택트레이스 등을 직접 인용하며 상세하게)", "action_items": ["즉시 조치해야 할 사항 1", "즉시 조치해야 할 사항 2"], "impact": "영향 범위 (서비스, 트랜잭션, 사용자 영향)", "affected_components": ["영향받은 서비스/컴포넌트 1", "영향받은 서비스/컴포넌트 2"], "recommendation": "재발 방지 권고사항 (장기적 관점에서 단계별로)"}}

[로그 내용]
{log_content}"""


def build_simple_prompt(log_content: str) -> str:
    """Claude / Grok / OpenAI / Gemini 용 단일 프롬프트를 생성한다.
    반환 필드 중 action_items는 이슈 #34(dev-dukesjc)의 priority_actions와 동일한 역할이며 이름만 다르다.

    Args:
        log_content: 분석할 로그 텍스트
    Returns:
        완성된 프롬프트 문자열
    """
    return _SIMPLE_TEMPLATE.format(log_content=log_content)


# ── Tool Use 클라이언트 (Groq / Bedrock) ────────────────────────────────────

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
  "title": "장애를 한 줄로 설명하는 제목 (한국어, 60자 이내)",
  "summary": "비기술적 이해관계자를 위한 2~3문장 요약 (한국어)",
  "cause": "기술적 근본 원인 2~3문장. 어떤 컴포넌트에서 무슨 오류가 발생했는지, 오류의 연쇄 관계까지 포함할 것.",
  "evidence": "원인 추정 근거. 로그에서 발견한 타임스탬프·에러코드·스택트레이스·수치를 직접 인용하여 3~5개 항목으로 기술할 것.",
  "affected_components": ["영향받는 시스템 컴포넌트1", "컴포넌트2"],
  "impact": "영향 범위. 어느 서비스·도메인이 영향받았는지, 트랜잭션 유형, 예상 사용자 피해를 구체적으로 기술할 것.",
  "priority_actions": ["즉시 해야 할 조치사항1", "조치사항2", "조치사항3"],
  "recommendation": "장기 재발 방지 방안. 단기 개선(2단계)·장기 구조 개선(3단계)으로 구분하여 각 단계를 2문장 이상 기술할 것."
}"""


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
