from __future__ import annotations
import os

from db.base import BaseDBRepo

PROVIDERS = ["claude", "groq", "bedrock", "ollama"]
ENV_KEY_MAP = {
    "claude": "ANTHROPIC_API_KEY",
    "groq": "GROQ_API_KEY",
    # bedrock은 AWS_ACCESS_KEY_ID 설정 여부로 사용 가능 여부를 판단한다
    "bedrock": "AWS_ACCESS_KEY_ID",
    # ollama는 로컬 서버 URL을 저장한다 (빈 값이면 http://localhost:11434 기본값 사용)
    "ollama": "OLLAMA_BASE_URL",
}


class SettingsService:
    """AI API 키를 조회·저장하는 서비스"""

    def __init__(self, db: BaseDBRepo):
        """설정 서비스를 초기화한다.

        Args:
            db: DB 레포지토리 인스턴스
        """
        self.db = db

    def get_settings(self) -> dict:
        """저장된 AI API 키를 조회한다. 키값은 마스킹 처리하여 반환한다.

        Returns:
            AI 제공사별 마스킹된 API 키 딕셔너리 (미등록 시 None)
        """
        stored = self.db.get_all_api_keys()
        result = {}
        for provider in PROVIDERS:
            key = stored.get(provider) or os.getenv(ENV_KEY_MAP[provider])
            if provider == "ollama":
                # ollama는 URL이 없어도 localhost 기본값으로 동작하므로 항상 표시
                result[provider] = key if key else "(기본값: http://localhost:11434)"
            else:
                result[provider] = "••••••••" if key else None
        return result

    def save_settings(self, settings: dict) -> None:
        """AI API 키를 저장한다. 빈 값이면 해당 키를 삭제한다.

        Args:
            settings: AI 제공사별 API 키 딕셔너리 (claude/groq/bedrock)
        """
        filtered = {k: v for k, v in settings.items() if k in PROVIDERS}
        self.db.save_api_keys(filtered)

    def get_api_key(self, provider: str) -> str | None:
        """특정 AI 제공사의 API 키를 반환한다. DB 키가 없으면 .env 폴백.

        Args:
            provider: AI 제공사 식별자 (claude/groq/bedrock)
        Returns:
            API 키 문자열 또는 None
        """
        return self.db.get_api_key(provider) or os.getenv(ENV_KEY_MAP.get(provider, ""))

    def get_available_providers(self) -> list[str]:
        """API 키(또는 서버 URL)가 등록된 AI 제공사 목록을 반환한다.
        ollama는 별도 키 없이 로컬 서버에 연결하므로 항상 사용 가능으로 포함한다.

        Returns:
            사용 가능한 제공사 식별자 리스트
        """
        result = [p for p in PROVIDERS if p == "ollama" or self.get_api_key(p)]
        return result
