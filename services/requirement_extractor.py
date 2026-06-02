from __future__ import annotations
import hashlib
import json


PROMPT_TEMPLATE = """당신은 보고서 양식 분석 전문가입니다.
아래 문서를 분석하여 이 보고서가 요구하는 항목 목록을 JSON 형식으로만 응답해주세요. 다른 텍스트는 포함하지 마세요.

각 항목은 {{"field": "항목명", "value": "입력된 값 또는 null"}} 형식입니다.
- 빈칸이나 작성 예정인 항목은 value를 null로 반환하세요.
- 이미 내용이 채워진 항목은 해당 값을 반환하세요.

응답 형식:
[{{"field": "...", "value": "..." }}, ...]

[문서 내용]
{content}"""


class RequirementExtractor:
    """보고서 문서에서 AI를 사용해 요구사항 목록을 추출하는 서비스"""

    def extract(self, content: str, provider: str, api_key: str) -> list[dict]:
        """AI를 사용해 보고서 문서에서 요구사항 목록을 추출한다.

        Args:
            content: 파싱된 보고서 텍스트
            provider: AI 제공사 식별자 (claude/grok/groq/gemini/openai)
            api_key: 해당 제공사 API 키
        Returns:
            [{"field": "항목명", "value": "값 또는 null"}, ...] 형식의 리스트
        """
        prompt = PROMPT_TEMPLATE.format(content=content)
        raw = self._call_ai(provider, api_key, prompt)
        return self._parse(raw)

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
                max_tokens=2048,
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
                max_tokens=2048,
            )
            return resp.choices[0].message.content

        if provider == "gemini":
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel("gemini-2.0-flash")
            resp = model.generate_content(prompt)
            return resp.text

        raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

    def _parse(self, raw: str) -> list[dict]:
        """AI 응답 텍스트에서 JSON 배열을 추출한다.

        Args:
            raw: AI 응답 원문
        Returns:
            요구사항 딕셔너리 리스트. 파싱 실패 시 오류 항목 1개 반환.
        """
        try:
            start = raw.find("[")
            end = raw.rfind("]") + 1
            items = json.loads(raw[start:end])
            return [
                {"field": str(i.get("field", "")), "value": i.get("value")}
                for i in items if i.get("field")
            ]
        except Exception:
            return [{"field": "요구사항 분석 실패", "value": None}]

    @staticmethod
    def compute_hash(requirements: list[dict]) -> str:
        """요구사항 필드명 목록으로 타입 식별 해시를 계산한다.

        Args:
            requirements: 요구사항 딕셔너리 리스트
        Returns:
            SHA256 앞 8자리 해시 문자열
        """
        fields = sorted(r["field"] for r in requirements if r.get("field"))
        return hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:8]
