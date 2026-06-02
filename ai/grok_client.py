from __future__ import annotations

from openai import OpenAI

from ai.base import BaseAIClient
from ai.utils import build_analyze_prompt, build_fill_report_prompt, parse_json_response

_FALLBACK = {
    "error_type": "", "severity": "", "error_location": "",
    "incident_time": "", "cause": "", "evidence": "",
    "action_items": [], "impact": "", "affected_components": [],
    "recommendation": "", "report_fields": [],
}



class GrokClient(BaseAIClient):
    """xAI Grok API를 사용하는 AI 클라이언트 (OpenAI 호환)"""

    def __init__(self, api_key: str):
        """Grok 클라이언트를 초기화한다.

        Args:
            api_key: xAI API 키
        """
        self.client = OpenAI(api_key=api_key, base_url="https://api.x.ai/v1")

    def analyze(self, log_content: str, report_type_requirements: list | None = None) -> dict:
        """Grok API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
            report_type_requirements: 보고서 타입 요구항목 목록 (선택)
        Returns:
            분석 결과 딕셔너리
        """
        prompt = build_analyze_prompt(log_content, report_type_requirements)
        response = self.client.chat.completions.create(
            model="grok-3-mini",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        raw = response.choices[0].message.content.strip()
        return parse_json_response(raw, _FALLBACK)

    def fill_report(self, template_text: str, analysis_result: dict, ai_guidance: str = "", type_id: str = "", similar_report: dict | None = None) -> str:
        """Grok API로 보고서 양식을 채워 완성 보고서를 반환한다.

        Args:
            template_text: 보고서 양식 텍스트
            analysis_result: 로그 분석 결과 딕셔너리
        Returns:
            AI가 채운 완성 보고서 텍스트
        """
        prompt = build_fill_report_prompt(template_text, analysis_result, ai_guidance, type_id, similar_report)
        response = self.client.chat.completions.create(
            model="grok-3-mini",
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content.strip()
