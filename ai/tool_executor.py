"""Groq / Bedrock Tool Use 공통 실행 모듈.

레퍼런스 레포지토리 싱글턴과 tool 실행 함수를 제공한다.
두 클라이언트(groq_client, bedrock_client)가 동일 코드를 공유한다.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# ── 레퍼런스 레포지토리 싱글턴 ──────────────────────────────────────────────
# reference_mcp 패키지가 없거나 JSON 파일이 없어도 분석은 정상 동작한다.
try:
    from reference_mcp.repositories.json_repo import JsonReferenceRepo
    repo = JsonReferenceRepo()
    logger.debug("[ToolExecutor] reference_mcp 레포지토리 초기화 완료")
except Exception as _e:
    repo = None
    logger.warning("[ToolExecutor] reference_mcp 사용 불가 — Tool Use 비활성화 (%s)", _e)


def execute_tool(tool_name: str, tool_input: dict) -> dict:
    """AI가 요청한 Tool을 실행하고 결과를 반환한다.

    Args:
        tool_name: 호출할 Tool 이름
                   (lookup_employee / lookup_transaction_code / lookup_domain)
        tool_input: Tool 입력 파라미터 딕셔너리
    Returns:
        조회 결과 딕셔너리 또는 오류 메시지 딕셔너리
    """
    if repo is None:
        return {"error": "레퍼런스 데이터를 사용할 수 없습니다."}

    if tool_name == "lookup_employee":
        result = repo.find_employee(tool_input.get("employee_id", ""))
    elif tool_name == "lookup_transaction_code":
        result = repo.find_transaction_code(tool_input.get("code", ""))
    elif tool_name == "lookup_domain":
        result = repo.find_domain(tool_input.get("domain_id", ""))
    else:
        return {"error": f"알 수 없는 Tool: {tool_name}"}

    if result is None:
        key_value = next(iter(tool_input.values()), "")
        return {"error": f"'{key_value}'에 해당하는 정보를 찾을 수 없습니다."}
    return result
