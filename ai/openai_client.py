from openai import OpenAI

from ai.base import BaseAIClient, extract_json
from ai.prompts import build_simple_prompt


class OpenAIClient(BaseAIClient):
    """OpenAI API를 사용하는 AI 클라이언트"""

    def __init__(self, api_key: str):
        """OpenAI 클라이언트를 초기화한다.

        Args:
            api_key: OpenAI API 키
        """
        self.client = OpenAI(api_key=api_key)

    def analyze(self, log_content: str) -> dict:
        """OpenAI API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
        response = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": build_simple_prompt(log_content)}],
            response_format={"type": "json_object"},
        )
        raw = response.choices[0].message.content.strip()
        return extract_json(raw)
