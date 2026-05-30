import anthropic

from ai.base import BaseAIClient, extract_json
from ai.prompts import build_simple_prompt


class ClaudeClient(BaseAIClient):
    """Anthropic Claude API를 사용하는 AI 클라이언트"""

    def __init__(self, api_key: str):
        """Claude 클라이언트를 초기화한다.

        Args:
            api_key: Anthropic API 키
        """
        self.client = anthropic.Anthropic(api_key=api_key)

    def analyze(self, log_content: str, rag_context: str | None = None) -> dict:
        """Claude API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
            rag_context: 유사 과거 사례 컨텍스트 (없으면 None)
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
        message = self.client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=2048,
            messages=[{"role": "user", "content": build_simple_prompt(log_content, rag_context)}],
        )
        raw = message.content[0].text.strip()
        return extract_json(raw)
