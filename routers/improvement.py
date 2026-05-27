from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.sqlite_repo import SQLiteRepo

router = APIRouter(prefix="/api/v2", tags=["improvement-v2"])

db = SQLiteRepo()


class ImprovementBody(BaseModel):
    """개선방안 등록/수정 요청 바디"""
    title: str
    description: str = ""
    assignee: str = ""
    due_date: str = ""
    status: str = "open"


def _require_incident(incident_id: str):
    """인시던트 존재 여부를 확인하고, 없으면 404를 반환한다.

    Args:
        incident_id: 인시던트 ID
    """
    if not db.get_incident(incident_id):
        raise HTTPException(status_code=404, detail="인시던트를 찾을 수 없습니다.")


def _require_improvement_ownership(incident_id: str, item_id: str) -> dict:
    """개선방안이 해당 인시던트에 속하는지 확인하고 항목을 반환한다.

    Args:
        incident_id: 인시던트 ID
        item_id: 개선방안 항목 ID
    Returns:
        개선방안 딕셔너리
    Raises:
        HTTPException 404: 개선방안이 없거나 해당 인시던트 소속이 아닐 때
    """
    item = db.get_improvement(item_id)
    if not item or item.get("incident_id") != incident_id:
        raise HTTPException(status_code=404, detail="개선방안을 찾을 수 없습니다.")
    return item


@router.get("/incidents/{incident_id}/improvements")
def get_improvements(incident_id: str):
    """인시던트의 개선방안 목록을 반환한다.

    Args:
        incident_id: 인시던트 ID
    Returns:
        개선방안 항목 리스트
    """
    _require_incident(incident_id)
    return db.get_improvements(incident_id)


@router.post("/incidents/{incident_id}/improvements")
def create_improvement(incident_id: str, body: ImprovementBody):
    """인시던트에 개선방안을 등록한다.

    Args:
        incident_id: 인시던트 ID
        body: 개선방안 제목, 설명, 담당자, 기한, 상태
    Returns:
        생성된 개선방안 항목
    """
    _require_incident(incident_id)
    return db.create_improvement(incident_id, body.model_dump())


@router.put("/incidents/{incident_id}/improvements/{item_id}")
def update_improvement(incident_id: str, item_id: str, body: ImprovementBody):
    """개선방안 항목을 수정한다.

    Args:
        incident_id: 인시던트 ID
        item_id: 개선방안 항목 ID
        body: 수정할 내용
    Returns:
        수정된 개선방안 항목
    """
    _require_improvement_ownership(incident_id, item_id)
    updated = db.update_improvement(item_id, body.model_dump())
    if not updated:
        raise HTTPException(status_code=404, detail="개선방안을 찾을 수 없습니다.")
    return updated


@router.delete("/incidents/{incident_id}/improvements/{item_id}")
def delete_improvement(incident_id: str, item_id: str):
    """개선방안 항목을 삭제한다.

    Args:
        incident_id: 인시던트 ID
        item_id: 개선방안 항목 ID
    Returns:
        삭제 성공 여부
    """
    _require_improvement_ownership(incident_id, item_id)
    db.delete_improvement(item_id)
    return {"ok": True}
