from __future__ import annotations

from abc import ABC, abstractmethod


class BaseAIClient(ABC):
    """AI 클라이언트 공통 인터페이스"""

    @abstractmethod
    def analyze(self, log_content: str, report_type_requirements: list | None = None) -> dict:
        """로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
            report_type_requirements: 보고서 타입 요구항목 목록 [{field, description}] (선택)
        Returns:
            분석 결과 딕셔너리 (error_type, severity, error_location, incident_time,
                               cause, evidence, action_items, impact, affected_components,
                               recommendation, report_fields?)
        """

    @abstractmethod
    def fill_report(self, template_text: str, analysis_result: dict, ai_guidance: str = "", type_id: str = "", similar_report: dict | None = None) -> str:
        """보고서 양식과 분석 결과를 받아 AI가 채운 완성 보고서 텍스트를 반환한다.

        Args:
            template_text: 보고서 양식 텍스트 (원본 파일에서 추출)
            analysis_result: 로그 분석 결과 딕셔너리
        Returns:
            AI가 항목을 채운 완성 보고서 텍스트
        """
