from __future__ import annotations

import google.generativeai as genai

from ai.base import BaseAIClient
from ai.utils import build_analyze_prompt, build_fill_report_prompt, parse_json_response

_FALLBACK = {
    "error_type": "", "severity": "", "error_location": "",
    "incident_time": "", "cause": "", "evidence": "",
    "action_items": [], "impact": "", "affected_components": [],
    "recommendation": "", "report_fields": [],
}



class GeminiClient(BaseAIClient):
    """Google Gemini API를 사용하는 AI 클라이언트"""

    def __init__(self, api_key: str):
        """Gemini 클라이언트를 초기화한다.

        Args:
            api_key: Google API 키
        """
        genai.configure(api_key=api_key)
        self.model = genai.GenerativeModel("gemini-2.0-flash")

    def analyze(self, log_content: str, report_type_requirements: list | None = None) -> dict:
        """Gemini API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
            report_type_requirements: 보고서 타입 요구항목 목록 (선택)
        Returns:
            분석 결과 딕셔너리
        """
        prompt = build_analyze_prompt(log_content, report_type_requirements)
        model = genai.GenerativeModel(
            "gemini-2.0-flash",
            generation_config={"response_mime_type": "application/json"},
        )
        response = model.generate_content(prompt)
        raw = response.text.strip()
        return parse_json_response(raw, _FALLBACK)

    def fill_report(self, template_text: str, analysis_result: dict, ai_guidance: str = "", type_id: str = "", similar_report: dict | None = None) -> str:
        """Gemini API로 보고서 양식을 채워 완성 보고서를 반환한다.

        Args:
            template_text: 보고서 양식 텍스트
            analysis_result: 로그 분석 결과 딕셔너리
        Returns:
            AI가 채운 완성 보고서 텍스트
        """
        prompt = build_fill_report_prompt(template_text, analysis_result, ai_guidance, type_id, similar_report)
        response = self.model.generate_content(prompt)
        return response.text.strip()
