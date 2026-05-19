import json

from openai import OpenAI

from ai.base import BaseAIClient

PROMPT_TEMPLATE = """당신은 IT 시스템 장애 분석 전문가입니다.
아래 제니퍼 AMP 로그를 분석하여 다음 항목을 JSON 형식으로만 응답해주세요. 다른 텍스트는 포함하지 마세요.

{{"cause": "장애 원인 (간결하게 2~3문장)", "evidence": "원인 추정 근거 (로그에서 발견한 구체적 단서 - 타임스탬프, 에러코드, 스택트레이스 등)", "impact": "영향 범위 (서비스, 트랜잭션, 사용자 영향)", "recommendation": "재발 방지 권고사항 (단계별로)"}}

[로그 내용]
{log_content}"""


class GrokClient(BaseAIClient):
    """xAI Grok API를 사용하는 AI 클라이언트 (OpenAI 호환)"""

    def __init__(self, api_key: str):
        """Grok 클라이언트를 초기화한다.

        Args:
            api_key: xAI API 키
        """
        self.client = OpenAI(api_key=api_key, base_url="https://api.x.ai/v1")

    def analyze(self, log_content: str) -> dict:
        """Grok API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
        response = self.client.chat.completions.create(
            model="grok-3-mini",
            messages=[{"role": "user", "content": PROMPT_TEMPLATE.format(log_content=log_content)}],
        )
        raw = response.choices[0].message.content.strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"cause": raw, "evidence": "", "impact": "", "recommendation": ""}
