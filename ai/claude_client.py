from ai.base import BaseAIClient


class ClaudeClient(BaseAIClient):
    """Anthropic Claude API를 사용하는 AI 클라이언트"""

    def __init__(self, api_key: str):
        """Claude 클라이언트를 초기화한다.

        Args:
            api_key: Anthropic API 키
        """
        self.api_key = api_key

    def analyze(self, log_content: str) -> dict:
        """Claude API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
        pass
