"""운영자 조치 결과 저장 및 RAG 재분석 라우터.

조치 결과(resolution)를 SQLite와 ChromaDB에 저장하고,
과거 유사 사례를 참고한 RAG 재분석을 수행한다.
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.sqlite_repo import SQLiteRepo

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v2", tags=["resolution-v2"])
db = SQLiteRepo()


class ResolutionBody(BaseModel):
    """조치 결과 저장 요청 바디"""
    resolution: str


def _get_incident_or_404(incident_id: str) -> dict:
    """인시던트를 조회하고 없으면 404를 반환한다.

    Args:
        incident_id: 인시던트 UUID
    Returns:
        인시던트 딕셔너리
    """
    incident = db.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="인시던트를 찾을 수 없습니다.")
    return incident


def _parse_analysis(incident: dict) -> dict:
    """인시던트의 analysis_result JSON 문자열을 파싱한다.

    Args:
        incident: 인시던트 딕셔너리
    Returns:
        파싱된 분석 결과 딕셔너리
    """
    raw = incident.get("analysis_result") or "{}"
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return raw if isinstance(raw, dict) else {}


# ── 조치 결과 저장 / 조회 ────────────────────────────────────────────────────

@router.put("/incidents/{incident_id}/resolution")
def save_resolution(incident_id: str, body: ResolutionBody):
    """운영자 조치 결과를 SQLite에 저장하고 ChromaDB에 인덱싱한다.

    Args:
        incident_id: 인시던트 UUID
        body: 실제 조치 내용 텍스트
    Returns:
        저장 결과 딕셔너리
    """
    incident = _get_incident_or_404(incident_id)
    if incident.get("status") != "completed":
        raise HTTPException(
            status_code=400,
            detail="분석이 완료된 인시던트만 조치 결과를 입력할 수 있습니다.",
        )

    db.update_incident(incident_id, {"resolution": body.resolution})

    analysis = _parse_analysis(incident)
    try:
        from services.rag_service import index_resolution
        index_resolution(
            incident_id=incident_id,
            analysis=analysis,
            resolution=body.resolution,
            log_filename=incident.get("log_filename", ""),
            ai_provider=incident.get("ai_provider", ""),
            created_at=incident.get("created_at", ""),
        )
    except Exception as e:
        logger.warning("[resolution] RAG 인덱싱 실패 (분석은 정상 저장됨): %s", e)

    return {"ok": True, "incident_id": incident_id}


@router.get("/incidents/{incident_id}/resolution")
def get_resolution(incident_id: str):
    """저장된 조치 결과를 반환한다.

    Args:
        incident_id: 인시던트 UUID
    Returns:
        {"resolution": str | None} 딕셔너리
    """
    incident = _get_incident_or_404(incident_id)
    return {"resolution": incident.get("resolution")}


# ── RAG 재분석 ────────────────────────────────────────────────────────────────

@router.post("/incidents/{incident_id}/rag-reanalysis")
def rag_reanalysis(incident_id: str):
    """과거 유사 사례를 참고한 RAG 재분석을 수행한다.

    이미 재분석 결과가 캐시된 경우 즉시 반환한다.

    Args:
        incident_id: 인시던트 UUID
    Returns:
        RAG 재분석 결과 딕셔너리 (9개 필드)
    """
    incident = _get_incident_or_404(incident_id)

    # 캐시된 재분석 결과가 있으면 즉시 반환
    cached = incident.get("rag_analysis_result")
    if cached:
        try:
            return json.loads(cached)
        except json.JSONDecodeError:
            pass

    rag_context = incident.get("rag_context")
    if not rag_context:
        raise HTTPException(
            status_code=400,
            detail="유사 장애 이력이 없습니다. 조치 이력이 충분히 쌓인 후 시도하세요.",
        )

    # S3에서 원본 로그 로드
    from storage.s3_client import S3Client
    log_content = S3Client().get_log(incident_id, incident.get("log_filename", ""))
    if not log_content:
        raise HTTPException(
            status_code=400,
            detail="원본 로그 파일을 찾을 수 없습니다. (S3 미연동 환경에서는 RAG 재분석이 불가합니다)",
        )

    # API 키 로드
    from services.settings_service import SettingsService
    provider = incident.get("ai_provider", "")
    api_key = SettingsService().get_api_key(provider)
    if not api_key:
        raise HTTPException(status_code=400, detail=f"{provider} API 키가 설정되지 않았습니다.")

    # RAG 컨텍스트 포함 재분석
    from services.ai_dispatcher import AIDispatcher
    try:
        result = AIDispatcher().dispatch(
            provider, log_content, api_key, rag_context=rag_context
        )
    except Exception as e:
        logger.error("[rag-reanalysis] AI 재분석 실패: %s", e)
        raise HTTPException(status_code=500, detail=f"재분석 중 오류가 발생했습니다: {e}")

    # 결과 캐시 저장
    db.update_incident(incident_id, {
        "rag_analysis_result": json.dumps(result, ensure_ascii=False)
    })

    return result
