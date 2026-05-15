from abc import ABC, abstractmethod


class BaseAIClient(ABC):
    """AI 클라이언트 공통 인터페이스"""

    @abstractmethod
    def analyze(self, log_content: str) -> dict:
        """로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
