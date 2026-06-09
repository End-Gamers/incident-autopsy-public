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
      "description": "이 항목을 채우기 위해 필요한 정보 및 입력 형식. 플레이스홀더가 있다면 어떤 형식으로 입력해야 하는지 명시할 것",
      "input_format": "입력 형식 힌트 (예: YYYYMMDD 날짜, 자유 텍스트, 선택값 등)",
      "is_table_cell": false,
      "table_fill_guide": "표 셀인 경우 어떤 내용을 어떻게 채워야 하는지 구체적인 작성 지침 (표 셀이 아니면 빈 문자열)"
    }}
  ],
  "notes": "추가 분석 내용 (없으면 빈 문자열)"
}}

판단 기준:
- 항목값이 대부분 비어있거나 예시/안내 문구만 있으면 is_blank_form: true
- 실제 사건·날짜·이름 등 구체적인 내용이 작성되어 있으면 is_blank_form: false

플레이스홀더 형식 인식 기준 (input_format 결정에 사용):
- yyyymmdd, YYYYMMDD, yyyy-mm-dd, yyyy/mm/dd, yy.mm.dd 등 → "날짜 (YYYY-MM-DD 형식)"
- yyyy-mm-dd hh:mm, yyyymmdd hhmm 등 날짜+시간 조합 → "날짜+시각 (YYYY-MM-DD HH:MM 형식)"
- xxxx, XXXX, ______, ○○○○, [ ] 등 채우기를 암시하는 기호/반복 문자 → "자유 텍스트"
- N명, N건, N개 등 숫자 자리 표시 → "숫자"
- 홍길동, 담당자명, 성명 등 사람 이름을 암시하는 예시 → "담당자 이름"
- 팀명, 부서명 등 조직 단위를 암시하는 예시 → "팀/부서명"
- ①②③ 또는 번호가 매겨진 빈 항목 → "목록 항목 (번호 순으로 작성)"
- 그 외 패턴은 문맥을 보고 가장 적합한 입력 형식을 추론하여 기술

표(테이블) 셀 분석 기준 (is_table_cell, table_fill_guide):
- 문서에 표가 포함된 경우 각 데이터 셀을 별도 requirements 항목으로 추출
- is_table_cell: true로 표시하고, 해당 셀의 레이블(행·열 헤더)을 field에 기재
- table_fill_guide: 이 셀에 어떤 데이터를 어떤 기준으로 채워야 하는지 구체적으로 기술 (예: "장애 발생 시각을 YYYY-MM-DD HH:MM 형식으로 입력", "영향받은 시스템 컴포넌트를 쉼표로 구분하여 나열")
- 레이블(항목명) 셀은 requirements에 포함하지 않음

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
  "summary": {{
    "error_type": "오류 유형 분류 (예: DB 연결 오류, 메모리 부족, 네트워크 오류 등)",
    "incident_time": "보고서에서 추출한 오류 발생 추정 시각 (YYYY-MM-DD HH:MM 형식, 확인 불가 시 빈 문자열)",
    "report_date": "보고서에서 추출한 보고일 (YYYY-MM-DD 형식, 확인 불가 시 빈 문자열)",
    "brief": "이 보고서가 다루는 오류와 조치 결과를 2~3문장으로 간략 요약"
  }},
  "error_analysis": {{
    "cause": "오류 원인 및 내용 — 어떤 시스템에서 어떤 오류가 발생했는지, 연쇄 영향까지 포함하여 구체적으로 기술",
    "solution": "해결 방안 및 조치 방법 — 즉시 조치 내용과 재발 방지 방안을 구분하여 기술"
  }},
  "report_content": {{
    "title_naming_rule": "이 보고서 제목에서 파악된 네이밍 룰 (예: '[시스템명] 오류명 및 조치현황보고', '오류 유형 + 조치 키워드 조합' 등 실제 제목을 근거로 구체적으로 기술)",
    "requirements_filled": [
      {{"field": "항목명", "value": "이 보고서에 입력된 실제 내용"}}
    ],
    "table_fill_patterns": [
      {{
        "table_label": "표 식별 레이블 (예: '조치 현황', '오류 발생 이력' 등 표 제목 또는 위치 설명)",
        "columns": ["열1 헤더", "열2 헤더"],
        "fill_guide": "이 표의 각 행에 어떤 데이터를 어떤 순서와 형식으로 채워야 하는지 구체적으로 기술",
        "example_row": "이 완료 보고서에서 실제로 입력된 대표 행 예시 (셀 값을 ' | ' 로 구분)"
      }}
    ],
    "added_fields": [
      {{"field": "추가된 항목명", "reason": "원본 양식 요구사항에 없었지만 이 보고서에 추가된 이유 추론"}}
    ],
    "removed_fields": [
      {{"field": "삭제된 항목명", "reason": "원본 양식 요구사항에 있었지만 이 보고서에서 빠진 이유 추론"}}
    ],
    "future_requirements": [
      {{"field": "항목명", "description": "추후 동일 유형 보고서 작성 시 이 항목에 필요한 정보와 작성 기준"}}
    ],
    "ai_reference": "AI가 로그 분석 결과를 토대로 이 양식의 보고서를 자동 생성할 때 반드시 참고해야 할 핵심 내용"
  }},
  "is_mismatched": false,
  "mismatch_reason": ""
}}

