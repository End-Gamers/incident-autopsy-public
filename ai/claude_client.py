import anthropic

from ai.base import BaseAIClient, extract_json
from ai.prompts import build_simple_prompt
from ai.utils import build_fill_report_prompt


class ClaudeClient(BaseAIClient):
    """Anthropic Claude API를 사용하는 AI 클라이언트"""

    def __init__(self, api_key: str):
        """Claude 클라이언트를 초기화한다.

        Args:
            api_key: Anthropic API 키
        """
        self.client = anthropic.Anthropic(api_key=api_key)

    def analyze(self, log_content: str) -> dict:
        """Claude API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
        message = self.client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=2048,
            messages=[{"role": "user", "content": build_simple_prompt(log_content)}],
        )
        raw = message.content[0].text.strip()
        return extract_json(raw)

    def fill_report(self, template_text: str, analysis_result: dict, synthesis: dict | None = None, type_id: str = "", similar_report: dict | None = None) -> str:
        """Claude API로 보고서 양식을 채워 완성 보고서를 반환한다."""
        prompt = build_fill_report_prompt(template_text, analysis_result, synthesis, type_id, similar_report)
        message = self.client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=4096,
            messages=[{"role": "user", "content": prompt}],
        )
        return message.content[0].text.strip()
