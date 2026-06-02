from __future__ import annotations
import json


TEMPLATE_ANALYSIS_PROMPT = """당신은 보고서 양식 분석 전문가입니다.
아래 문서를 분석하세요.

먼저 이 문서가 빈 양식(작성되지 않은 템플릿)인지, 이미 내용이 작성된 완료 보고서인지 판단해주세요.
JSON 형식으로만 응답하세요. 다른 텍스트는 포함하지 마세요.

{{
  "is_blank_form": true,
  "purpose": "이 보고서의 목적과 용도 (1~2문장)",
  "requirements": [
    {{
      "field": "항목명",
      "description": "이 항목을 채우기 위해 필요한 정보"
    }}
  ],
  "notes": "추가 분석 내용 (없으면 빈 문자열)"
}}

판단 기준:
- 항목값이 대부분 비어있거나 예시/안내 문구만 있으면 is_blank_form: true
- 실제 사건·날짜·이름 등 구체적인 내용이 작성되어 있으면 is_blank_form: false

[문서 내용]
{content}"""


COMPLETED_REPORT_PROMPT = """당신은 IT 장애 보고서 분석 전문가입니다.
다음은 "{type_name}" 보고서 타입의 완료 보고서입니다.

보고서 타입의 요구사항:
{requirements}

완료 보고서 내용:
{content}

아래 JSON 형식으로만 분석 결과를 응답해주세요. 다른 텍스트는 포함하지 마세요.

{{
  "is_mismatched": false,
  "mismatch_reason": "",
  "requirements_filled": [
    {{"field": "항목명", "value": "입력된 내용"}}
  ],
  "error_type": "오류 유형 분류 (예: DB 연결 오류, 메모리 부족, 네트워크 오류 등)",
  "solution": "해결 방안 요약",
  "ai_reference": "AI가 로그 분석 및 보고서 자동 생성 시 참고해야 할 핵심 내용"
}}

판단 기준:
- 이 문서가 위 보고서 타입의 양식에 해당하지 않는다고 판단되면 is_mismatched: true로 설정"""


SYNTHESIS_PROMPT = """당신은 IT 장애 분석 전문가입니다.
다음은 "{type_name}" 보고서 타입의 분석 정보입니다.

[보고서 형식 분석]
목적: {purpose}
요구사항: {requirements}
추가 분석: {notes}

[완료 보고서 분석 목록 ({count}건)]
{completed_analyses}

위 내용을 종합하여 향후 AI가 로그를 분석하고 보고서를 자동 생성할 때 참고할 내용을 정리해주세요.
JSON 형식으로만 응답하세요. 다른 텍스트는 포함하지 마세요.

{{
  "summary": "종합 분석 요약 (2~3문장)",
  "common_patterns": "완료 보고서들에서 발견된 공통 장애 패턴",
  "key_requirements": ["AI 보고서 생성 시 반드시 포함해야 할 핵심 항목 1", "항목 2"],
  "ai_guidance": "AI가 로그를 분석하고 이 양식에 맞는 보고서를 생성할 때 따라야 할 지침"
}}"""


