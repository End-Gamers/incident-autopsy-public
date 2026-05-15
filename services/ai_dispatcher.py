class AIDispatcher:
    """선택된 AI 제공사에 맞는 클라이언트를 호출하는 디스패처"""

    def dispatch(self, provider: str, log_content: str) -> dict:
        """AI 제공사에 로그 분석 요청을 전달하고 결과를 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/grok/gemini/openai)
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
        pass
