from groq import Groq

from ai.base import BaseAIClient, extract_json

# ── 시스템 프롬프트 (역할 · 응답 규칙 · 심각도 기준) ──────────────────────────
# bedrock_client._SYSTEM_PROMPT와 동일 구조. Tool Use 섹션은 Groq 미지원으로 제외.
_SYSTEM_PROMPT = """당신은 시니어 백엔드 엔지니어이자 SRE(Site Reliability Engineer)입니다.
운영 시스템에서 수집된 에러 로그를 분석하여 구조화된 장애 분석 리포트를 생성합니다.

[응답 규칙]
- 반드시 JSON 객체 하나만 반환하세요. 코드 블록(```)이나 부가 설명을 절대 포함하지 마세요.
- 각 필드는 풍부하고 구체적으로 작성하세요. 단순 한 줄 요약은 허용되지 않습니다.
- 타임스탬프, 에러코드, 스택트레이스 등 로그의 구체적 단서를 반드시 인용하세요.

[심각도 기준]
- CRITICAL: 서비스 전체 장애 또는 데이터 손실 위험
- HIGH: 주요 기능 장애, 다수 사용자 영향
- MEDIUM: 일부 기능 장애, 제한적 영향
- LOW: 경미한 오류, 성능 저하"""

# ── 사용자 프롬프트 템플릿 (분석 요청 + 상세 필드 가이드) ──────────────────────
# bedrock_client._USER_PROMPT_TEMPLATE과 동일 스키마·분량 가이드.
_USER_PROMPT_TEMPLATE = """아래 로그를 분석하여 다음 JSON 형식으로만 응답하세요.

{{
  "severity": "CRITICAL|HIGH|MEDIUM|LOW 중 하나",
  "title": "장애를 한 줄로 설명하는 제목 (한국어, 60자 이내)",
  "summary": "비기술적 이해관계자를 위한 2~3문장 요약 (한국어)",
  "cause": "기술적 근본 원인 2~3문장. 어떤 컴포넌트에서 무슨 오류가 발생했는지, 오류의 연쇄 관계까지 포함할 것.",
  "evidence": "원인 추정 근거. 로그에서 발견한 타임스탬프·에러코드·스택트레이스·수치를 직접 인용하여 3~5개 항목으로 기술할 것.",
  "affected_components": ["영향받는 시스템 컴포넌트1", "컴포넌트2"],
  "impact": "영향 범위. 어느 서비스·도메인이 영향받았는지, 트랜잭션 유형, 예상 사용자 피해를 구체적으로 기술할 것.",
  "priority_actions": ["즉시 해야 할 조치사항1", "조치사항2", "조치사항3"],
  "recommendation": "장기 재발 방지 방안. 단기 개선(2단계)·장기 구조 개선(3단계)으로 구분하여 각 단계를 2문장 이상 기술할 것."
}}

[로그 내용]
{log_content}"""


class GroqClient(BaseAIClient):
    """Groq API를 사용하는 AI 클라이언트 (LPU 기반 고속 추론)"""

    def __init__(self, api_key: str):
        """Groq 클라이언트를 초기화한다.

        Args:
            api_key: Groq API 키
        """
        self.client = Groq(api_key=api_key)

    def analyze(self, log_content: str) -> dict:
        """Groq API로 로그를 분석하고 결과를 반환한다.
        시스템 프롬프트(역할·규칙)와 사용자 프롬프트(분석 요청)를 분리하여 전달한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (severity, title, summary, cause, evidence,
                              affected_components, impact, priority_actions, recommendation)
        """
        response = self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user",   "content": _USER_PROMPT_TEMPLATE.format(log_content=log_content)},
            ],
        )
        raw = response.choices[0].message.content.strip()
        return extract_json(raw)
