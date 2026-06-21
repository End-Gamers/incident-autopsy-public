"""운영자 조치 결과 저장·삭제 및 RAG 인덱스 관리 라우터.

조치 결과(resolution)를 SQLite와 ChromaDB에 저장·삭제하고,
인덱싱된 조치 이력 목록과 통계를 제공한다.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.sqlite_repo import SQLiteRepo

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v2", tags=["resolution-v2"])
db = SQLiteRepo()


class ResolutionBody(BaseModel):
    """조치 결과 저장 요청 바디"""
    resolution: str
    resolver_role: str | None = None
    guide_links: list[dict] | None = None  # [{name: str, url: str}, ...]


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

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    guide_json = (
        json.dumps(body.guide_links, ensure_ascii=False)
        if body.guide_links else None
    )

    db.update_incident(incident_id, {
        "resolution":    body.resolution,
        "resolver_role": body.resolver_role,
        "resolved_at":   now_str,
        "guide_url":     guide_json,
    })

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
            resolver_role=body.resolver_role or "",
            resolved_at=now_str,
            guide_links=body.guide_links or [],
        )
    except Exception as e:
        logger.warning("[resolution] RAG 인덱싱 실패 (분석은 정상 저장됨): %s", e)

    # 조치 완료 → 최종보고 Slack 알림 (PDF presigned URL 포함)
    try:
        from integrations.slack import SlackNotifier
        from storage.s3_client import S3Client
        s3 = S3Client()
        pdf_key = f"reports/{incident_id}/rca_report.pdf"
        report_url = s3.generate_presigned_url(pdf_key) if s3.client else None
        SlackNotifier().notify_final_report(
            incident_id=incident_id,
            root_cause=analysis.get("cause", "분석 결과 참조"),
            resolved_at=now_str,
            approver=body.resolver_role or "운영자",
            preventive_actions=analysis.get("recommendation", ""),
            channels=[],
            report_url=report_url,
        )
    except Exception:
        logger.warning("[resolution] 최종보고 Slack 알림 실패", exc_info=True)

    return {"ok": True, "incident_id": incident_id, "resolved_at": now_str}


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


@router.delete("/incidents/{incident_id}/resolution")
def delete_resolution(incident_id: str):
    """조치 결과를 SQLite에서 초기화하고 ChromaDB 임베딩을 삭제한다.

    Args:
        incident_id: 인시던트 UUID
    Returns:
        삭제 결과 딕셔너리
    """
    _get_incident_or_404(incident_id)
    db.update_incident(incident_id, {"resolution": None, "rag_context": None})
    try:
        from db.vector_store import delete_incident
        delete_incident(incident_id)
    except Exception as e:
        logger.warning("[resolution] ChromaDB 삭제 실패: %s", e)
    return {"ok": True, "incident_id": incident_id}


# ── RAG 인덱스 관리 ────────────────────────────────────────────────────────────

@router.get("/rag/stats")
def rag_stats():
    """ChromaDB 인덱스 통계를 반환한다.

    Returns:
        {"total": int, "model_available": bool} 딕셔너리
    """
    from db.vector_store import get_count
    from services.rag_service import is_available
    return {
        "total": get_count(),
        "model_available": is_available(),
    }


@router.get("/rag/incidents")
def list_rag_incidents():
    """인덱싱된 조치 이력 목록을 최신순으로 반환한다.

    ChromaDB에 데이터가 있으면 우선 사용하고,
    비어 있으면 SQLite에서 resolution이 저장된 인시던트를 직접 조회한다.

    Returns:
        메타데이터 딕셔너리 리스트
    """
    import json as _json
    from db.vector_store import list_all
    metas = list_all()

    if metas:
        for m in metas:
            try:
                m["affected_components"] = _json.loads(m.get("affected_components", "[]"))
            except Exception:
                m["affected_components"] = []
        return metas

    # sentence-transformers 미설치 등으로 ChromaDB가 비어 있을 때 SQLite 폴백
    rows = [
        r for r in db.get_incidents()
        if r.get("resolution") and str(r.get("resolution")).strip()
    ]
    result = []
    for r in rows:
        analysis = {}
        raw = r.get("analysis_result") or "{}"
        if isinstance(raw, str):
            try:
                analysis = _json.loads(raw)
            except Exception:
                pass

        guide_links = []
        raw_guide = r.get("guide_url") or "[]"
        try:
            parsed = _json.loads(raw_guide)
            guide_links = parsed if isinstance(parsed, list) else []
        except Exception:
            pass

        comps = analysis.get("affected_components") or []
        if isinstance(comps, str):
            try:
                comps = _json.loads(comps)
            except Exception:
                comps = []

        result.append({
            "incident_id":         r["id"],
            "title":               analysis.get("title", r.get("log_filename", "")),
            "cause":               analysis.get("cause", ""),
            "resolution":          r.get("resolution", ""),
            "severity":            r.get("severity") or analysis.get("severity", ""),
            "affected_components": comps,
            "log_filename":        r.get("log_filename", ""),
            "ai_provider":         r.get("ai_provider", ""),
            "created_at":          r.get("created_at", ""),
            "resolver_role":       r.get("resolver_role", ""),
            "resolved_at":         r.get("resolved_at", ""),
            "guide_url":           guide_links,
        })
    return result
