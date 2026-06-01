"""
incident-autopsy 레퍼런스 데이터 MCP 서버.

제니퍼 AMP 로그 분석 시 등장하는 직원 ID, 거래코드, 도메인 ID의
의미를 실시간으로 조회하는 6개 Tool을 제공한다.

실행 방법:
    python -m reference_mcp.server        (권장)
    python reference_mcp/server.py
"""

import sys
from pathlib import Path

# 프로젝트 루트를 sys.path에 추가하여 직접 실행 시에도 패키지를 찾을 수 있게 한다
_PROJECT_ROOT = Path(__file__).parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from mcp.server.fastmcp import FastMCP

from reference_mcp.repositories.json_repo import JsonReferenceRepo

# FastMCP 서버 인스턴스 생성
mcp = FastMCP(
    name="incident-autopsy-reference",
    instructions=(
        "제니퍼 AMP 로그 분석 시 등장하는 직원 ID, 거래코드, 도메인 ID의 "
        "의미를 조회하는 레퍼런스 서버입니다. "
        "lookup_* Tool로 단건 조회, list_all_* Tool로 전체 목록 조회를 제공합니다."
    ),
)

# JSON 파일 기반 레포지토리 초기화 (서버 시작 시 1회 메모리 로드)
_repo = JsonReferenceRepo()


@mcp.tool()
def lookup_employee(employee_id: str) -> dict:
    """직원 ID로 직원 정보를 조회한다.

    Args:
        employee_id: 직원 식별자 (예: EMP001, emp001 — 대소문자 무시)
    Returns:
        직원 정보 딕셔너리 (employee_id, name, department, role, email, phone_ext)
        또는 오류 메시지를 포함한 딕셔너리 {"error": "..."}
    """
    result = _repo.find_employee(employee_id)
    if result is None:
        return {"error": f"직원 ID '{employee_id}'를 찾을 수 없습니다."}
    return result


@mcp.tool()
def lookup_transaction_code(code: str) -> dict:
    """거래코드로 거래 정보를 조회한다.

    Args:
        code: 거래코드 (예: TXN_TRANSFER, txn_transfer — 대소문자 무시)
    Returns:
        거래 정보 딕셔너리 (code, name, system, description, criticality, avg_response_ms)
        또는 오류 메시지를 포함한 딕셔너리 {"error": "..."}
    """
    result = _repo.find_transaction_code(code)
    if result is None:
        return {"error": f"거래코드 '{code}'를 찾을 수 없습니다."}
    return result


@mcp.tool()
def lookup_domain(domain_id: str) -> dict:
    """도메인 ID로 도메인 정보를 조회한다.

    Args:
        domain_id: 도메인 식별자 (예: DOM_BANKING, dom_banking — 대소문자 무시)
    Returns:
        도메인 정보 딕셔너리 (domain_id, name, owner_team, description, tier, on_call_contact)
        또는 오류 메시지를 포함한 딕셔너리 {"error": "..."}
    """
    result = _repo.find_domain(domain_id)
    if result is None:
        return {"error": f"도메인 ID '{domain_id}'를 찾을 수 없습니다."}
    return result


@mcp.tool()
def list_all_employees() -> list[dict]:
    """등록된 전체 직원 목록을 반환한다.

    Returns:
        직원 정보 딕셔너리 리스트
    """
    return _repo.list_employees()


@mcp.tool()
def list_all_transaction_codes() -> list[dict]:
    """등록된 전체 거래코드 목록을 반환한다.

    Returns:
        거래코드 딕셔너리 리스트
    """
    return _repo.list_transaction_codes()


@mcp.tool()
def list_all_domains() -> list[dict]:
    """등록된 전체 도메인 목록을 반환한다.

    Returns:
        도메인 딕셔너리 리스트
    """
    return _repo.list_domains()


if __name__ == "__main__":
    # STDIO 트랜스포트로 실행 (Claude Code / Claude Desktop 연동)
    mcp.run(transport="stdio")