판단 기준:
- is_mismatched: 이 문서가 위 보고서 타입 양식과 무관하다고 판단되면 true
- added_fields: 완료 보고서에 있으나 원본 양식 요구사항에 없는 항목 (없으면 빈 배열)
- removed_fields: 원본 양식 요구사항에 있으나 완료 보고서에서 빠진 항목 (없으면 빈 배열)
- future_requirements: 이 보고서를 분석하여 향후 동일 유형 작성 시 반드시 포함해야 할 항목 (없으면 빈 배열)
- table_fill_patterns: 보고서에 표가 포함된 경우 각 표별로 열 구성·작성 방법·실제 입력 예시를 추출 (표가 없으면 빈 배열)"""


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
        provider: str, api_key: str, has_template: bool = True,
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
            {"summary": {...}, "error_analysis": {...}, "report_content": {...},
             "is_mismatched": bool, "mismatch_reason": str}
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
        raw = self._call_ai(provider, api_key, prompt)
        return self._parse_json(raw, {
            "summary": {"error_type": "", "incident_time": "", "report_date": "", "brief": "분석 실패"},
            "error_analysis": {"cause": "", "solution": ""},
            "report_content": {
                "title_naming_rule": "",
                "requirements_filled": [],
                "table_fill_patterns": [],
                "added_fields": [],
                "removed_fields": [],
                "future_requirements": [],
                "ai_reference": "",
            },
            "is_mismatched": False,
            "mismatch_reason": "",
        })

    def synthesize_incremental(
        self, type_name: str, template_analysis: dict,
        new_analysis: dict, previous_synthesis: dict | None,
        total_count: int, provider: str, api_key: str,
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

        rc = new_analysis.get("report_content") or {}
        ea = new_analysis.get("error_analysis") or {}
        sm = new_analysis.get("summary") or {}

        future_text = ", ".join(
            f['field'] for f in (rc.get("future_requirements") or [])
        ) or "없음"
        added_text = ", ".join(
            f"{f['field']}({f.get('reason','')})"
            for f in (rc.get("added_fields") or [])
        ) or "없음"
        removed_text = ", ".join(
            f"{f['field']}({f.get('reason','')})"
            for f in (rc.get("removed_fields") or [])
        ) or "없음"

        prompt = SYNTHESIS_INCREMENTAL_PROMPT.format(
            type_name=type_name,
            total_count=total_count,
            prev_count=prev_count,
            purpose=template_analysis.get("purpose", ""),
            requirements=reqs_text,
            notes=template_analysis.get("notes", ""),
            previous_synthesis=prev_text,
            error_type=sm.get("error_type", ""),
            solution=ea.get("solution", ""),
            ai_reference=rc.get("ai_reference", ""),
            future_requirements=future_text,
            added_fields=added_text,
            removed_fields=removed_text,
        )
        raw = self._call_ai(provider, api_key, prompt)
        return self._parse_json(raw, {
            "summary": "종합 분석 실패",
            "common_patterns": "",
            "key_requirements": [],
            "ai_guidance": "",
        })

    def synthesize(
        self, type_name: str, template_analysis: dict,
        completed_analyses: list[dict], provider: str, api_key: str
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
            rc = a.get("report_content") or {}
            ea = a.get("error_analysis") or {}
            sm = a.get("summary") or {}
            lines = [
                f"[{i+1}번 완료 보고서]",
                f"오류 타입: {sm.get('error_type', '')}",
                f"해결 방안: {ea.get('solution', '')}",
                f"AI 참고: {rc.get('ai_reference', '')}",
            ]
            added = rc.get("added_fields") or []
            removed = rc.get("removed_fields") or []
            future = rc.get("future_requirements") or []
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
        raw = self._call_ai(provider, api_key, prompt)
        return self._parse_json(raw, {
            "summary": "종합 분석 실패",
            "common_patterns": "",
            "key_requirements": [],
            "ai_guidance": "",
        })

    def _call_ai(self, provider: str, api_key: str, prompt: str) -> str:
        """선택된 AI 제공사에 프롬프트를 전달하고 응답 텍스트를 반환한다.
        지원 제공사는 JSON 모드를 강제하여 파싱 오류를 방지한다.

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

        if provider == "groq":
            from groq import Groq
            client = Groq(api_key=api_key)
            resp = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=8192,
                response_format={"type": "json_object"},
            )
            return resp.choices[0].message.content or ""

        if provider == "bedrock":
            import os
            import boto3
            region = os.getenv("BEDROCK_REGION", os.getenv("AWS_REGION", "us-east-1"))
            if api_key and ":" in api_key:
                access_key, secret_key = api_key.split(":", 1)
                client = boto3.client(
                    "bedrock-runtime",
                    region_name=region,
                    aws_access_key_id=access_key,
                    aws_secret_access_key=secret_key,
                )
            else:
                client = boto3.client("bedrock-runtime", region_name=region)
            resp = client.converse(
                modelId="us.anthropic.claude-sonnet-4-6",
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 4096},
            )
            return resp["output"]["message"]["content"][0]["text"]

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
