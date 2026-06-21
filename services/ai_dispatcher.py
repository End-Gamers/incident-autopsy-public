import logging
import time
from collections.abc import Generator

from ai.base import extract_json
from ai.bedrock_client import BedrockClient
from ai.claude_client import ClaudeClient
from ai.groq_client import GroqClient
from ai.prompts import (
    TRIAGE_SYSTEM_PROMPT, RCA_REPORT_SYSTEM_PROMPT,
    build_executive_summary_prompt, build_triage_prompt, build_rca_report_prompt,
)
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

    def dispatch_fill_report_stream(
        self, provider: str, template_text: str, analysis_result: dict,
        api_key: str, synthesis: dict | None = None, type_id: str = "",
        similar_report: dict | None = None, aws_credentials: dict | None = None,
    ) -> Generator[tuple[str, str], None, None]:
        """보고서 양식 채우기를 스트리밍으로 실행하고 (type, text) 튜플을 yield한다.

        Args:
            provider: AI 제공사 식별자 (claude/groq/bedrock)
            template_text: 보고서 양식 텍스트
            analysis_result: 로그 분석 결과 딕셔너리
            api_key: 해당 제공사의 API 키
            synthesis: 종합 분석 딕셔너리 (선택)
            type_id: 보고서 타입 UUID (선택)
            similar_report: 유사 완료 보고서 정보 (선택)
            aws_credentials: Bedrock MFA 임시 자격증명 (선택)
        Yields:
            ("chunk", text) — 스트리밍 토큰 조각
            ("done", full_text) — 최종 완성 텍스트
        """
        from ai.utils import build_fill_report_prompt

        # evidence 등 리스트 필드를 문자열로 변환 (build_fill_report_prompt 호환)
        safe_ar = {}
        for k, v in analysis_result.items():
            if isinstance(v, list):
                safe_ar[k] = "\n".join(str(i) for i in v) if v else ""
            else:
                safe_ar[k] = v

        prompt = build_fill_report_prompt(template_text, safe_ar, synthesis, type_id, similar_report)

        if provider == "claude":
            client_obj = ClaudeClient(api_key)
            raw = ""
            with client_obj.client.messages.stream(
                model="claude-sonnet-4-6",
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
            ) as stream:
                for chunk in stream.text_stream:
                    raw += chunk
                    yield ("chunk", chunk)
            yield ("done", raw.strip())

        elif provider == "groq":
            from groq import Groq
            groq_client = Groq(api_key=api_key)
            raw = ""
            stream = groq_client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                stream=True,
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content or ""
                if delta:
                    raw += delta
                    yield ("chunk", delta)
            yield ("done", raw.strip())

        elif provider == "bedrock":
            if aws_credentials:
                client_obj = BedrockClient(
                    api_key,
                    secret=aws_credentials.get("secret_access_key"),
                    token=aws_credentials.get("session_token"),
                )
            else:
                client_obj = BedrockClient(api_key)
            result = client_obj.fill_report(template_text, analysis_result, synthesis, type_id, similar_report)
            yield ("done", result)

        else:
            raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

    def dispatch_executive_summary(
        self,
        provider: str,
        analysis_result: dict,
        api_key: str,
        aws_credentials: dict | None = None,
    ) -> dict:
        """AI 제공사에 비개발자 일반 직원용 요약 생성 요청을 전달하고 결과를 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/groq/bedrock)
            analysis_result: 로그 분석 결과 딕셔너리
            api_key: 해당 제공사의 API 키
            aws_credentials: Bedrock MFA 임시 자격증명 딕셔너리 (선택)
        Returns:
            요약 딕셔너리 (situation, impact, actions, prevention)
        """
        if provider == "bedrock":
            client = BedrockClient(
                api_key,
                secret=aws_credentials.get("secret_access_key") if aws_credentials else None,
                token=aws_credentials.get("session_token") if aws_credentials else None,
            )
        elif provider in ("claude", "groq"):
            clients = {"claude": ClaudeClient, "groq": GroqClient}
            client = clients[provider](api_key)
        else:
            raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

        prompt = build_executive_summary_prompt(analysis_result)
        raw = client.summarize(prompt)
        return extract_json(raw)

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

        def _run_agent_streaming(agent_name, system_prompt, user_prompt, use_tools):
            """에이전트를 스트리밍으로 실행하고 (chunk|done, text) 튜플을 yield한다."""
            yield from self._stream_agent(
                provider=provider,
                client_obj=client_obj,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                api_key=api_key,
                aws_credentials=aws_credentials,
                use_tools=use_tools,
            )

        # ── Agent 1: Triage ───────────────────────────────────────────────────
        yield {"agent": "triage", "status": "running", "result": {}}

        include_hint = provider == "groq"
        _t0 = time.monotonic()
        triage_raw = ""
        for event_type, text in _run_agent_streaming(
            "triage", TRIAGE_SYSTEM_PROMPT, build_triage_prompt(log_content, include_hint), use_tools=True
        ):
            if event_type == "chunk":
                triage_raw += text
                yield {"agent": "triage", "status": "streaming", "chunk": text}
            else:
                triage_raw = text
        triage_elapsed = round((time.monotonic() - _t0) * 1000)
        triage_result = extract_json(triage_raw)
        logger.info("[MultiAgent] Triage 완료: severity=%s elapsed=%dms", triage_result.get("severity"), triage_elapsed)
        yield {"agent": "triage", "status": "done", "result": triage_result, "elapsed_ms": triage_elapsed}

        # ── Agent 2: RCA + Report 통합 (API 호출 1회로 RCA·Report 동시 처리) ──────
        yield {"agent": "rca", "status": "running", "result": {}}

        _t0 = time.monotonic()
        rca_report_raw = ""
        for event_type, text in _run_agent_streaming(
            "rca_report", RCA_REPORT_SYSTEM_PROMPT,
            build_rca_report_prompt(triage_result), use_tools=False
        ):
            if event_type == "chunk":
                rca_report_raw += text
                yield {"agent": "rca", "status": "streaming", "chunk": text}
            else:
                rca_report_raw = text
        elapsed = round((time.monotonic() - _t0) * 1000)
        rca_report_result = extract_json(rca_report_raw)
        logger.info("[MultiAgent] RCA+Report 완료: elapsed=%dms", elapsed)

        # 프론트엔드 호환: rca done → report done 순서로 동일 결과 yield
        yield {"agent": "rca", "status": "done", "result": rca_report_result, "elapsed_ms": elapsed}
        yield {"agent": "report", "status": "done", "result": rca_report_result, "elapsed_ms": 0}

    def _stream_agent(
        self,
        provider: str,
        client_obj,
        system_prompt: str,
        user_prompt: str,
        api_key: str,
        aws_credentials: dict | None = None,
        use_tools: bool = True,
    ) -> Generator[tuple[str, str], None, None]:
        """단일 에이전트 AI 호출을 스트리밍으로 실행하고 (type, text) 튜플을 yield한다.

        Args:
            provider: AI 제공사 식별자
            client_obj: 초기화된 AI 클라이언트 인스턴스
            system_prompt: 에이전트 전용 시스템 프롬프트
            user_prompt: 에이전트 전용 사용자 프롬프트
            api_key: API 키
            aws_credentials: Bedrock 임시 자격증명 (선택)
            use_tools: Tool Use 활성화 여부
        Yields:
            ("chunk", text) — 스트리밍 토큰 조각
            ("done", full_text) — 최종 완성 텍스트 (tool_use 루프 포함)
        """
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
            for turn in range(4):
                # tool_use 이후 턴은 스트리밍하지 않고 일반 호출
                if turn == 0:
                    with client_obj.client.messages.stream(**create_kwargs, messages=messages) as stream:
                        for chunk in stream.text_stream:
                            raw += chunk
                            yield ("chunk", chunk)
                        final = stream.get_final_message()
                    stop_reason = final.stop_reason
                    content = final.content
                else:
                    resp = client_obj.client.messages.create(**create_kwargs, messages=messages)
                    stop_reason = resp.stop_reason
                    content = resp.content

                if stop_reason == "end_turn":
                    text_blocks = [b.text for b in content if hasattr(b, "text")]
                    raw = text_blocks[0].strip() if text_blocks else raw.strip()
                    break
                if stop_reason == "tool_use":
                    messages.append({"role": "assistant", "content": content})
                    tool_results = []
                    for block in content:
                        if not hasattr(block, "type") or block.type != "tool_use":
                            continue
                        result = execute_tool(block.name, block.input)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": str(result),
                        })
                    messages.append({"role": "user", "content": tool_results})
                    raw = ""  # tool 이후 새로 생성
            yield ("done", raw)

        elif provider == "groq":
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
            for turn in range(4):
                if turn == 0 and not (repo is not None and use_tools):
                    # tool 없을 때만 스트리밍
                    stream_kwargs = {**create_kwargs, "stream": True}
                    stream = groq_client.chat.completions.create(**stream_kwargs)
                    for chunk in stream:
                        delta = chunk.choices[0].delta.content or ""
                        if delta:
                            raw += delta
                            yield ("chunk", delta)
                    yield ("done", raw.strip())
                    return
                else:
                    response = groq_client.chat.completions.create(**create_kwargs)
                    choice = response.choices[0]
                    if choice.finish_reason == "stop":
                        raw = choice.message.content or ""
                        break
                    if choice.finish_reason == "tool_calls" and choice.message.tool_calls:
                        import json as _json
                        messages.append({"role": "assistant", "content": None, "tool_calls": [
                            {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                            for tc in choice.message.tool_calls
                        ]})
                        for tc in choice.message.tool_calls:
                            args = _json.loads(tc.function.arguments)
                            result = execute_tool(tc.function.name, args)
                            messages.append({"role": "tool", "tool_call_id": tc.id, "content": str(result)})
            yield ("done", raw.strip())

        else:
            # Bedrock: converse_stream 지원 (IAM 경로) / 네이티브 키는 비스트리밍 폴백
            yield from client_obj.stream_with_system(system_prompt, user_prompt, use_tools=use_tools)
