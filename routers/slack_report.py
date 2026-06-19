import json
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.sqlite_repo import SQLiteRepo
from tasks.notify_task import notify_interim_report_task

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2", tags=["slack-report"])

db = SQLiteRepo()


class InterimReportBody(BaseModel):
    """수동 중간보고 요청 바디"""
    response_status: str
    estimated_recovery: str | None = None
    channels: list[str] | None = None  # 추가 전파 채널 (SLACK_REPORT_CHANNEL에 합산)


@router.post("/incidents/{incident_id}/slack/interim")
def send_interim_report(incident_id: str, body: InterimReportBody):
    """현재 대응 진행 상황을 담은 중간보고 Slack 알림을 수동으로 전송한다.

    전자금융감독규정 제34조에 따른 장기 장애 중간 보고 또는
    팀 내 진행상황 공유가 필요할 때 사용한다.

    Args:
        incident_id: 인시던트 ID
        body: 현재 대응 진행 내용과 예상 복구 시각 (선택)
    Returns:
        전송 결과
    """
    incident = db.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="인시던트를 찾을 수 없습니다.")

    status = incident.get("status")
    if status in ("pending", "analyzing"):
        raise HTTPException(
            status_code=400,
            detail="AI 분석이 완료된 후에 중간보고를 전송할 수 있습니다."
        )

    _raw = incident.get("analysis_result")
    analysis = {}
    if _raw:
        try:
            analysis = json.loads(_raw) if isinstance(_raw, str) else _raw
        except Exception:
            pass

    affected = analysis.get("affected_components", [])
    if isinstance(affected, str):
        affected = [affected]

    cause = analysis.get("cause", "")
    from tasks.celery_app import is_redis_available
    if is_redis_available(timeout=0.3):
        notify_interim_report_task.delay(
            incident_id, cause, affected, body.response_status,
            body.estimated_recovery, body.channels,
        )
    else:
        # Redis/Celery 미실행 시 직접 동기 전송으로 폴백
        from integrations.slack import SlackNotifier
        SlackNotifier().notify_interim_report(
            incident_id, cause, affected, body.response_status,
            body.estimated_recovery, body.channels,
        )

    logger.info("수동 중간보고 전송 — incident_id=%s", incident_id[:8])
    return {"ok": True, "incident_id": incident_id}
