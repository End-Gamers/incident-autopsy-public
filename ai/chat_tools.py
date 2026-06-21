"""채팅 전용 Tool 정의 및 실행기.

채팅 AI가 호출할 수 있는 Tool(search_loki, search_transactions, search_incidents, lookup_employee)의
스펙 정의와 동기/비동기 실행 함수를 제공한다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

import httpx

from ai.tool_executor import execute_tool as _execute_ref_tool
from reference_mcp.repositories.json_repo import JsonReferenceRepo

logger = logging.getLogger(__name__)

_ref_repo = JsonReferenceRepo()   # 앱 기동 시 1회 로드, O(1) 조회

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
        "name": "search_transactions",
        "description": (
            "직원ID 또는 고객번호로 Loki 로그를 검색하여 ##TRANSACTION## 마커가 있는 "
            "거래결과 라인만 추출합니다. GUID별로 거래 성공/실패 여부, 엔드포인트, "
            "HTTP 상태코드를 구조화하여 반환합니다. "
            "거래결과 목록을 파악할 때 사용하고, 특정 GUID의 상세 추적은 search_loki를 사용하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "identifier": {
                    "type": "string",
                    "description": "검색할 식별자 (직원ID X026091, 고객번호 등)",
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
    {
        "name": "lookup_domain",
        "description": (
            "로그에 등장하는 도메인 코드로 시스템명·담당팀·담당자를 조회합니다. "
            "로그 라인에서 [CO01], [PK01], [CN01] 형태의 도메인 코드를 발견하면 호출하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "domain_id": {
                    "type": "string",
                    "description": "도메인 코드 (예: CO01, PK01, CN01)",
                },
            },
            "required": ["domain_id"],
        },
    },
    {
        "name": "lookup_transaction_code",
        "description": (
            "로그에 등장하는 거래코드로 거래명·담당 시스템·엔드포인트·담당자를 조회합니다. "
            "로그 라인에서 ACCT010002, SETL010001 등 10자리 거래코드를 발견하면 호출하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "거래코드 (예: ACCT010002, CUST010001)",
                },
            },
            "required": ["code"],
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
            "name": "search_transactions",
            "description": (
                "직원ID 또는 고객번호로 Loki 로그를 검색하여 ##TRANSACTION## 마커 라인만 추출합니다. "
                "GUID별 거래 성공/실패, 엔드포인트, 상태코드를 구조화하여 반환합니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "identifier": {
                        "type": "string",
                        "description": "검색할 식별자 (직원ID, 고객번호 등)",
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
    {
        "type": "function",
        "function": {
            "name": "lookup_domain",
            "description": (
                "로그에 등장하는 도메인 코드로 시스템명·담당팀·담당자를 조회합니다. "
                "로그 라인에서 [CO01], [PK01], [CN01] 형태의 도메인 코드를 발견하면 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "domain_id": {
                        "type": "string",
                        "description": "도메인 코드 (예: CO01, PK01, CN01)",
                    },
                },
                "required": ["domain_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_transaction_code",
            "description": (
                "로그에 등장하는 거래코드로 거래명·담당 시스템·엔드포인트·담당자를 조회합니다. "
                "로그 라인에서 ACCT010002, SETL010001 등 10자리 거래코드를 발견하면 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "거래코드 (예: ACCT010002, CUST010001)",
                    },
                },
                "required": ["code"],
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
        "limit": 5000,
        "direction": "backward",  # 최신 로그부터 5000줄 수집
    }
    logger.info("[ChatTools] Loki 조회 sync: identifier=%s hours=%d url=%s",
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
    entries.sort(key=lambda x: x[0])  # 타임스탬프 오름차순 재정렬 (AI 가독성)
    lines = [text for _, text in entries]

    if not lines:
        return f"'{identifier}'에 해당하는 로그를 찾을 수 없습니다. (조회 범위: {hours}시간)"
    preview = lines[-500:]  # 가장 최근 500줄
    suffix = f"\n... (총 {len(lines)}줄 중 최근 500줄 표시)" if len(lines) > 500 else ""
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
        "limit": 5000,
        "direction": "backward",  # 최신 로그부터 5000줄 수집
    }
    logger.info("[ChatTools] Loki 조회 async: identifier=%s hours=%d url=%s",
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
    entries.sort(key=lambda x: x[0])  # 타임스탬프 오름차순 재정렬 (AI 가독성)
    lines = [text for _, text in entries]

    if not lines:
        return f"'{identifier}'에 해당하는 로그를 찾을 수 없습니다. (조회 범위: {hours}시간)"
    preview = lines[-500:]  # 가장 최근 500줄
    suffix = f"\n... (총 {len(lines)}줄 중 최근 500줄 표시)" if len(lines) > 500 else ""
    return f"로그 {len(lines)}줄 조회됨:\n" + "\n".join(preview) + suffix


# ##TRANSACTION## 마커 파싱 패턴
# 예: 2026-06-20 16:58:43.312[CO01][ERROR][{xOrgGuid}][{xGuid}][X026002][ACCT010001][logger] [##TRANSACTION##ERROR##][FAIL][status:500]
_TX_PATTERN = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+)"                         # 타임스탬프 (역추적 방지)
    r"\[([A-Za-z0-9]+)\]"                                                    # 도메인코드 (CO01 등)
    r"\[[^\]]*\]"                                                             # 로그레벨
    r"\[([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\]"  # xOrgGuid
    r"\[[^\]]*\]"                                                             # xGuid (skip)
    r"\[[^\]]*\]"                                                             # xUserId (skip)
    r"\[([^\]]+)\]"                                                           # 거래코드 (xTranCd)
    r".*?"
    r"\[##TRANSACTION##(ERROR|SUCCESS)##\]"                                   # 거래결과 마커
    r"\[([^\]]*)\]"                                                           # FAIL/SUCCESS 상세
    r"\[status:(\d+)\]",                                                      # HTTP 상태코드
    re.IGNORECASE,
)


def _parse_transaction_lines(lines: list[str]) -> list[dict]:
    """로그 라인 목록에서 ##TRANSACTION## 마커가 있는 거래결과를 파싱한다.

    Args:
        lines: 로그 라인 목록
    Returns:
        거래결과 딕셔너리 리스트 (timestamp, guid, domain_code, tran_cd, result, status_code)
    """
    results = []
    for line in lines:
        m = _TX_PATTERN.search(line)
        if not m:
            continue
        timestamp, domain_code, guid, tran_cd, result, detail, status_code = m.group(1, 2, 3, 4, 5, 6, 7)
        results.append({
            "timestamp": timestamp,
            "guid": guid,
            "domain_code": domain_code,     # 도메인코드 (CO01 등)
            "tran_cd": tran_cd,             # 거래코드 (ACCT010001 등)
            "result": result.upper(),       # ERROR | SUCCESS
            "detail": detail,               # FAIL | SUCCESS 등
            "status_code": status_code,
        })
    return results


def _search_transactions_sync(identifier: str, hours: int = 2) -> tuple[str, list[dict]]:
    """Loki에서 식별자로 로그를 검색하고 ##TRANSACTION## 거래결과 라인만 파싱하여 반환한다.

    Args:
        identifier: 검색할 식별자 (직원ID, 고객번호 등)
        hours: 조회 시간 범위
    Returns:
        (AI에 전달할 텍스트, 파싱된 거래결과 딕셔너리 리스트) 튜플.
        오류 시 빈 리스트 반환.
    """
    now_ns = int(time.time() * 1e9)
    start_ns = int((time.time() - hours * 3600) * 1e9)
    params = {
        "query": f'{{job="{_LOKI_JOB}"}} |= "{identifier}"',
        "start": str(start_ns),
        "end": str(now_ns),
        "limit": 500,
        "direction": "backward",
    }
    logger.info("[ChatTools] 거래결과 조회: identifier=%s hours=%d url=%s",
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
        return f"Loki 서버({LOKI_URL})에 연결할 수 없습니다.", []
    except Exception as exc:
        return f"Loki 조회 오류: {exc}", []

    entries: list[tuple[int, str]] = []
    for stream in data.get("data", {}).get("result", []):
        for ns_str, line in stream.get("values", []):
            entries.append((int(ns_str), line))
    entries.sort(key=lambda x: x[0])
    all_lines = [text for _, text in entries]

    if not all_lines:
        return f"'{identifier}'에 해당하는 로그를 찾을 수 없습니다. (조회 범위: {hours}시간)", []

    transactions = _parse_transaction_lines(all_lines)
    if not transactions:
        return (
            f"'{identifier}' 로그 {len(all_lines)}줄 조회됨. "
            f"##TRANSACTION## 마커 라인 없음 (조회 범위: {hours}시간)",
            [],
        )

    # 유니크 거래코드만 1회씩 조회하여 한글명 보강
    unique_codes = {t["tran_cd"] for t in transactions}
    code_names = {
        c: (_ref_repo.find_transaction_code(c) or {}).get("name", "")
        for c in unique_codes
    }
    for t in transactions:
        t["tran_name"] = code_names.get(t["tran_cd"], "")

    error_count = sum(1 for t in transactions if t["result"] == "ERROR")
    success_count = len(transactions) - error_count

    lines_out = [
        f"거래결과 {len(transactions)}건 (성공: {success_count}, 실패: {error_count})\n"
    ]
    for t in transactions:
        icon = "❌" if t["result"] == "ERROR" else "✅"
        name_suffix = f" ({t['tran_name']})" if t["tran_name"] else ""
        lines_out.append(
            f"{icon} [{t['timestamp']}] {t['result']} | "
            f"GUID: {t['guid']} | "
            f"[{t['domain_code']}] {t['tran_cd']}{name_suffix} | "
            f"status: {t['status_code']}"
        )
    return "\n".join(lines_out), transactions


async def _search_transactions_async(identifier: str, hours: int = 2) -> tuple[str, list[dict]]:
    """비동기로 Loki에서 ##TRANSACTION## 거래결과를 조회한다.

    Args:
        identifier: 검색할 식별자 (직원ID, 고객번호 등)
        hours: 조회 시간 범위
    Returns:
        (AI에 전달할 텍스트, 파싱된 거래결과 딕셔너리 리스트) 튜플.
        오류 시 빈 리스트 반환.
    """
    now_ns = int(time.time() * 1e9)
    start_ns = int((time.time() - hours * 3600) * 1e9)
    params = {
        "query": f'{{job="{_LOKI_JOB}"}} |= "{identifier}"',
        "start": str(start_ns),
        "end": str(now_ns),
        "limit": 500,
        "direction": "backward",
    }
    logger.info("[ChatTools] 거래결과 조회: identifier=%s hours=%d url=%s",
                identifier, hours, LOKI_URL)
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                f"{LOKI_URL}/loki/api/v1/query_range", params=params
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.ConnectError:
        return f"Loki 서버({LOKI_URL})에 연결할 수 없습니다.", []
    except Exception as exc:
        return f"Loki 조회 오류: {exc}", []

    entries: list[tuple[int, str]] = []
    for stream in data.get("data", {}).get("result", []):
        for ns_str, line in stream.get("values", []):
            entries.append((int(ns_str), line))
    entries.sort(key=lambda x: x[0])
    all_lines = [text for _, text in entries]

    if not all_lines:
        return f"'{identifier}'에 해당하는 로그를 찾을 수 없습니다. (조회 범위: {hours}시간)", []

    transactions = _parse_transaction_lines(all_lines)
    if not transactions:
        return (
            f"'{identifier}' 로그 {len(all_lines)}줄 조회됨. "
            f"##TRANSACTION## 마커 라인 없음 (조회 범위: {hours}시간)",
            [],
        )

    # 유니크 거래코드만 1회씩 조회하여 한글명 보강
    unique_codes = {t["tran_cd"] for t in transactions}
    code_names = {
        c: (_ref_repo.find_transaction_code(c) or {}).get("name", "")
        for c in unique_codes
    }
    for t in transactions:
        t["tran_name"] = code_names.get(t["tran_cd"], "")

    error_count = sum(1 for t in transactions if t["result"] == "ERROR")
    success_count = len(transactions) - error_count

    lines_out = [
        f"거래결과 {len(transactions)}건 (성공: {success_count}, 실패: {error_count})\n"
    ]
    for t in transactions:
        icon = "❌" if t["result"] == "ERROR" else "✅"
        name_suffix = f" ({t['tran_name']})" if t["tran_name"] else ""
        lines_out.append(
            f"{icon} [{t['timestamp']}] {t['result']} | "
            f"GUID: {t['guid']} | "
            f"[{t['domain_code']}] {t['tran_cd']}{name_suffix} | "
            f"status: {t['status_code']}"
        )
    return "\n".join(lines_out), transactions


def _search_incidents_sync(query: str) -> tuple[str, list[dict]]:
    """과거 장애 이력을 자연어 키워드로 검색하고 결과 텍스트를 반환한다.

    Args:
        query: 검색 키워드 또는 자연어 쿼리
    Returns:
        (AI에 전달할 텍스트, 참고문서(guide_links) 포함 유사 이력 딕셔너리 리스트) 튜플.
        오류 시 빈 리스트 반환.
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
            return f"'{query}'에 해당하는 유사 이력을 찾을 수 없습니다.", []
        lines = []
        for r in results:
            lines.append(
                f"[{r.get('severity', 'UNKNOWN')}] {r.get('title', '')}"
                f" (유사도: {r.get('similarity_pct', 0)}%)\n"
                f"  원인: {r.get('cause', '')}\n"
                f"  조치: {r.get('resolution', '')}\n"
                f"  일시: {r.get('resolved_at', '')}"
            )
        return "\n\n".join(lines), results
    except Exception as exc:
        return f"이력 검색 오류: {exc}", []


