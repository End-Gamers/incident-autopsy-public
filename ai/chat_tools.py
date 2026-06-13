"""채팅 전용 Tool 정의 및 실행기.

채팅 AI가 호출할 수 있는 Tool(search_loki, search_incidents, lookup_employee)의
스펙 정의와 동기/비동기 실행 함수를 제공한다.
"""
from __future__ import annotations

import json
import logging
import os
import time

import httpx

from ai.tool_executor import execute_tool as _execute_ref_tool

logger = logging.getLogger(__name__)

LOKI_URL = os.getenv("LOKI_URL", "http://localhost:3100")
_LOKI_JOB = "banking-app"

# ── Tool 스펙 — Anthropic 형식 (Claude 직접 API / Bedrock invoke_model_*) ─────

CHAT_TOOLS_CLAUDE = [
    {
        "name": "search_loki",
        "description": (
            "식별자(GUID, 직원ID, 고객번호)로 Loki 로그를 검색합니다. "
            "직원ID는 X로 시작하는 형식(예: X026091)이며 로그에 [X026091] 형태로 포함됩니다. "
            "고객번호도 동일하게 검색 가능합니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "identifier": {
                    "type": "string",
                    "description": "검색할 식별자 (GUID, 직원ID X026091, 고객번호 등)",
                },
                "hours": {
                    "type": "integer",
                    "description": "조회 시간 범위(시간 단위). 기본값 12",
                },
            },
            "required": ["identifier"],
        },
    },
    {
        "name": "search_incidents",
        "description": (
            "자연어 키워드로 과거 장애 조치 이력을 검색합니다. "
            "예: '결제 오류', '타임아웃', 'DB 연결 실패'"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "검색 키워드 또는 자연어 쿼리",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "lookup_employee",
        "description": "직원 ID로 이름, 부서, 역할 정보를 조회합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "employee_id": {
                    "type": "string",
                    "description": "직원 ID (예: X026001)",
                },
            },
            "required": ["employee_id"],
        },
    },
]

# ── Tool 스펙 — OpenAI Function Calling 형식 (Groq) ────────────────────────────

CHAT_TOOLS_GROQ = [
    {
        "type": "function",
        "function": {
            "name": "search_loki",
            "description": (
                "식별자(GUID, 직원ID, 고객번호)로 Loki 로그를 검색합니다. "
                "직원ID는 X로 시작하는 형식(예: X026091)입니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "identifier": {
                        "type": "string",
                        "description": "검색할 식별자",
                    },
                    "hours": {
                        "type": "integer",
                        "description": "조회 시간 범위(시간 단위). 기본값 12",
                    },
                },
                "required": ["identifier"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_incidents",
            "description": "자연어 키워드로 과거 장애 조치 이력을 검색합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "검색 키워드 또는 자연어 쿼리",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_employee",
            "description": "직원 ID로 이름, 부서, 역할 정보를 조회합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "employee_id": {
                        "type": "string",
                        "description": "직원 ID (예: X026001)",
                    },
                },
                "required": ["employee_id"],
            },
        },
    },
]


# ── Tool 구현 ──────────────────────────────────────────────────────────────────