class ReportTypeAnalyzer:
    """보고서 형식 파일·완료 보고서·종합 분석을 AI로 수행하는 서비스"""

    def analyze_template(self, content: str, provider: str, api_key: str) -> dict:
        """빈 양식 파일을 분석해 목적·요구사항·추론 내용을 반환한다.

        Args:
            content: 파싱된 보고서 텍스트
            provider: AI 제공사 식별자
            api_key: API 키
        Returns:
            {"is_blank_form": bool, "purpose": str, "requirements": [...], "notes": str}
        """
        prompt = TEMPLATE_ANALYSIS_PROMPT.format(content=content)
        raw = self._call_ai(provider, api_key, prompt)
        return self._parse_json(raw, {
            "is_blank_form": True,
            "purpose": "",
            "requirements": [],
            "notes": "분석 실패",
        })

    def analyze_completed_report(
        self, content: str, type_name: str, template_analysis: dict,
        provider: str, api_key: str
    ) -> dict:
        """완료 보고서를 분석해 요구사항 채움·오류 타입·해결 방안·AI 참고 내용을 반환한다.

        Args:
            content: 완료 보고서 텍스트
            type_name: 보고서 타입명
            template_analysis: 해당 보고서 타입의 형식 파일 분석 결과
            provider: AI 제공사 식별자
            api_key: API 키
        Returns:
            {"is_mismatched": bool, "mismatch_reason": str, "requirements_filled": [...],
             "error_type": str, "solution": str, "ai_reference": str}
        """
        reqs = template_analysis.get("requirements", [])
        reqs_text = "\n".join(
            f"- {r['field']}: {r.get('description', '')}" for r in reqs
        ) or "요구사항 없음"

        prompt = COMPLETED_REPORT_PROMPT.format(
            type_name=type_name,
            requirements=reqs_text,
            content=content,
        )
        raw = self._call_ai(provider, api_key, prompt)
        return self._parse_json(raw, {
            "is_mismatched": False,
            "mismatch_reason": "",
            "requirements_filled": [],
            "error_type": "",
            "solution": "",
            "ai_reference": "분석 실패",
        })

    def synthesize(
        self, type_name: str, template_analysis: dict,
        completed_analyses: list[dict], provider: str, api_key: str
    ) -> dict:
        """형식 파일 분석 + 완료 보고서 분석들을 종합해 AI 보고서 생성 지침을 반환한다.

        Args:
            type_name: 보고서 타입명
            template_analysis: 형식 파일 분석 결과
            completed_analyses: 완료 보고서 분석 결과 리스트
            provider: AI 제공사 식별자
            api_key: API 키
        Returns:
            {"summary": str, "common_patterns": str, "key_requirements": [...], "ai_guidance": str}
        """
        analyses_text = "\n\n".join(
            f"[{i+1}번 완료 보고서]\n"
            f"오류 타입: {a.get('error_type', '')}\n"
            f"해결 방안: {a.get('solution', '')}\n"
            f"AI 참고: {a.get('ai_reference', '')}"
            for i, a in enumerate(completed_analyses)
        ) or "등록된 완료 보고서 없음"

        reqs = template_analysis.get("requirements", [])
        reqs_text = "\n".join(
            f"- {r['field']}: {r.get('description', '')}" for r in reqs
        ) or "없음"

        prompt = SYNTHESIS_PROMPT.format(
            type_name=type_name,
            purpose=template_analysis.get("purpose", ""),
            requirements=reqs_text,
            notes=template_analysis.get("notes", ""),
            count=len(completed_analyses),
            completed_analyses=analyses_text,
        )
        raw = self._call_ai(provider, api_key, prompt)
        return self._parse_json(raw, {
            "summary": "종합 분석 실패",
            "common_patterns": "",
            "key_requirements": [],
            "ai_guidance": "",
        })

    def _call_ai(self, provider: str, api_key: str, prompt: str) -> str:
        """선택된 AI 제공사에 프롬프트를 전달하고 응답 텍스트를 반환한다.

        Args:
            provider: AI 제공사 식별자
            api_key: API 키
            prompt: 분석 요청 프롬프트
        Returns:
            AI 응답 원문 텍스트
        """
        if provider == "claude":
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            msg = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
            )
            return msg.content[0].text

        if provider in ("grok", "openai", "groq"):
            from openai import OpenAI
            base_urls = {
                "grok": "https://api.x.ai/v1",
                "groq": "https://api.groq.com/openai/v1",
            }
            models = {
                "grok": "grok-3-mini",
                "groq": "llama-3.3-70b-versatile",
                "openai": "gpt-4o-mini",
            }
            kwargs = {"api_key": api_key}
            if provider in base_urls:
                kwargs["base_url"] = base_urls[provider]
            client = OpenAI(**kwargs)
            resp = client.chat.completions.create(
                model=models[provider],
                messages=[{"role": "user", "content": prompt}],
                max_tokens=4096,
            )
            return resp.choices[0].message.content

        if provider == "gemini":
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel("gemini-2.0-flash")
            resp = model.generate_content(prompt)
            return resp.text

        raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

    def _parse_json(self, raw: str, fallback: dict) -> dict:
        """AI 응답 텍스트에서 JSON 객체를 추출한다. 실패 시 fallback 반환.

        Args:
            raw: AI 응답 원문
            fallback: 파싱 실패 시 반환할 기본값
        Returns:
            파싱된 딕셔너리
        """
        try:
            start = raw.find("{")
            end = raw.rfind("}") + 1
            return json.loads(raw[start:end])
        except Exception:
            return fallback
