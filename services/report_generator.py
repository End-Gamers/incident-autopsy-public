from __future__ import annotations
from datetime import datetime

PROVIDER_DISPLAY = {
    "claude": "Claude",
    "grok": "Grok",
    "groq": "Groq",
    "gemini": "Gemini",
    "openai": "ChatGPT",
    "bedrock": "AWS Bedrock",
}

DEFAULT_TEMPLATE = """\
═══════════════════════════════
        장애 분석 보고서
═══════════════════════════════
분석 일시 : {datetime}
로그 파일 : {filename}
분석 AI   : {ai_provider}
심각도    : {severity}
───────────────────────────────
[오류 케이스]
{error_type}  [심각도: {severity}]

[오류 발생 위치]
{error_location}

[장애 발생 추정 시각]
{incident_time}

[장애 원인]
{cause}

[원인 추정 근거]
{evidence}

[즉시 조치 사항]
{action_items}

[영향 범위]
{impact}

[영향 컴포넌트]
{affected_components}

[재발 방지 권고사항]
{recommendation}
═══════════════════════════════"""


class ReportGenerator:
    """AI 분석 결과를 보고서 형식으로 변환하는 서비스"""

    def generate(
        self,
        analysis_result: dict,
        log_filename: str,
        ai_provider: str,
        template: str | None = None,
    ) -> str:
        """AI 분석 결과를 받아 보고서 텍스트를 생성한다.

        Args:
            analysis_result: AI 분석 결과 딕셔너리
            log_filename: 분석에 사용된 로그 파일명
            ai_provider: 분석에 사용된 AI 제공사 식별자
            template: 보고서 양식 텍스트 (None이면 기본 포맷 사용)
        Returns:
            포맷이 적용된 보고서 텍스트
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        provider_name = PROVIDER_DISPLAY.get(ai_provider, ai_provider)

        action_items = analysis_result.get("action_items") or []
        if isinstance(action_items, list):
            action_items_str = "\n".join(
                f"{i+1}. {item}" for i, item in enumerate(action_items)
            ) if action_items else "-"
        else:
            action_items_str = str(action_items)

        affected_components = analysis_result.get("affected_components") or []
        if isinstance(affected_components, list):
            affected_components_str = ", ".join(affected_components) if affected_components else "-"
        else:
            affected_components_str = str(affected_components)

        base = template if template else DEFAULT_TEMPLATE
        try:
            return base.format(
                datetime=now,
                filename=log_filename,
                ai_provider=provider_name,
                error_type=analysis_result.get("error_type") or "-",
                severity=analysis_result.get("severity") or "-",
                error_location=analysis_result.get("error_location") or "-",
                incident_time=analysis_result.get("incident_time") or "-",
                cause=analysis_result.get("cause") or "",
                evidence=analysis_result.get("evidence") or "",
                action_items=action_items_str,
                impact=analysis_result.get("impact") or "",
                affected_components=affected_components_str,
                recommendation=analysis_result.get("recommendation") or "",
            )
        except KeyError:
            # 사용자 정의 템플릿에 없는 키가 있을 경우 기본 템플릿으로 폴백
            return DEFAULT_TEMPLATE.format(
                datetime=now,
                filename=log_filename,
                ai_provider=provider_name,
                error_type=analysis_result.get("error_type") or "-",
                severity=analysis_result.get("severity") or "-",
                error_location=analysis_result.get("error_location") or "-",
                incident_time=analysis_result.get("incident_time") or "-",
                cause=analysis_result.get("cause") or "",
                evidence=analysis_result.get("evidence") or "",
                action_items=action_items_str,
                impact=analysis_result.get("impact") or "",
                affected_components=affected_components_str,
                recommendation=analysis_result.get("recommendation") or "",
            )
