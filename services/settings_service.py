class SettingsService:
    """AI API 키를 조회·저장하는 서비스"""

    def get_settings(self) -> dict:
        """저장된 AI API 키를 조회한다. 키값은 마스킹 처리하여 반환한다.

        Returns:
            AI 제공사별 API 키 딕셔너리 (미등록 시 None)
        """
        pass

    def save_settings(self, settings: dict) -> None:
        """AI API 키를 저장한다. 빈 값이면 해당 키를 삭제한다.

        Args:
            settings: AI 제공사별 API 키 딕셔너리 (claude/grok/gemini/openai)
        """
        pass

    def get_api_key(self, provider: str) -> str | None:
        """특정 AI 제공사의 API 키를 반환한다. DB 키가 없으면 .env 폴백.

        Args:
            provider: AI 제공사 식별자 (claude/grok/gemini/openai)
        Returns:
            API 키 문자열 또는 None
        """
        pass
