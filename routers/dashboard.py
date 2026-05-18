from fastapi import APIRouter, Query

from db.sqlite_repo import SQLiteRepo

router = APIRouter(prefix="/api/v2", tags=["dashboard-v2"])

db = SQLiteRepo()


@router.get("/incidents")
def list_incidents(
    status: str | None = Query(default=None, description="상태 필터 (pending/completed/approved)"),
    q: str | None = Query(default=None, description="파일명 검색어"),
    limit: int = Query(default=20, le=100),
    offset: int = Query(default=0),
):
    """장애 이력 목록을 최신순으로 반환한다. DB 레벨 필터·페이지네이션 적용.

    Args:
        status: 상태 필터 (None이면 전체)
        q: 로그 파일명 검색어
        limit: 페이지당 항목 수 (최대 100)
        offset: 페이지 오프셋
    Returns:
        인시던트 목록 및 전체 건수
    """
    items, total = db.get_incidents_filtered(status=status, q=q, limit=limit, offset=offset)
    return {"total": total, "items": items}


@router.get("/incidents/stats")
def get_stats():
    """장애 이력 통계를 반환한다 (상태별 건수, AI 제공사별 건수).

    Returns:
        상태별·AI 제공사별 집계 딕셔너리
    """
    return db.get_incidents_stats()