def _search_loki_sync(identifier: str, hours: int = 12) -> str:
    """동기 httpx로 Loki 로그를 검색하고 결과 텍스트를 반환한다.

    Args:
        identifier: 검색할 식별자 (GUID, 직원ID, 고객번호)
        hours: 조회 시간 범위
    Returns:
        로그 라인 목록 텍스트 또는 오류 메시지
    """
    now_ns = int(time.time() * 1e9)
    start_ns = int((time.time() - hours * 3600) * 1e9)
    params = {
        "query": f'{{job="{_LOKI_JOB}"}} |= "{identifier}"',
        "start": str(start_ns),
        "end": str(now_ns),
        "limit": 100,
        "direction": "forward",
    }
    logger.info("[ChatTools] Loki 조회: identifier=%s hours=%d url=%s",
                identifier, hours, LOKI_URL)
    try:
        resp = httpx.get(
            f"{LOKI_URL}/loki/api/v1/query_range",
            params=params,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
    except httpx.ConnectError:
        return f"Loki 서버({LOKI_URL})에 연결할 수 없습니다."
    except Exception as exc:
        return f"Loki 조회 오류: {exc}"

    entries: list[tuple[int, str]] = []
    for stream in data.get("data", {}).get("result", []):
        for ns_str, line in stream.get("values", []):
            entries.append((int(ns_str), line))
    entries.sort(key=lambda x: x[0])
    lines = [text for _, text in entries]

    if not lines:
        return f"'{identifier}'에 해당하는 로그를 찾을 수 없습니다. (조회 범위: {hours}시간)"
    preview = lines[:50]
    suffix = f"\n... (총 {len(lines)}줄 중 50줄 표시)" if len(lines) > 50 else ""
    return f"로그 {len(lines)}줄 조회됨:\n" + "\n".join(preview) + suffix


async def _search_loki_async(identifier: str, hours: int = 12) -> str:
    """비동기 httpx로 Loki 로그를 검색하고 결과 텍스트를 반환한다.

    Args:
        identifier: 검색할 식별자 (GUID, 직원ID, 고객번호)
        hours: 조회 시간 범위
    Returns:
        로그 라인 목록 텍스트 또는 오류 메시지
    """
    now_ns = int(time.time() * 1e9)
    start_ns = int((time.time() - hours * 3600) * 1e9)
    params = {
        "query": f'{{job="{_LOKI_JOB}"}} |= "{identifier}"',
        "start": str(start_ns),
        "end": str(now_ns),
        "limit": 100,
        "direction": "forward",
    }
    logger.info("[ChatTools] Loki 조회: identifier=%s hours=%d url=%s",
                identifier, hours, LOKI_URL)
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                f"{LOKI_URL}/loki/api/v1/query_range", params=params
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.ConnectError:
        return f"Loki 서버({LOKI_URL})에 연결할 수 없습니다."
    except Exception as exc:
        return f"Loki 조회 오류: {exc}"

    entries: list[tuple[int, str]] = []
    for stream in data.get("data", {}).get("result", []):
        for ns_str, line in stream.get("values", []):
            entries.append((int(ns_str), line))
    entries.sort(key=lambda x: x[0])
    lines = [text for _, text in entries]

    if not lines:
        return f"'{identifier}'에 해당하는 로그를 찾을 수 없습니다. (조회 범위: {hours}시간)"
    preview = lines[:50]
    suffix = f"\n... (총 {len(lines)}줄 중 50줄 표시)" if len(lines) > 50 else ""
    return f"로그 {len(lines)}줄 조회됨:\n" + "\n".join(preview) + suffix


def _search_incidents_sync(query: str) -> str:
    """과거 장애 이력을 자연어 키워드로 검색하고 결과 텍스트를 반환한다.

    Args:
        query: 검색 키워드 또는 자연어 쿼리
    Returns:
        유사 이력 목록 텍스트 또는 오류 메시지
    """
    try:
        from services.rag_service import search_similar_incidents
        query_analysis = {
            "title": query,
            "cause": query,
            "impact": "",
            "affected_components": [],
        }
        results = search_similar_incidents(query_analysis)
        if not results:
            return f"'{query}'에 해당하는 유사 이력을 찾을 수 없습니다."
        lines = []
        for r in results:
            lines.append(
                f"[{r.get('severity', 'UNKNOWN')}] {r.get('title', '')}"
                f" (유사도: {r.get('similarity_pct', 0)}%)\n"
                f"  원인: {r.get('cause', '')}\n"
                f"  조치: {r.get('resolution', '')}\n"
                f"  일시: {r.get('resolved_at', '')}"
            )
        return "\n\n".join(lines)
    except Exception as exc:
        return f"이력 검색 오류: {exc}"


# ── 실행기 ─────────────────────────────────────────────────────────────────────

def execute_chat_tool_sync(name: str, input_data: dict) -> str:
    """채팅 Tool을 동기로 실행하고 결과 문자열을 반환한다. Groq/Bedrock 스레드에서 사용.

    Args:
        name: Tool 이름 (search_loki / search_incidents / lookup_employee)
        input_data: Tool 입력 파라미터 딕셔너리
    Returns:
        Tool 실행 결과 문자열
    """
    try:
        if name == "search_loki":
            return _search_loki_sync(
                input_data.get("identifier", ""),
                int(input_data.get("hours", 12)),
            )
        if name == "search_incidents":
            return _search_incidents_sync(input_data.get("query", ""))
        if name == "lookup_employee":
            result = _execute_ref_tool("lookup_employee", input_data)
            return json.dumps(result, ensure_ascii=False)
        return f"알 수 없는 Tool: {name}"
    except Exception as exc:
        logger.error("[ChatTools sync] %s 오류: %s", name, exc)
        return f"Tool 실행 오류: {exc}"


async def execute_chat_tool_async(name: str, input_data: dict) -> str:
    """채팅 Tool을 비동기로 실행하고 결과 문자열을 반환한다. Claude async 경로에서 사용.

    Args:
        name: Tool 이름 (search_loki / search_incidents / lookup_employee)
        input_data: Tool 입력 파라미터 딕셔너리
    Returns:
        Tool 실행 결과 문자열
    """
    try:
        if name == "search_loki":
            return await _search_loki_async(
                input_data.get("identifier", ""),
                int(input_data.get("hours", 12)),
            )
        if name == "search_incidents":
            return _search_incidents_sync(input_data.get("query", ""))
        if name == "lookup_employee":
            result = _execute_ref_tool("lookup_employee", input_data)
            return json.dumps(result, ensure_ascii=False)
        return f"알 수 없는 Tool: {name}"
    except Exception as exc:
        logger.error("[ChatTools async] %s 오류: %s", name, exc)
        return f"Tool 실행 오류: {exc}"
