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

[원본 양식 요구사항]
{requirements}

[완료 보고서 내용]
{content}

아래 JSON 형식으로만 분석 결과를 응답해주세요. 다른 텍스트는 포함하지 마세요.

{{
  "is_mismatched": false,
  "mismatch_reason": "",
  "added_fields": [
    {{"field": "추가된 항목명", "reason": "원본 양식에 없던 이 항목이 추가된 이유 추론"}}
  ],
  "removed_fields": [
    {{"field": "삭제된 항목명", "reason": "원본 양식에 있었지만 이 보고서에서 삭제된 이유 추론"}}
  ],
  "requirements_filled": [
    {{"field": "항목명", "value": "입력된 내용"}}
  ],
  "future_requirements": [
    {{"field": "항목명", "description": "추후 보고서 작성 시 이 항목에 필요한 정보와 작성 기준"}}
  ],
  "error_type": "오류 유형 분류 (예: DB 연결 오류, 메모리 부족, 네트워크 오류 등)",
  "solution": "해결 방안 요약",
  "ai_reference": "AI가 로그 분석 및 보고서 자동 생성 시 참고해야 할 핵심 내용"
}}

판단 기준:
- 이 문서가 위 보고서 타입의 양식에 해당하지 않는다고 판단되면 is_mismatched: true로 설정
- added_fields: 완료 보고서에 있으나 원본 양식 요구사항에 없는 항목 (없으면 빈 배열)
- removed_fields: 원본 양식 요구사항에 있으나 완료 보고서에서 빠진 항목 (없으면 빈 배열)
- future_requirements: 이 완료 보고서를 분석하여 추후 동일 유형 보고서 작성 시 반드시 포함해야 할 항목과 작성 기준"""


SYNTHESIS_INCREMENTAL_PROMPT = """당신은 IT 장애 분석 전문가입니다.
"{type_name}" 보고서 타입에 새 완료 보고서가 등록되었습니다 (현재까지 누적 {total_count}건). 종합 분석을 갱신해주세요.

[보고서 형식 분석]
목적: {purpose}
요구사항: {requirements}
추가 분석: {notes}

[기존 종합 분석 ({prev_count}건 기반)]
{previous_synthesis}

[신규 완료 보고서 분석]
오류 타입: {error_type}
해결 방안: {solution}
AI 참고: {ai_reference}
추후 요구사항: {future_requirements}
추가된 항목: {added_fields}
삭제된 항목: {removed_fields}

기존 종합 분석에 신규 완료 보고서 분석 내용을 통합하여 갱신된 종합 분석을 생성해주세요.
아래 JSON 스키마를 엄격히 따르세요. 다른 텍스트나 추가 키는 포함하지 마세요.

중요 타입 제약:
- summary, common_patterns, ai_guidance 는 반드시 평문 문자열(string)이어야 합니다. 객체나 배열을 사용하지 마세요.
- key_requirements 는 반드시 {{"field":"...", "description":"..."}} 객체의 배열이어야 합니다.
- 각 문자열 필드는 500자 이내로 간결하게 작성하세요.

{{
  "summary": "갱신된 종합 분석 요약 — 2~3문장, 누적 {total_count}건 기반임을 반영한 평문 문자열",
  "common_patterns": "지금까지 등록된 완료 보고서들에서 발견된 공통 장애 패턴 — 평문 문자열",
  "ai_guidance": "AI가 로그 분석 결과를 바탕으로 이 양식의 보고서를 생성할 때 따라야 할 구체적인 지침 — 평문 문자열",
  "key_requirements": [{{"field": "항목명", "description": "이 항목에 필요한 정보와 작성 기준"}}]
}}"""


SYNTHESIS_FULL_PROMPT = """당신은 IT 장애 분석 전문가입니다.
다음은 "{type_name}" 보고서 타입의 분석 정보입니다.

[보고서 형식 분석]
목적: {purpose}
요구사항: {requirements}
추가 분석: {notes}

[완료 보고서 분석 목록 ({count}건)]
{completed_analyses}

