from __future__ import annotations

from groq import Groq

from ai.base import BaseAIClient
from ai.utils import build_analyze_prompt, build_fill_report_prompt, parse_json_response

_FALLBACK = {
    "error_type": "", "severity": "", "error_location": "",
    "incident_time": "", "cause": "", "evidence": "",
    "action_items": [], "impact": "", "affected_components": [],
    "recommendation": "", "report_fields": [],
}



class GroqClient(BaseAIClient):
    """Groq API를 사용하는 AI 클라이언트 (LPU 기반 고속 추론).
    레퍼런스 레포지토리가 초기화된 경우 OpenAI 호환 Function Calling으로
    직원 ID / 거래코드 / 도메인 ID 정보를 AI 분석에 자동 반영한다.
    """

    def __init__(self, api_key: str):
        """Groq 클라이언트를 초기화한다.

        Args:
            api_key: Groq API 키
        """
        self.client = Groq(api_key=api_key)

    def analyze(self, log_content: str, report_type_requirements: list | None = None) -> dict:
        """Groq API로 로그를 분석하고 결과를 반환한다.
        레퍼런스 레포지토리가 초기화된 경우 Tool Use 루프를 통해
        직원 ID / 거래코드 / 도메인 ID 정보를 AI 분석에 자동 반영한다.

        Args:
            log_content: 분석할 로그 텍스트
            report_type_requirements: 보고서 타입 요구항목 목록 (선택)
        Returns:
            분석 결과 딕셔너리
        """
        prompt = build_analyze_prompt(log_content, report_type_requirements)
        response = self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        raw = response.choices[0].message.content.strip()
        return parse_json_response(raw, _FALLBACK)

    def fill_report(self, template_text: str, analysis_result: dict, ai_guidance: str = "", type_id: str = "", similar_report: dict | None = None) -> str:
        """Groq API로 보고서 양식을 채워 완성 보고서를 반환한다.

        Args:
            template_text: 보고서 양식 텍스트
            analysis_result: 로그 분석 결과 딕셔너리
        Returns:
            AI가 채운 완성 보고서 텍스트
        """
        prompt = build_fill_report_prompt(template_text, analysis_result, ai_guidance, type_id, similar_report)
        response = self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content.strip()
