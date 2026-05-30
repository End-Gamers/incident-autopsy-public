from openai import OpenAI

from ai.base import BaseAIClient, extract_json
from ai.prompts import build_simple_prompt


class GrokClient(BaseAIClient):
    """xAI Grok API를 사용하는 AI 클라이언트 (OpenAI 호환)"""

    def __init__(self, api_key: str):
        """Grok 클라이언트를 초기화한다.

        Args:
            api_key: xAI API 키
        """
        self.client = OpenAI(api_key=api_key, base_url="https://api.x.ai/v1")

    def analyze(self, log_content: str, rag_context: str | None = None) -> dict:
        """Grok API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
            rag_context: 유사 과거 사례 컨텍스트 (없으면 None)
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
        response = self.client.chat.completions.create(
            model="grok-3-mini",
            messages=[{"role": "user", "content": build_simple_prompt(log_content, rag_context)}],
        )
        raw = response.choices[0].message.content.strip()
        return extract_json(raw)