위 내용을 종합하여 향후 AI가 로그 분석 결과를 토대로 이 양식에 맞는 보고서를 작성할 때 참고하고 가이드할 내용을 정리해주세요.
아래 JSON 스키마를 엄격히 따르세요. 다른 텍스트나 추가 키는 포함하지 마세요.

중요 타입 제약:
- summary, common_patterns, ai_guidance 는 반드시 평문 문자열(string)이어야 합니다. 객체나 배열을 사용하지 마세요.
- key_requirements 는 반드시 {{"field":"...", "description":"..."}} 객체의 배열이어야 합니다.
- 각 문자열 필드는 500자 이내로 간결하게 작성하세요.

{{
  "summary": "종합 분석 요약 — 2~3문장 평문 문자열",
  "common_patterns": "완료 보고서들에서 발견된 공통 장애 패턴 — 평문 문자열",
  "ai_guidance": "AI가 로그 분석 결과를 바탕으로 이 양식의 보고서를 생성할 때 따라야 할 구체적인 지침 — 평문 문자열",
  "key_requirements": [{{"field": "항목명", "description": "이 항목에 필요한 정보와 작성 기준"}}]
}}"""


class ReportTypeAnalyzer:
    """보고서 형식 파일·완료 보고서·종합 분석을 AI로 수행하는 서비스"""

    def analyze_template(self, content: str, provider: str, api_key: str, aws_credentials: dict | None = None) -> dict:
        """빈 양식 파일을 분석해 목적·요구사항·추론 내용을 반환한다.

        Args:
            content: 파싱된 보고서 텍스트
            provider: AI 제공사 식별자
            api_key: API 키
            aws_credentials: Bedrock용 임시 자격증명 (선택)
        Returns:
            {"is_blank_form": bool, "purpose": str, "requirements": [...], "notes": str}
        """
        prompt = TEMPLATE_ANALYSIS_PROMPT.format(content=content)
        raw = self._call_ai(provider, api_key, prompt, aws_credentials=aws_credentials)
        return self._parse_json(raw, {
            "is_blank_form": True,
            "purpose": "",
            "requirements": [],
            "notes": "분석 실패",
        })

    def analyze_completed_report(
        self, content: str, type_name: str, template_analysis: dict,
        provider: str, api_key: str, has_template: bool = True,
        aws_credentials: dict | None = None,
    ) -> dict:
        """완료 보고서를 분석해 항목 채움·추가/삭제 이유·추후 요구사항·AI 참고 내용을 반환한다.

        Args:
            content: 완료 보고서 텍스트
            type_name: 보고서 타입명
            template_analysis: 해당 보고서 타입의 형식 파일 분석 결과
            provider: AI 제공사 식별자
            api_key: API 키
            has_template: 형식 파일 분석이 존재하는지 여부 (False면 항목 비교 분석 생략)
        Returns:
            {"is_mismatched": bool, "mismatch_reason": str,
             "added_fields": [...], "removed_fields": [...],
             "requirements_filled": [...], "future_requirements": [...],
             "error_type": str, "solution": str, "ai_reference": str}
        """
        reqs = template_analysis.get("requirements", [])
        reqs_text = "\n".join(
            f"- {r['field']}: {r.get('description', '')}" for r in reqs
        ) if has_template and reqs else "형식 파일 미등록 — 항목 비교 불가"

        prompt = COMPLETED_REPORT_PROMPT.format(
            type_name=type_name,
            requirements=reqs_text,
            content=content,
        )
        raw = self._call_ai(provider, api_key, prompt, aws_credentials=aws_credentials)
        return self._parse_json(raw, {
            "is_mismatched": False,
            "mismatch_reason": "",
            "added_fields": [],
            "removed_fields": [],
            "requirements_filled": [],
            "future_requirements": [],
            "error_type": "",
            "solution": "",
            "ai_reference": "분석 실패",
        })

    def synthesize_incremental(
        self, type_name: str, template_analysis: dict,
        new_analysis: dict, previous_synthesis: dict | None,
        total_count: int, provider: str, api_key: str,
        aws_credentials: dict | None = None,
    ) -> dict:
        """완료 보고서 분석 1건과 이전 종합 분석을 합쳐 갱신된 종합 분석을 반환한다.
        완료 보고서 등록 후 자동 갱신 시 사용한다.

        Args:
            type_name: 보고서 타입명
            template_analysis: 형식 파일 분석 결과
            new_analysis: 방금 등록된 완료 보고서 분석 결과
            previous_synthesis: 직전 종합 분석 딕셔너리 (없으면 None)
            total_count: 현재까지 누적된 유효 완료 보고서 총 건수
            provider: AI 제공사 식별자
            api_key: API 키
        Returns:
            {"summary": str, "common_patterns": str, "key_requirements": [...], "ai_guidance": str}
        """
        reqs = template_analysis.get("requirements", [])
        reqs_text = "\n".join(
            f"- {r['field']}: {r.get('description', '')}" for r in reqs
        ) or "없음"

        prev_count = total_count - 1
        if previous_synthesis:
            key_reqs = previous_synthesis.get("key_requirements") or []
            key_reqs_text = ", ".join(
                r["field"] if isinstance(r, dict) else r for r in key_reqs
            )
            prev_text = (
                f"요약: {previous_synthesis.get('summary', '')}\n"
                f"공통 패턴: {previous_synthesis.get('common_patterns', '')}\n"
                f"핵심 항목: {key_reqs_text}\n"
                f"AI 지침: {previous_synthesis.get('ai_guidance', '')}"
            )
        else:
            prev_text = "없음 (첫 번째 완료 보고서)"
            prev_count = 0

        future_text = ", ".join(
            f['field'] for f in (new_analysis.get("future_requirements") or [])
        ) or "없음"
        added_text = ", ".join(
            f"{f['field']}({f.get('reason','')})"
            for f in (new_analysis.get("added_fields") or [])
        ) or "없음"
        removed_text = ", ".join(
            f"{f['field']}({f.get('reason','')})"
            for f in (new_analysis.get("removed_fields") or [])
        ) or "없음"

        prompt = SYNTHESIS_INCREMENTAL_PROMPT.format(
            type_name=type_name,
            total_count=total_count,
            prev_count=prev_count,
            purpose=template_analysis.get("purpose", ""),
            requirements=reqs_text,
            notes=template_analysis.get("notes", ""),
            previous_synthesis=prev_text,
            error_type=new_analysis.get("error_type", ""),
            solution=new_analysis.get("solution", ""),
            ai_reference=new_analysis.get("ai_reference", ""),
            future_requirements=future_text,
            added_fields=added_text,
            removed_fields=removed_text,
        )
        raw = self._call_ai(provider, api_key, prompt, aws_credentials=aws_credentials)
        return self._parse_json(raw, {
            "summary": "종합 분석 실패",
            "common_patterns": "",
            "key_requirements": [],
            "ai_guidance": "",
        })

    def synthesize(
        self, type_name: str, template_analysis: dict,
        completed_analyses: list[dict], provider: str, api_key: str,
        aws_credentials: dict | None = None,
    ) -> dict:
        """전체 완료 보고서 분석을 처음부터 종합해 AI 보고서 생성 지침을 반환한다.
        수동 재시도(retry) 시 사용한다.

        Args:
            type_name: 보고서 타입명
            template_analysis: 형식 파일 분석 결과
            completed_analyses: 완료 보고서 분석 결과 전체 리스트
            provider: AI 제공사 식별자
            api_key: API 키
        Returns:
            {"summary": str, "common_patterns": str, "key_requirements": [...], "ai_guidance": str}
        """
        def _fmt(i: int, a: dict) -> str:
            lines = [
                f"[{i+1}번 완료 보고서]",
                f"오류 타입: {a.get('error_type', '')}",
                f"해결 방안: {a.get('solution', '')}",
                f"AI 참고: {a.get('ai_reference', '')}",
            ]
            added = a.get("added_fields") or []
            removed = a.get("removed_fields") or []
            future = a.get("future_requirements") or []
            if added:
                lines.append("추가된 항목: " + ", ".join(
                    f"{f['field']}({f.get('reason','')})" for f in added
                ))
            if removed:
                lines.append("삭제된 항목: " + ", ".join(
                    f"{f['field']}({f.get('reason','')})" for f in removed
                ))
            if future:
                lines.append("추후 요구사항: " + ", ".join(
                    f['field'] for f in future
                ))
            return "\n".join(lines)

        reqs = template_analysis.get("requirements", [])
        reqs_text = "\n".join(
            f"- {r['field']}: {r.get('description', '')}" for r in reqs
        ) or "없음"

        analyses_text = "\n\n".join(
            _fmt(i, a) for i, a in enumerate(completed_analyses)
        ) or "등록된 완료 보고서 없음"

        prompt = SYNTHESIS_FULL_PROMPT.format(
            type_name=type_name,
            purpose=template_analysis.get("purpose", ""),
            requirements=reqs_text,
            notes=template_analysis.get("notes", ""),
            count=len(completed_analyses),
            completed_analyses=analyses_text,
        )
        raw = self._call_ai(provider, api_key, prompt, aws_credentials=aws_credentials)
        return self._parse_json(raw, {
            "summary": "종합 분석 실패",
            "common_patterns": "",
            "key_requirements": [],
            "ai_guidance": "",
        })

    def _call_ai(self, provider: str, api_key: str, prompt: str, aws_credentials: dict | None = None) -> str:
        """선택된 AI 제공사에 프롬프트를 전달하고 응답 텍스트를 반환한다.
        지원 제공사는 JSON 모드를 강제하여 파싱 오류를 방지한다.

        Args:
            provider: AI 제공사 식별자
            api_key: API 키
            prompt: 분석 요청 프롬프트
            aws_credentials: Bedrock용 임시 자격증명 딕셔너리 (선택)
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
                max_tokens=8192,
                response_format={"type": "json_object"},  # JSON 모드 강제
            )
            return resp.choices[0].message.content or ""

        if provider == "gemini":
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel(
                "gemini-2.0-flash",
                generation_config={"response_mime_type": "application/json"},  # JSON 모드 강제
            )
            resp = model.generate_content(prompt)
            return resp.text

        if provider == "bedrock":
            import boto3
            creds = aws_credentials or {}
            session = boto3.Session(
                aws_access_key_id=creds.get("access_key_id"),
                aws_secret_access_key=creds.get("secret_access_key"),
                aws_session_token=creds.get("session_token"),
                region_name="us-east-1",
            )
            client = session.client("bedrock-runtime")
            import json as _json
            body = _json.dumps({
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": 4096,
                "messages": [{"role": "user", "content": prompt}],
            })
            resp = client.invoke_model(
                modelId="us.anthropic.claude-sonnet-4-6",
                body=body,
                contentType="application/json",
                accept="application/json",
            )
            result = _json.loads(resp["body"].read())
            return result["content"][0]["text"]

        raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

    def _parse_json(self, raw: str, fallback: dict) -> dict:
        """AI 응답 텍스트에서 JSON 객체를 추출한다. 실패 시 fallback 반환.
        마크다운 코드 블록을 제거하고 json_repair로 LLM JSON 오류를 보정한다.

        Args:
            raw: AI 응답 원문
            fallback: 파싱 실패 시 반환할 기본값
        Returns:
            파싱된 딕셔너리
        """
        if not raw:
            return fallback
        import re as _re
        text = _re.sub(r'```(?:json)?\s*', '', raw).strip()
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            return fallback
        candidate = text[start:end + 1]
        # 1차 시도: 그대로 파싱
        try:
            return json.loads(candidate)
        except Exception:
            pass
        # 2차 시도: json_repair로 LLM 특유의 JSON 오류 보정 (누락 쉼표, 미탈출 개행 등)
        try:
            from json_repair import repair_json
            result = repair_json(candidate, return_objects=True)
            if isinstance(result, dict):
                return result
        except Exception:
            pass
        return fallback
