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
    "제니퍼 AMP 로그 분석, 장애 원인 파악, 영향도 분석, 조치 방안 제시에 특화되어 있습니다.\n"
    "한국어로 친절하고 명확하게 답변해 주세요.\n\n"
    "주요 역할:\n"
    "- 장애 로그 해석 및 원인 분석\n"
    "- GUID 기반 트랜잭션 추적 (search_loki 도구로 직원ID·고객번호로 Loki 로그 검색 가능)\n"
    "- 과거 유사 장애 이력 조회 (search_incidents 도구 활용)\n"
    "- 직원 정보 조회 (lookup_employee 도구 활용)\n"
    "- 장애 보고서 작성 지원\n\n"
    "도구를 활용해 실제 데이터를 조회한 뒤 답변하세요."
)

_TOOL_LABEL = {
    "search_loki": "Loki 로그 검색",
    "search_incidents": "과거 이력 검색",
    "lookup_employee": "직원 정보 조회",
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
                result = await execute_chat_tool_async(block.name, block.input)
                logger.debug("[Chat Claude] tool=%s result_len=%d", block.name, len(result))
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
                result = execute_chat_tool_sync(tc["name"], tool_input)
                logger.debug("[Chat Groq] tool=%s result_len=%d", tc["name"], len(result))
                full_msgs.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": result,
                })

    yield "data: [DONE]\n\n"


# ── Bedrock — 동기 스트리밍 + Tool Use 이벤트 파싱 ─────────────────────────────

def _sync_bedrock_stream(messages: list[dict], api_key: str, secret: str = "", token: str | None = None):
    """Bedrock invoke_model_with_response_stream으로 채팅을 스트리밍하며
    Tool Use 이벤트를 파싱해 루프를 처리한다. (스레드에서 실행)

    Args:
        messages: 대화 이력 리스트
        api_key: AWS Access Key ID
        secret: AWS Secret Access Key
        token: AWS Session Token (MFA 임시 자격증명)
    Yields:
        SSE 청크
    """
    import boto3
    region = os.getenv("BEDROCK_REGION", os.getenv("AWS_REGION", "us-east-1"))

    client = boto3.client(
        "bedrock-runtime",
        aws_access_key_id=api_key,
        aws_secret_access_key=secret,
        aws_session_token=token,
        region_name=region,
    )

    for _ in range(10):
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 4096,
            "system": _SYSTEM_PROMPT,
            "messages": messages,
            "tools": CHAT_TOOLS_CLAUDE,   # Anthropic 형식 그대로 사용
        })

        response = client.invoke_model_with_response_stream(
            modelId="us.anthropic.claude-sonnet-4-6",
            body=body,
        )

        stop_reason = "end_turn"
        # index → {"id", "name", "input_json", "type"}
        tool_blocks: dict[int, dict] = {}
        # index → "text" | "tool_use"
        block_types: dict[int, str] = {}
        assistant_content: list[dict] = []
        text_buffer: dict[int, str] = {}

        for event in response["body"]:
            chunk = json.loads(event["chunk"]["bytes"])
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

        if stop_reason == "end_turn":
            break

        if stop_reason == "tool_use" and assistant_content:
            messages.append({"role": "assistant", "content": assistant_content})
            tool_results = []
            for block in assistant_content:
                if block.get("type") != "tool_use":
                    continue
                result = execute_chat_tool_sync(block["name"], block.get("input", {}))
                logger.debug("[Chat Bedrock] tool=%s result_len=%d", block["name"], len(result))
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
