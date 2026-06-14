import logging
import time
from collections.abc import Generator

from ai.bedrock_client import BedrockClient
from ai.claude_client import ClaudeClient
from ai.groq_client import GroqClient
from ai.prompts import (
    TRIAGE_SYSTEM_PROMPT, RCA_SYSTEM_PROMPT, REPORT_SYSTEM_PROMPT,
    build_triage_prompt, build_rca_prompt, build_report_prompt,
)
from ai.base import extract_json
from ai.tool_executor import repo

logger = logging.getLogger(__name__)


class AIDispatcher:
    """선택된 AI 제공사에 맞는 클라이언트를 호출하는 디스패처"""

    def dispatch(
        self,
        provider: str,
        log_content: str,
        api_key: str,
        aws_credentials: dict | None = None,
    ) -> dict:
        """AI 제공사에 로그 분석 요청을 전달하고 결과를 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/groq/bedrock)
            log_content: 분석할 로그 텍스트
            api_key: 해당 제공사의 API 키 (bedrock은 네이티브 API 키 또는 AWS Access Key ID)
            aws_credentials: Bedrock IAM 임시 자격증명 딕셔너리
                             (access_key_id, secret_access_key, session_token)
        Returns:
            분석 결과 딕셔너리 (cause, evidence, impact, recommendation)
        Raises:
            ValueError: 지원하지 않는 제공사인 경우
        """
        clients = {
            "claude": ClaudeClient,
            "groq": GroqClient,
            "bedrock": BedrockClient,
        }
        if provider not in clients:
            raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

        if provider == "bedrock" and aws_credentials:
            client = BedrockClient(
                api_key,
                secret=aws_credentials.get("secret_access_key"),
                token=aws_credentials.get("session_token"),
            )
        else:
            client = clients[provider](api_key)
        return client.analyze(log_content)

    def dispatch_fill_report(
        self, provider: str, template_text: str, analysis_result: dict,
        api_key: str, synthesis: dict | None = None, type_id: str = "",
        similar_report: dict | None = None, aws_credentials: dict | None = None,
    ) -> str:
        """AI 제공사에 보고서 양식 채우기 요청을 전달하고 완성 텍스트를 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/groq/bedrock)
            template_text: 보고서 양식 텍스트
            analysis_result: 로그 분석 결과 딕셔너리
            api_key: 해당 제공사의 API 키
            synthesis: 종합 분석 딕셔너리 (ai_guidance, common_patterns, key_requirements 활용, 선택)
            type_id: 생성 대상 보고서 타입 UUID (선택)
            similar_report: 유사 완료 보고서 정보 (선택)
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
        Returns:
            AI가 채운 완성 보고서 텍스트
        """
        if provider == "bedrock":
            if aws_credentials:
                client = BedrockClient(
                    api_key,
                    secret=aws_credentials.get("secret_access_key"),
                    token=aws_credentials.get("session_token"),
                )
            else:
                client = BedrockClient(api_key)
        elif provider in ("claude", "groq"):
            clients = {"claude": ClaudeClient, "groq": GroqClient}
            client = clients[provider](api_key)
        else:
            raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")
        return client.fill_report(template_text, analysis_result, synthesis, type_id, similar_report)

    def dispatch_multi_agent(
        self,
        provider: str,
        log_content: str,
        api_key: str,
        aws_credentials: dict | None = None,
    ) -> Generator[dict, None, None]:
        """멀티 에이전트 파이프라인으로 로그를 분석하고 각 단계 결과를 순차적으로 yield한다.

        Triage → RCA → Report 세 에이전트가 순차적으로 협업하며,
        각 에이전트 완료 시점마다 결과를 즉시 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/groq/bedrock)
            log_content: 분석할 로그 텍스트
            api_key: 해당 제공사의 API 키
            aws_credentials: Bedrock IAM 임시 자격증명 딕셔너리 (선택)
        Yields:
            {"agent": "triage"|"rca"|"report", "status": "running"|"done", "result": dict}
        """
        import anthropic as _anthropic

        if provider == "bedrock":
            client_obj = BedrockClient(
                api_key,
                secret=aws_credentials.get("secret_access_key") if aws_credentials else None,
                token=aws_credentials.get("session_token") if aws_credentials else None,
            )
        elif provider in ("claude", "groq"):
            client_obj = {"claude": ClaudeClient, "groq": GroqClient}[provider](api_key)
        else:
            raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

        # ── Agent 1: Triage ───────────────────────────────────────────────────
        yield {"agent": "triage", "status": "running", "result": {}}

        include_hint = provider == "groq"
        _t0 = time.monotonic()
        triage_raw = self._call_agent(
            provider=provider,
            client_obj=client_obj,
            system_prompt=TRIAGE_SYSTEM_PROMPT,
            user_prompt=build_triage_prompt(log_content, include_hint),
            api_key=api_key,
            aws_credentials=aws_credentials,
            use_tools=True,
        )
        triage_elapsed = round((time.monotonic() - _t0) * 1000)
        triage_result = extract_json(triage_raw)
        logger.info("[MultiAgent] Triage 완료: severity=%s elapsed=%dms", triage_result.get("severity"), triage_elapsed)
        yield {"agent": "triage", "status": "done", "result": triage_result, "elapsed_ms": triage_elapsed}

        # ── Agent 2: RCA ──────────────────────────────────────────────────────
        yield {"agent": "rca", "status": "running", "result": {}}

        _t0 = time.monotonic()
        rca_raw = self._call_agent(
            provider=provider,
            client_obj=client_obj,
            system_prompt=RCA_SYSTEM_PROMPT,
            user_prompt=build_rca_prompt(log_content, triage_result),
            api_key=api_key,
            aws_credentials=aws_credentials,
            use_tools=False,
        )
        rca_elapsed = round((time.monotonic() - _t0) * 1000)
        rca_result = extract_json(rca_raw)
        logger.info("[MultiAgent] RCA 완료: error_type=%s elapsed=%dms", rca_result.get("error_type"), rca_elapsed)
        yield {"agent": "rca", "status": "done", "result": rca_result, "elapsed_ms": rca_elapsed}

        # ── Agent 3: Report ───────────────────────────────────────────────────
        yield {"agent": "report", "status": "running", "result": {}}

        _t0 = time.monotonic()
        report_raw = self._call_agent(
            provider=provider,
            client_obj=client_obj,
            system_prompt=REPORT_SYSTEM_PROMPT,
            user_prompt=build_report_prompt(log_content, triage_result, rca_result),
            api_key=api_key,
            aws_credentials=aws_credentials,
            use_tools=False,
        )
        report_elapsed = round((time.monotonic() - _t0) * 1000)
        report_result = extract_json(report_raw)
        logger.info("[MultiAgent] Report 완료: title=%s elapsed=%dms", report_result.get("title"), report_elapsed)
        yield {"agent": "report", "status": "done", "result": report_result, "elapsed_ms": report_elapsed}

    def _call_agent(
        self,
        provider: str,
        client_obj,
        system_prompt: str,
        user_prompt: str,
        api_key: str,
        aws_credentials: dict | None = None,
        use_tools: bool = True,
    ) -> str:
        """단일 에이전트 AI 호출을 실행하고 응답 텍스트를 반환한다.

        Args:
            provider: AI 제공사 식별자
            client_obj: 초기화된 AI 클라이언트 인스턴스
            system_prompt: 에이전트 전용 시스템 프롬프트
            user_prompt: 에이전트 전용 사용자 프롬프트
            api_key: API 키
            aws_credentials: Bedrock 임시 자격증명 (선택)
        Returns:
            AI 응답 텍스트
        """
        import anthropic as _anthropic
        from ai.tool_executor import execute_tool
        from ai.claude_client import _TOOLS as CLAUDE_TOOLS

        if provider == "claude":
            messages = [{"role": "user", "content": user_prompt}]
            create_kwargs = {
                "model": "claude-sonnet-4-6",
                "max_tokens": 4096,
                "system": system_prompt,
            }
            if repo is not None and use_tools:
                create_kwargs["tools"] = CLAUDE_TOOLS

            raw = ""
            for turn in range(10):
                response = client_obj.client.messages.create(**create_kwargs, messages=messages)
                if response.stop_reason == "end_turn":
                    raw = response.content[0].text.strip()
                    break
                if response.stop_reason == "tool_use":
                    messages.append({"role": "assistant", "content": response.content})
                    tool_results = []
                    for block in response.content:
                        if block.type != "tool_use":
                            continue
                        result = execute_tool(block.name, block.input)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": str(result),
                        })
                    messages.append({"role": "user", "content": tool_results})
            return raw

        elif provider == "groq":
            # Groq는 기존 analyze() 호출 방식을 재사용하되 프롬프트만 교체
            from groq import Groq
            from ai.groq_client import _TOOLS as GROQ_TOOLS
            groq_client = Groq(api_key=api_key)
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
            create_kwargs: dict = {
                "model": "llama-3.3-70b-versatile",
                "messages": messages,
                "max_tokens": 4096,
            }
            if repo is not None and use_tools:
                create_kwargs["tools"] = GROQ_TOOLS
                create_kwargs["tool_choice"] = "auto"

            raw = ""
            for turn in range(10):
                response = groq_client.chat.completions.create(**create_kwargs)
                choice = response.choices[0]
                if choice.finish_reason == "stop":
                    raw = choice.message.content or ""
                    break
                if choice.finish_reason == "tool_calls" and choice.message.tool_calls:
                    messages.append({"role": "assistant", "content": None, "tool_calls": [
                        {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                        for tc in choice.message.tool_calls
                    ]})
                    for tc in choice.message.tool_calls:
                        import json as _json
                        args = _json.loads(tc.function.arguments)
                        result = execute_tool(tc.function.name, args)
                        messages.append({"role": "tool", "tool_call_id": tc.id, "content": str(result)})
            return raw

        else:
            # Bedrock: 기존 analyze() 로직 재사용
            return client_obj._call_with_system(system_prompt, user_prompt)