# ── 실행기 ─────────────────────────────────────────────────────────────────────

def execute_chat_tool_sync(name: str, input_data: dict) -> tuple[str, list[dict] | None]:
    """채팅 Tool을 동기로 실행하고 (결과 텍스트, 추가 메타데이터) 튜플을 반환한다.

    search_transactions는 파싱된 거래결과 리스트를 두 번째 원소로 반환한다.
    나머지 Tool은 두 번째 원소가 None이다. Groq/Bedrock 스레드에서 사용.

    Args:
        name: Tool 이름 (search_loki / search_transactions / search_incidents / lookup_employee)
        input_data: Tool 입력 파라미터 딕셔너리
    Returns:
        (결과 텍스트, 거래결과 리스트 또는 None) 튜플
    """
    try:
        if name == "search_loki":
            return _search_loki_sync(
                input_data.get("identifier", ""),
                int(input_data.get("hours", 12)),
            ), None
        if name == "search_transactions":
            return _search_transactions_sync(
                input_data.get("identifier", ""),
                int(input_data.get("hours", 12)),
            )
        if name == "search_incidents":
            return _search_incidents_sync(input_data.get("query", ""))
        if name == "lookup_employee":
            result = _execute_ref_tool("lookup_employee", input_data)
            return json.dumps(result, ensure_ascii=False), None
        if name == "lookup_domain":
            result = _execute_ref_tool("lookup_domain", input_data)
            return json.dumps(result, ensure_ascii=False), None
        if name == "lookup_transaction_code":
            result = _execute_ref_tool("lookup_transaction_code", input_data)
            return json.dumps(result, ensure_ascii=False), None
        return f"알 수 없는 Tool: {name}", None
    except Exception as exc:
        logger.error("[ChatTools sync] %s 오류: %s", name, exc)
        return f"Tool 실행 오류: {exc}", None


