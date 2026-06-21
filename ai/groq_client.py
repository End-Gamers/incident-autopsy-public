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

    def summarize(self, prompt: str) -> str:
        """단일 프롬프트를 받아 Groq API 응답 텍스트를 반환한다.

        Args:
            prompt: 전달할 프롬프트 텍스트
        Returns:
            AI 응답 텍스트
        """
        response = self.client.chat.completions.create(
            model=_MODEL,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content.strip()

    def fill_report(self, template_text: str, analysis_result: dict, synthesis: dict | None = None, type_id: str = "", similar_report: dict | None = None) -> str:
        """Groq API로 보고서 양식을 채워 완성 보고서를 반환한다."""
        prompt = build_fill_report_prompt(template_text, analysis_result, synthesis, type_id, similar_report)
        response = self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content.strip()
