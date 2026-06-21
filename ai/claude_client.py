import logging

import anthropic

from ai.base import BaseAIClient, extract_json
from ai.prompts import TOOL_SYSTEM_PROMPT, build_tool_user_prompt
from ai.tool_executor import execute_tool, repo
from ai.utils import build_fill_report_prompt

logger = logging.getLogger(__name__)

# ── Claude Tool 스펙 정의 (Anthropic 형식) ───────────────────────────────────
_TOOLS = [
    {
        "name": "lookup_employee",
        "description": (
            "직원 ID로 직원 이름, 부서, 역할 정보를 조회합니다. "
            "로그에서 X로 시작하는 6자리 직원 ID(예: X026001)가 보이면 호출하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "employee_id": {"type": "string", "description": "직원 ID (예: X026001)"}
            },
            "required": ["employee_id"],
        },
    },
    {
        "name": "lookup_transaction_code",
        "description": (
            "거래코드로 거래명, 시스템, 중요도를 조회합니다. "
            "TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 보이면 호출하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "거래코드 (예: TXN_TRANSFER)"}
            },
            "required": ["code"],
        },
    },
    {
        "name": "lookup_domain",
        "description": (
            "도메인 ID로 도메인명, 담당팀, 주요 기능을 조회합니다. "
            "lhs 숫자 형태의 도메인 ID(예: lhs1, lhs2)가 보이면 호출하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "domain_id": {"type": "string", "description": "도메인 ID (예: lhs1)"}
            },
            "required": ["domain_id"],
        },
    },
]


class ClaudeClient(BaseAIClient):
    """Anthropic Claude API를 사용하는 AI 클라이언트.
    레퍼런스 레포지토리가 초기화된 경우 Tool Use 루프를 통해
    직원 ID / 거래코드 / 도메인 ID 정보를 AI 분석에 자동 반영한다.
    """

    def __init__(self, api_key: str):
        """Claude 클라이언트를 초기화한다.

        Args:
            api_key: Anthropic API 키
        """
        self.client = anthropic.Anthropic(api_key=api_key)

    def analyze(self, log_content: str) -> dict:
        """Claude API로 로그를 분석하고 결과를 반환한다.
        Bedrock과 동일하게 System Prompt + User Prompt 구조와 Tool Use 루프를 사용한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (severity, error_type, title, incident_time, error_location,
                              summary, cause, evidence, affected_components, impact,
                              priority_actions, recommendation)
        """
        messages = [{"role": "user", "content": build_tool_user_prompt(log_content)}]

        create_kwargs: dict = {
            "model": "claude-sonnet-4-6",
            "max_tokens": 8192,
            "system": TOOL_SYSTEM_PROMPT,
        }
        if repo is not None:
            create_kwargs["tools"] = _TOOLS

        raw = ""

        for turn in range(4):  # 최대 4회 루프 (무한루프 방지)
            response = self.client.messages.create(**create_kwargs, messages=messages)
            stop_reason = response.stop_reason

            logger.debug("[Claude] turn=%d stop_reason=%s", turn, stop_reason)

            if stop_reason == "end_turn":
                raw = response.content[0].text.strip()
                break

            if stop_reason == "tool_use":
                # AI 응답 메시지를 대화에 추가
                messages.append({"role": "assistant", "content": response.content})

                # 각 tool_use 블록 실행 후 결과를 user 메시지로 추가
                tool_results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue
                    result = execute_tool(block.name, block.input)
                    logger.debug("[Claude Tool] %s(%s) → %s", block.name, block.input, result)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": str(result),
                    })
                messages.append({"role": "user", "content": tool_results})

        return extract_json(raw)

    def summarize(self, prompt: str) -> str:
        """단일 프롬프트를 받아 Claude API 응답 텍스트를 반환한다.

        Args:
            prompt: 전달할 프롬프트 텍스트
        Returns:
            AI 응답 텍스트
        """
        message = self.client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=2048,
            messages=[{"role": "user", "content": prompt}],
        )
        return message.content[0].text.strip()

    def fill_report(self, template_text: str, analysis_result: dict, synthesis: dict | None = None, type_id: str = "", similar_report: dict | None = None) -> str:
        """Claude API로 보고서 양식을 채워 완성 보고서를 반환한다."""
        prompt = build_fill_report_prompt(template_text, analysis_result, synthesis, type_id, similar_report)
        message = self.client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=4096,
            messages=[{"role": "user", "content": prompt}],
        )
        return message.content[0].text.strip()
