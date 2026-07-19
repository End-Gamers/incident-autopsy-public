"""채팅 SSE 스트리밍 라우터.

AI 제공사(Claude/Groq/Bedrock)와 대화하는 채팅 스트리밍 엔드포인트를 제공한다.
Phase 2: search_loki / search_incidents / lookup_employee Tool Use 지원.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from typing import AsyncGenerator


def _make_guid_options_event(transactions: list[dict]) -> str:
    """_parse_transaction_lines 결과를 guid_options SSE 이벤트 문자열로 변환한다.

    Args:
        transactions: chat_tools._parse_transaction_lines 반환값
    Returns:
        guid_options SSE 이벤트 문자열
    """
    options = [
        {
            "guid": t["guid"],
            "time": t["timestamp"].split()[1][:8] if " " in t["timestamp"] else t["timestamp"][:8],
            "domain": t.get("domain_code", ""),
            "tran_cd": t.get("tran_cd", ""),
            "tran_name": t.get("tran_name", ""),
            "result": t["result"],
            "status": t["status_code"],
        }
        for t in transactions
    ]
    return f"data: {json.dumps({'guid_options': options}, ensure_ascii=False)}\n\n"


def _make_incident_options_event(incidents: list[dict]) -> str:
    """search_similar_incidents 결과를 incident_options SSE 이벤트 문자열로 변환한다.

    Args:
        incidents: services.rag_service.search_similar_incidents 반환값
    Returns:
        incident_options SSE 이벤트 문자열
    """
    options = [
        {
            "title": i.get("title", ""),
            "severity": i.get("severity", ""),
            "similarity_pct": i.get("similarity_pct", 0),
            "resolved_at": i.get("resolved_at", ""),
            "guide_links": i.get("guide_links", []),
        }
        for i in incidents
    ]
    return f"data: {json.dumps({'incident_options': options}, ensure_ascii=False)}\n\n"

from fastapi import APIRouter, Cookie, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ai.chat_tools import (
    CHAT_TOOLS_CLAUDE,
    CHAT_TOOLS_GROQ,
    execute_chat_tool_async,
    execute_chat_tool_sync,
)
from db.sqlite_repo import SQLiteRepo
from services.aws_credentials_service import AwsCredentialsService
from services.settings_service import SettingsService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])
_aws_cred_service = AwsCredentialsService()

# 장애 분석 전문 어시스턴트 시스템 프롬프트
_SYSTEM_PROMPT = (
    "당신은 금융 뱅킹 시스템 장애 분석 전문 어시스턴트입니다.\n"
    "로그 분석, 장애 원인 파악, 영향도 분석, 조치 방안 제시에 특화되어 있습니다.\n"
    "한국어로 친절하고 명확하게 답변해 주세요.\n\n"
    "## 로그 구조\n"
    "실제 로그 라인에는 다음 정보가 포함되어 있습니다:\n"
    "- 도메인 코드: [CO01](코어뱅킹), [PK01](정산시스템), [CN01](고객알림서비스) — lookup_domain 도구로 조회\n"
    "- 직원ID: [X026001] 등 X로 시작하는 7자리 — lookup_employee 도구로 조회\n\n"
    "- 거래코드: [ACCT010001], [SETL010002], [NOTI010001] 등 10자리 코드 — lookup_transaction_code 도구로 조회\n"
    "## 사용 가능한 도구\n"
    "- search_loki: GUID·직원ID·고객번호로 Loki 로그 검색\n"
    "- search_transactions: 직원ID·고객번호로 ##TRANSACTION## 거래결과만 추출\n"
    "- search_incidents: 자연어로 과거 유사 장애 이력 검색\n"
    "- lookup_employee: 직원ID → 이름·부서·역할\n"
    "- lookup_domain: 도메인코드 → 시스템명·담당팀·담당자\n"
    "- lookup_transaction_code: 거래코드 → 거래명·엔드포인트·담당자\n\n"
    "## 답변 방식\n"
    "- 도구 조회 결과는 핵심 정보(이름·담당팀·연락처)만 간략히 전달하세요.\n"
    "- 사용자가 더 알고 싶어할 때만 상세 내용을 추가 안내하세요.\n"
    "- 모든 필드를 한꺼번에 나열하지 마세요."
)

_TOOL_LABEL = {
    "search_loki": "Loki 로그 검색",
    "search_transactions": "거래결과 조회",
    "search_incidents": "과거 이력 검색",
    "lookup_employee": "직원 정보 조회",
    "lookup_domain": "도메인 정보 조회",
    "lookup_transaction_code": "거래코드 조회",
}


class ChatMessage(BaseModel):
    """채팅 메시지 모델"""
    role: str      # user | assistant
    content: str


class ChatRequest(BaseModel):
    """채팅 API 요청 바디"""
    messages: list[ChatMessage]
    ai_provider: str


def _sync_to_async_gen(sync_gen_func, *args) -> AsyncGenerator[str, None]:
    """동기 제너레이터 함수를 별도 스레드에서 실행하여 비동기 SSE 스트림으로 변환한다.

    Args:
        sync_gen_func: 동기 제너레이터 함수
        *args: 제너레이터 함수에 전달할 인자
    Returns:
        비동기 SSE 청크 제너레이터
    """
    async def _wrapper():
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def _run():
            try:
                for item in sync_gen_func(*args):
                    loop.call_soon_threadsafe(queue.put_nowait, item)
            except Exception as exc:
                err = json.dumps({"error": str(exc)}, ensure_ascii=False)
                loop.call_soon_threadsafe(queue.put_nowait, f"data: {err}\n\n")
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        threading.Thread(target=_run, daemon=True).start()

        while True:
            item = await queue.get()
            if item is None:
                break
            yield item

    return _wrapper()


# ── Claude — 비동기 스트리밍 + Tool Use 루프 ────────────────────────────────────

async def _stream_claude(messages: list[dict], api_key: str) -> AsyncGenerator[str, None]:
    """Claude AsyncAnthropic API로 채팅을 스트리밍하며 Tool Use 루프를 처리한다.

    Args:
        messages: 대화 이력 리스트 ({"role": "user"|"assistant", "content": str})
        api_key: Anthropic API 키
    Yields:
        SSE 청크 ({"text":...} / {"tool_call":...} / [DONE])
    """
    import anthropic
    client = anthropic.AsyncAnthropic(api_key=api_key)

    for _ in range(10):
        async with client.messages.stream(
            model="claude-sonnet-4-6",
            max_tokens=4096,
            system=_SYSTEM_PROMPT,
            tools=CHAT_TOOLS_CLAUDE,
            messages=messages,
        ) as stream:
            async for text in stream.text_stream:
                yield f"data: {json.dumps({'text': text}, ensure_ascii=False)}\n\n"
            msg = await stream.get_final_message()

        if msg.stop_reason == "end_turn":
            break

        if msg.stop_reason == "tool_use":
            # assistant 메시지를 대화에 추가 (content는 SDK 객체 → dict 변환)
            assistant_content = [
                ({"type": "text", "text": b.text} if b.type == "text"
                 else {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
                for b in msg.content
            ]
            messages.append({"role": "assistant", "content": assistant_content})

            tool_results = []
            for block in msg.content:
                if block.type != "tool_use":
                    continue
                label = _TOOL_LABEL.get(block.name, block.name)
                yield f"data: {json.dumps({'tool_call': block.name, 'label': label}, ensure_ascii=False)}\n\n"
                result, extra_items = await execute_chat_tool_async(block.name, block.input)
                logger.debug("[Chat Claude] tool=%s result_len=%d", block.name, len(result))
                if extra_items:
                    if block.name == "search_transactions":
                        yield _make_guid_options_event(extra_items)
                    elif block.name == "search_incidents":
                        yield _make_incident_options_event(extra_items)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result,
                })
            messages.append({"role": "user", "content": tool_results})

    yield "data: [DONE]\n\n"


# ── Groq — 동기 스트리밍 + Tool Call 파싱 ──────────────────────────────────────

def _sync_groq_stream(messages: list[dict], api_key: str):
    """Groq API로 채팅을 스트리밍하며 Tool Call 루프를 처리한다. (스레드에서 실행)

    Args:
        messages: 대화 이력 리스트
        api_key: Groq API 키
    Yields:
        SSE 청크
    """
    from groq import Groq
    client = Groq(api_key=api_key)
    full_msgs = [{"role": "system", "content": _SYSTEM_PROMPT}, *messages]

    for _ in range(10):
        stream = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=full_msgs,
            tools=CHAT_TOOLS_GROQ,
            stream=True,
        )

        finish_reason = None
        tool_calls_map: dict[int, dict] = {}

        for chunk in stream:
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            if choice.finish_reason:
                finish_reason = choice.finish_reason
            delta = choice.delta

            if delta.content:
                yield f"data: {json.dumps({'text': delta.content}, ensure_ascii=False)}\n\n"

            if delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in tool_calls_map:
                        tool_calls_map[idx] = {"id": "", "name": "", "arguments": ""}
                    if tc.id:
                        tool_calls_map[idx]["id"] = tc.id
                    if tc.function:
                        if tc.function.name:
                            name = tc.function.name
                            tool_calls_map[idx]["name"] = name
                            label = _TOOL_LABEL.get(name, name)
                            yield f"data: {json.dumps({'tool_call': name, 'label': label}, ensure_ascii=False)}\n\n"
                        if tc.function.arguments:
                            tool_calls_map[idx]["arguments"] += tc.function.arguments

        if finish_reason == "stop":
            break

        if finish_reason == "tool_calls" and tool_calls_map:
            # assistant 메시지 구성 (tool_calls 리스트 포함)
            sorted_tcs = [tool_calls_map[k] for k in sorted(tool_calls_map)]
            full_msgs.append({
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                    for tc in sorted_tcs
                ],
            })
            for tc in sorted_tcs:
                try:
                    tool_input = json.loads(tc["arguments"]) if tc["arguments"] else {}
                except json.JSONDecodeError:
                    tool_input = {}
                result, extra_items = execute_chat_tool_sync(tc["name"], tool_input)
                logger.debug("[Chat Groq] tool=%s result_len=%d", tc["name"], len(result))
                if extra_items:
                    if tc["name"] == "search_transactions":
                        yield _make_guid_options_event(extra_items)
                    elif tc["name"] == "search_incidents":
                        yield _make_incident_options_event(extra_items)
                full_msgs.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": result,
                })

    yield "data: [DONE]\n\n"


# ── Bedrock — 동기 스트리밍 + Tool Use 이벤트 파싱 ─────────────────────────────

def _iter_native_events(response):
    """ABSK httpx 스트리밍 응답의 Amazon EventStream 이진 프레임을 파싱한다.

    각 프레임의 payload를 base64 디코딩하여 boto3의 event["chunk"]["bytes"]와
    동일한 형식의 bytes를 생성한다.

    Args:
        response: httpx.stream() 컨텍스트 내의 응답 객체
    Yields:
        Bedrock 스트리밍 이벤트 JSON bytes
    """
    import base64
    import struct

    buffer = b""
    for data in response.iter_bytes():
        buffer += data
        while True:
            if len(buffer) < 12:
                break
            total_len = struct.unpack_from(">I", buffer, 0)[0]
            if len(buffer) < total_len:
                break
            frame = buffer[:total_len]
            buffer = buffer[total_len:]
            header_len = struct.unpack_from(">I", frame, 4)[0]
            payload_start = 12 + header_len
            payload_end = total_len - 4
            if payload_start >= payload_end:
                continue
            payload = frame[payload_start:payload_end]
            try:
                envelope = json.loads(payload)
                raw_bytes = base64.b64decode(envelope.get("bytes", ""))
                if raw_bytes:
                    yield raw_bytes
            except Exception:
                continue


def _yield_bedrock_events(raw_iter):
    """Bedrock 스트리밍 이벤트 bytes 이터레이터를 처리하는 공통 파서.

    IAM(boto3)과 ABSK(httpx) 양쪽에서 동일하게 사용한다.
    SSE 청크를 yield하고, 완료 시 (stop_reason, assistant_content)를 반환한다.

    Args:
        raw_iter: Bedrock 스트리밍 이벤트 JSON bytes 이터레이터
    Yields:
        SSE 청크 문자열
    Returns:
        (stop_reason, assistant_content) 튜플
    """
    stop_reason = "end_turn"
    tool_blocks: dict[int, dict] = {}
    block_types: dict[int, str] = {}
    assistant_content: list[dict] = []
    text_buffer: dict[int, str] = {}

    for raw in raw_iter:
        chunk = json.loads(raw)
        t = chunk.get("type", "")

        if t == "content_block_start":
            idx = chunk.get("index", 0)
            cb = chunk.get("content_block", {})
            cb_type = cb.get("type", "")
            block_types[idx] = cb_type
            if cb_type == "tool_use":
                name = cb.get("name", "")
                label = _TOOL_LABEL.get(name, name)
                tool_blocks[idx] = {"id": cb.get("id", ""), "name": name, "input_json": ""}
                yield f"data: {json.dumps({'tool_call': name, 'label': label}, ensure_ascii=False)}\n\n"
            elif cb_type == "text":
                text_buffer[idx] = ""

        elif t == "content_block_delta":
            idx = chunk.get("index", 0)
            delta = chunk.get("delta", {})
            dtype = delta.get("type", "")
            if dtype == "text_delta":
                text = delta.get("text", "")
                if text:
                    text_buffer[idx] = text_buffer.get(idx, "") + text
                    yield f"data: {json.dumps({'text': text}, ensure_ascii=False)}\n\n"
            elif dtype == "input_json_delta":
                if idx in tool_blocks:
                    tool_blocks[idx]["input_json"] += delta.get("partial_json", "")

        elif t == "content_block_stop":
            idx = chunk.get("index", 0)
            bt = block_types.get(idx, "")
            if bt == "tool_use" and idx in tool_blocks:
                tb = tool_blocks[idx]
                try:
                    tool_input = json.loads(tb["input_json"]) if tb["input_json"] else {}
                except json.JSONDecodeError:
                    tool_input = {}
                assistant_content.append({
                    "type": "tool_use",
                    "id": tb["id"],
                    "name": tb["name"],
                    "input": tool_input,
                })
            elif bt == "text":
                txt = text_buffer.get(idx, "")
                if txt:
                    assistant_content.append({"type": "text", "text": txt})

        elif t == "message_delta":
            stop_reason = chunk.get("delta", {}).get("stop_reason", "end_turn")

    return stop_reason, assistant_content


def _sync_bedrock_stream(messages: list[dict], api_key: str, secret: str = "", token: str | None = None):
    """Bedrock으로 채팅을 스트리밍하며 Tool Use 루프를 처리한다. (스레드에서 실행)

    BedrockClient를 통해 자격증명 방식을 분기한다.
    - ABSK... (네이티브 장기/단기 키): httpx Basic Auth + EventStream 실시간 스트리밍
    - AKIA.../ASIA... (IAM 장기/MFA 임시): boto3 invoke_model_with_response_stream 스트리밍
    이벤트 파싱은 _yield_bedrock_events()로 양쪽 경로가 공유한다.

    Args:
        messages: 대화 이력 리스트
        api_key: AWS Access Key ID 또는 Bedrock 네이티브 API 키(ABSK)
        secret: AWS Secret Access Key (IAM 모드)
        token: AWS Session Token (MFA 임시 자격증명)
    Yields:
        SSE 청크
    """
    import httpx
    from ai.bedrock_client import BedrockClient

    bc = BedrockClient(api_key, secret, token)
    model_id = "us.anthropic.claude-sonnet-4-6"
    # anthropic.claude-sonnet-5

    for _ in range(15):
        request_body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 4096,
            "system": _SYSTEM_PROMPT,
            "messages": messages,
            "tools": CHAT_TOOLS_CLAUDE,
        })

        if bc._native_api_key:
            # ABSK: httpx Basic Auth 실시간 스트리밍 → EventStream 파싱
            url = (
                f"https://bedrock-runtime.{bc._region}.amazonaws.com"
                f"/model/{model_id}/invoke-with-response-stream"
            )
            with httpx.stream("POST", url, content=request_body, headers={
                "Authorization": f"Basic {bc._native_api_key}",
                "Content-Type": "application/json",
            }, timeout=300) as resp:
                resp.raise_for_status()
                stop_reason, assistant_content = yield from _yield_bedrock_events(
                    _iter_native_events(resp)
                )
        else:
            # IAM (AKIA/ASIA/EC2 Role): boto3 SigV4 스트리밍
            response = bc.client.invoke_model_with_response_stream(
                modelId=model_id,
                body=request_body,
            )
            stop_reason, assistant_content = yield from _yield_bedrock_events(
                event["chunk"]["bytes"] for event in response["body"]
            )

        if stop_reason == "end_turn":
            break

        if stop_reason == "tool_use" and assistant_content:
            messages.append({"role": "assistant", "content": assistant_content})
            tool_results = []
            for block in assistant_content:
                if block.get("type") != "tool_use":
                    continue
                result, extra_items = execute_chat_tool_sync(block["name"], block.get("input", {}))
                logger.debug("[Chat Bedrock] tool=%s result_len=%d", block["name"], len(result))
                if extra_items:
                    if block["name"] == "search_transactions":
                        yield _make_guid_options_event(extra_items)
                    elif block["name"] == "search_incidents":
                        yield _make_incident_options_event(extra_items)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block["id"],
                    "content": result,
                })
            messages.append({"role": "user", "content": tool_results})

    yield "data: [DONE]\n\n"


# ── 엔드포인트 ─────────────────────────────────────────────────────────────────

@router.post("/stream")
async def chat_stream(body: ChatRequest, aws_cred: str = Cookie(default=None)):
    """AI와 채팅하고 SSE 스트리밍으로 응답을 반환한다.

    Args:
        body: messages(대화 이력), ai_provider(claude/groq/bedrock)
        aws_cred: Fernet 암호화된 AWS 임시 자격증명 쿠키 (Bedrock 전용)
    Returns:
        text/event-stream SSE 응답.
        각 청크: {"text":"..."} | {"tool_call":"...", "label":"..."} | [DONE]
    """
    db = SQLiteRepo()

    # Bedrock: 쿠키 자격증명 우선 복호화 (api_key 할당 전에 수행해야 access_key_id를 반영 가능)
    aws_credentials: dict | None = None
    if body.ai_provider == "bedrock" and aws_cred:
        try:
            aws_credentials = _aws_cred_service.decrypt(aws_cred)
        except Exception:
            pass

    # Bedrock은 쿠키의 access_key_id 우선, 없으면 DB/env 폴백 (incident.py와 동일 패턴)
    api_key = (
        aws_credentials["access_key_id"]
        if aws_credentials
        else SettingsService(db).get_api_key(body.ai_provider)
    )
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"{body.ai_provider} API 키가 설정되지 않았습니다.",
        )

    messages = [{"role": m.role, "content": m.content} for m in body.messages]

    if body.ai_provider == "claude":
        gen = _stream_claude(messages, api_key)
    elif body.ai_provider == "groq":
        gen = _sync_to_async_gen(_sync_groq_stream, messages, api_key)
    elif body.ai_provider == "bedrock":
        secret = (aws_credentials or {}).get("secret_access_key") or os.getenv("AWS_SECRET_ACCESS_KEY", "")
        token = (aws_credentials or {}).get("session_token") or os.getenv("AWS_SESSION_TOKEN") or None
        gen = _sync_to_async_gen(_sync_bedrock_stream, messages, api_key, secret, token)
    else:
        raise HTTPException(
            status_code=400,
            detail=f"지원하지 않는 AI 제공사입니다: {body.ai_provider}",
        )

    logger.info("[Chat] 스트리밍 시작: provider=%s messages=%d", body.ai_provider, len(messages))

    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/providers")
def get_available_providers():
    """API 키가 등록된 AI 제공사 목록을 반환한다.

    Returns:
        사용 가능한 제공사 식별자 리스트
    """
    db = SQLiteRepo()
    providers = SettingsService(db).get_available_providers()
    return {"providers": providers}
