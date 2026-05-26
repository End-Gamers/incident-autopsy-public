import json
import logging

from groq import Groq

from ai.base import BaseAIClient, extract_json

logger = logging.getLogger(__name__)

# ── 레퍼런스 레포지토리 싱글턴 ──────────────────────────────────────────────
# reference_mcp 패키지가 없거나 JSON 파일이 없어도 분석은 정상 동작한다.
try:
    from reference_mcp.repositories.json_repo import JsonReferenceRepo
    _repo = JsonReferenceRepo()
    logger.debug("[Groq] reference_mcp 레포지토리 초기화 완료")
except Exception as _e:
    _repo = None
    logger.warning("[Groq] reference_mcp 사용 불가 — Tool Use 비활성화 (%s)", _e)

# ── Tool 스펙 정의 (OpenAI function calling 형식) ──────────────────────────
_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_employee",
            "description": (
                "직원 ID로 직원 이름, 부서, 역할 정보를 조회합니다. "
                "로그에서 X로 시작하는 6자리 직원 ID(예: X026001)가 보이면 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "employee_id": {"type": "string", "description": "직원 ID (예: X026001)"},
                },
                "required": ["employee_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_transaction_code",
            "description": (
                "거래코드로 거래명, 시스템, 중요도를 조회합니다. "
                "TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 보이면 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "거래코드 (예: TXN_TRANSFER)"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_domain",
            "description": (
                "도메인 ID로 도메인명, 담당팀, 주요 기능을 조회합니다. "
                "lhs 숫자 형태의 도메인 ID(예: lhs1, lhs2)가 보이면 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "domain_id": {"type": "string", "description": "도메인 ID (예: lhs1)"},
                },
                "required": ["domain_id"],
            },
        },
    },
]

# ── 시스템 프롬프트 (역할 · 응답 규칙 · 심각도 기준 · Tool Use 지침) ───────────
_SYSTEM_PROMPT = """당신은 시니어 백엔드 엔지니어이자 SRE(Site Reliability Engineer)입니다.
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

# ── 사용자 프롬프트 템플릿 (분석 요청 + 상세 필드 가이드) ──────────────────────
# bedrock_client._USER_PROMPT_TEMPLATE과 동일 스키마·분량 가이드.
_USER_PROMPT_TEMPLATE = """아래 로그를 분석하여 다음 JSON 형식으로만 응답하세요.

⚠️ 분석 전 반드시 확인하세요:
- X로 시작하는 6자리 직원 ID(예: X026001)가 있으면 lookup_employee 도구를 즉시 호출하세요.
- TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 있으면 lookup_transaction_code 도구를 즉시 호출하세요.
- lhs 숫자 형태 도메인 ID(예: lhs1)가 있으면 lookup_domain 도구를 즉시 호출하세요.
도구 조회 없이 JSON을 바로 반환하지 마세요.

{{
  "severity": "CRITICAL|HIGH|MEDIUM|LOW 중 하나",
  "title": "장애를 한 줄로 설명하는 제목 (한국어, 60자 이내)",
  "summary": "비기술적 이해관계자를 위한 2~3문장 요약 (한국어)",
  "cause": "기술적 근본 원인 2~3문장. 어떤 컴포넌트에서 무슨 오류가 발생했는지, 오류의 연쇄 관계까지 포함할 것.",
  "evidence": "원인 추정 근거. 로그에서 발견한 타임스탬프·에러코드·스택트레이스·수치를 직접 인용하여 3~5개 항목으로 기술할 것.",
  "affected_components": ["영향받는 시스템 컴포넌트1", "컴포넌트2"],
  "impact": "영향 범위. 어느 서비스·도메인이 영향받았는지, 트랜잭션 유형, 예상 사용자 피해를 구체적으로 기술할 것.",
  "priority_actions": ["즉시 해야 할 조치사항1", "조치사항2", "조치사항3"],
  "recommendation": "장기 재발 방지 방안. 단기 개선(2단계)·장기 구조 개선(3단계)으로 구분하여 각 단계를 2문장 이상 기술할 것."
}}

[로그 내용]
{log_content}"""

_MODEL = "llama-3.3-70b-versatile"


def _execute_tool(tool_name: str, tool_input: dict) -> dict:
    """Groq가 요청한 Tool을 실행하고 결과를 반환한다.

    Args:
        tool_name: 호출할 Tool 이름 (lookup_employee / lookup_transaction_code / lookup_domain)
        tool_input: Tool 입력 파라미터 딕셔너리
    Returns:
        조회 결과 딕셔너리 또는 오류 메시지 딕셔너리
    """
    if _repo is None:
        return {"error": "레퍼런스 데이터를 사용할 수 없습니다."}

    if tool_name == "lookup_employee":
        result = _repo.find_employee(tool_input.get("employee_id", ""))
    elif tool_name == "lookup_transaction_code":
        result = _repo.find_transaction_code(tool_input.get("code", ""))
    elif tool_name == "lookup_domain":
        result = _repo.find_domain(tool_input.get("domain_id", ""))
    else:
        return {"error": f"알 수 없는 Tool: {tool_name}"}

    if result is None:
        key_value = next(iter(tool_input.values()), "")
        return {"error": f"'{key_value}'에 해당하는 정보를 찾을 수 없습니다."}
    return result


class GroqClient(BaseAIClient):
    """Groq API를 사용하는 AI 클라이언트 (LPU 기반 고속 추론).
    레퍼런스 레포지토리가 초기화된 경우 OpenAI 호환 Function Calling으로
    직원 ID / 거래코드 / 도메인 ID 정보를 AI 분석에 자동 반영한다.
    """

    def __init__(self, api_key: str):
        """Groq 클라이언트를 초기화한다.

        Args:
            api_key: Groq API 키
        """
        self.client = Groq(api_key=api_key)

    def analyze(self, log_content: str) -> dict:
        """Groq API로 로그를 분석하고 결과를 반환한다.
        레퍼런스 레포지토리가 초기화된 경우 Tool Use 루프를 통해
        직원 ID / 거래코드 / 도메인 ID 정보를 AI 분석에 자동 반영한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (severity, title, summary, cause, evidence,
                              affected_components, impact, priority_actions, recommendation)
        """
        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",   "content": _USER_PROMPT_TEMPLATE.format(log_content=log_content)},
        ]

        # _repo가 없으면 tools 없이 기본 방식으로 동작
        call_kwargs: dict = {"model": _MODEL, "messages": messages}
        if _repo is not None:
            call_kwargs["tools"] = _TOOLS

        raw = ""

        for turn in range(10):  # 최대 10회 루프 (무한루프 방지)
            response = self.client.chat.completions.create(**call_kwargs)
            choice = response.choices[0]

            logger.debug("[Groq] turn=%d finish_reason=%s", turn, choice.finish_reason)

            if choice.finish_reason == "stop":
                # AI가 최종 답변 반환
                raw = (choice.message.content or "").strip()
                break

            if choice.finish_reason == "tool_calls":
                # AI가 Tool 호출 요청 → 실행 후 결과 반환
                messages.append(choice.message)  # assistant 메시지 추가

                for tc in choice.message.tool_calls:
                    tool_input = json.loads(tc.function.arguments)
                    result = _execute_tool(tc.function.name, tool_input)
                    logger.debug(
                        "[Groq Tool] %s(%s) → %s",
                        tc.function.name, tool_input, result,
                    )
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    })

        return extract_json(raw)