async def execute_chat_tool_async(name: str, input_data: dict) -> tuple[str, list[dict] | None]:
    """채팅 Tool을 비동기로 실행하고 (결과 텍스트, 추가 메타데이터) 튜플을 반환한다.

    search_transactions는 파싱된 거래결과 리스트를 두 번째 원소로 반환한다.
    나머지 Tool은 두 번째 원소가 None이다. Claude async 경로에서 사용.

    Args:
        name: Tool 이름 (search_loki / search_transactions / search_incidents / lookup_employee)
        input_data: Tool 입력 파라미터 딕셔너리
    Returns:
        (결과 텍스트, 거래결과 리스트 또는 None) 튜플
    """
    try:
        if name == "search_loki":
            return await _search_loki_async(
                input_data.get("identifier", ""),
                int(input_data.get("hours", 12)),
            ), None
        if name == "search_transactions":
            return await _search_transactions_async(
                input_data.get("identifier", ""),
                int(input_data.get("hours", 12)),
            )
        if name == "search_incidents":
            return _search_incidents_sync(input_data.get("query", ""))
        if name == "lookup_employee":
            result = _execute_ref_tool("lookup_employee", input_data)
            return json.dumps(result, ensure_ascii=False), None
        if name == "lookup_domain":
            result = _execute_ref_tool("lookup_domain", input_data)
            return json.dumps(result, ensure_ascii=False), None
        if name == "lookup_transaction_code":
            result = _execute_ref_tool("lookup_transaction_code", input_data)
            return json.dumps(result, ensure_ascii=False), None
        return f"알 수 없는 Tool: {name}", None
    except Exception as exc:
        logger.error("[ChatTools async] %s 오류: %s", name, exc)
        return f"Tool 실행 오류: {exc}", None
