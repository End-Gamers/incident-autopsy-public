from __future__ import annotations
from datetime import datetime

PROVIDER_DISPLAY = {
    "claude": "Claude",
    "grok": "Grok",
    "gemini": "Gemini",
    "openai": "ChatGPT",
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
[제목]
{title}

[요약]
{summary}

[장애 원인]
{cause}

[원인 추정 근거]
{evidence}

[영향 컴포넌트]
{affected_components}

[영향 범위]
{impact}

[즉시 조치사항]
{priority_actions}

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
            analysis_result: AI 분석 결과 딕셔너리 (cause, impact, recommendation)
            log_filename: 분석에 사용된 로그 파일명
            ai_provider: 분석에 사용된 AI 제공사 식별자
            template: 보고서 양식 텍스트 (None이면 기본 포맷 사용)
        Returns:
            포맷이 적용된 보고서 텍스트
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        provider_name = PROVIDER_DISPLAY.get(ai_provider, ai_provider)

        # 기존 필드
        cause          = analysis_result.get("cause", "")
        evidence       = analysis_result.get("evidence", "")
        impact         = analysis_result.get("impact", "")
        recommendation = analysis_result.get("recommendation", "")

        # 신규 필드 (없을 경우 기본값 처리)
        severity   = analysis_result.get("severity", "")
        title      = analysis_result.get("title", "")
        summary    = analysis_result.get("summary", "")
        comps      = analysis_result.get("affected_components", [])
        actions    = analysis_result.get("priority_actions", [])

        # 배열 → 보고서용 텍스트 변환
        affected_components = "\n".join(f"  - {c}" for c in comps)  if comps    else ""
        priority_actions    = "\n".join(f"  {i+1}. {a}" for i, a in enumerate(actions)) if actions else ""

        base = template if template else DEFAULT_TEMPLATE
        return base.format(
            datetime=now,
            filename=log_filename,
            ai_provider=provider_name,
            severity=severity,
            title=title,
            summary=summary,
            cause=cause,
            evidence=evidence,
            affected_components=affected_components,
            impact=impact,
            priority_actions=priority_actions,
            recommendation=recommendation,
        )
