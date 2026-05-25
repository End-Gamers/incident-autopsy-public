import json

import google.generativeai as genai

from ai.base import BaseAIClient

PROMPT_TEMPLATE = """당신은 시니어 백엔드 엔지니어이자 SRE(Site Reliability Engineer)입니다.
아래 로그를 분석하여 다음 JSON 형식으로만 응답하세요. JSON 이외의 텍스트는 포함하지 마세요.

심각도 기준: CRITICAL(전체 장애·데이터 손실) / HIGH(주요 기능 장애·다수 영향) / MEDIUM(일부 기능 장애) / LOW(경미한 오류·성능 저하)

{{"severity": "CRITICAL|HIGH|MEDIUM|LOW 중 하나", "title": "장애를 한 줄로 설명하는 제목 (60자 이내)", "summary": "비기술 이해관계자를 위한 2~3문장 요약", "cause": "기술적 근본 원인 2~3문장. 컴포넌트·오류·연쇄 관계 포함", "evidence": "원인 추정 근거. 타임스탬프·에러코드·스택트레이스를 직접 인용하여 3~5개 항목으로", "affected_components": ["영향받는 컴포넌트1", "컴포넌트2"], "impact": "영향 범위. 서비스·도메인·트랜잭션·사용자 피해를 구체적으로", "priority_actions": ["즉시 조치사항1", "조치사항2", "조치사항3"], "recommendation": "장기 재발 방지. 단기 개선(2단계)·장기 구조 개선(3단계)으로 구분, 각 단계 2문장 이상"}}

[로그 내용]
{log_content}"""


class GeminiClient(BaseAIClient):
    """Google Gemini API를 사용하는 AI 클라이언트"""

    def __init__(self, api_key: str):
        """Gemini 클라이언트를 초기화한다.

        Args:
            api_key: Google API 키
        """
        genai.configure(api_key=api_key)
        self.model = genai.GenerativeModel("gemini-2.0-flash")

    def analyze(self, log_content: str) -> dict:
        """Gemini API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
        response = self.model.generate_content(PROMPT_TEMPLATE.format(log_content=log_content))
        raw = response.text.strip()
        # 코드 블록 제거
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"cause": raw, "evidence": "", "impact": "", "recommendation": ""}
