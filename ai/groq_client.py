from ai.utils import build_fill_report_prompt
import json
import logging

from groq import Groq

from ai.base import BaseAIClient, extract_json
from ai.prompts import TOOL_SYSTEM_PROMPT, build_tool_user_prompt
from ai.tool_executor import execute_tool, repo

logger = logging.getLogger(__name__)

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

_MODEL = "llama-3.3-70b-versatile"

# Groq llama-3.3-70b-versatile TPM 한도 12,000.
# 시스템 프롬프트·JSON 스키마·도구 힌트 오버헤드 약 2,000토큰을 제외한 로그 최대 토큰.
# 한글 로그 실효 비율 약 2 char/token 기준: 18,000자 → 9,000토큰 + 오버헤드 2,000 = 11,000 < 12,000
_MAX_LOG_CHARS = 18_000


def _truncate_log(log_content: str) -> str:
    """Groq TPM 한도 초과 방지를 위해 로그 텍스트를 앞부분(최대 27,000자)으로 자른다.

    Loki 역순(backward) 조회 결과는 최신 로그가 앞에 오므로 앞부분을 보존한다.
    잘린 경우 마지막 줄이 불완전하지 않도록 마지막 개행 위치에서 정리한다.

    Args:
        log_content: 원본 로그 텍스트
    Returns:
        최대 _MAX_LOG_CHARS 이하로 잘린 로그 텍스트 (잘린 경우 안내 문구 포함)
    """
    if len(log_content) <= _MAX_LOG_CHARS:
        return log_content
    truncated = log_content[:_MAX_LOG_CHARS]
    # 마지막 줄이 중간에 잘리지 않도록 마지막 개행 위치까지만 사용
    last_nl = truncated.rfind('\n')
    if last_nl != -1:
        truncated = truncated[:last_nl]
    return truncated + f"\n[로그 뒷부분 생략 - 전체 {len(log_content):,}자 중 앞 {len(truncated):,}자만 분석]"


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
        log_content = _truncate_log(log_content)
        messages = [
            {"role": "system", "content": TOOL_SYSTEM_PROMPT},
            {"role": "user", "content": build_tool_user_prompt(log_content, include_tool_hint=True)},
        ]

        # _repo가 없으면 tools 없이 기본 방식으로 동작
        call_kwargs: dict = {"model": _MODEL, "messages": messages}
        if repo is not None:
            call_kwargs["tools"] = _TOOLS

        raw = ""

        for turn in range(10):  # 최대 10회 루프 (무한루프 방지)
            response = self.client.chat.completions.create(**call_kwargs)
            choice = response.choices[0]

            logger.debug("[Groq] turn=%d finish_reason=%s", turn, choice.finish_reason)

            if choice.finish_reason == "stop":
                raw = (choice.message.content or "").strip()
                break

            if choice.finish_reason == "tool_calls":
                messages.append(choice.message)

                for tc in choice.message.tool_calls:
                    tool_input = json.loads(tc.function.arguments)
                    result = execute_tool(tc.function.name, tool_input)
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

    def fill_report(self, template_text: str, analysis_result: dict, synthesis: dict | None = None, type_id: str = "", similar_report: dict | None = None) -> str:
        """Groq API로 보고서 양식을 채워 완성 보고서를 반환한다."""
        prompt = build_fill_report_prompt(template_text, analysis_result, synthesis, type_id, similar_report)
        response = self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content.strip()
