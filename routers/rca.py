import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.sqlite_repo import SQLiteRepo
from storage.s3_client import S3Client
from tasks.notify_task import notify_rca_approved_task, notify_final_report_task

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2", tags=["rca-v2"])

db = SQLiteRepo()

# 최종 승인본 버전 번호 — S3 조회 시 동일 상수 사용
RCA_FINAL_VERSION = 999


class RCAApproveBody(BaseModel):
    """RCA 최종 승인 요청 바디"""
    approver: str
    channels: list[str] = []
    notes: str = ""


@router.get("/incidents/{incident_id}/rca")
def get_rca(incident_id: str):
    """RCA 검수 화면에 필요한 인시던트 데이터를 반환한다.

    Args:
        incident_id: 인시던트 ID
    Returns:
        분석 결과, 보고서 초안, RCA 상태
    """
    incident = db.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="인시던트를 찾을 수 없습니다.")

    s3 = S3Client()
    analysis = s3.get_analysis(incident_id)
    report = s3.get_report(incident_id, version=1)

    return {
        "incident_id": incident_id,
        "status": incident.get("status"),
        "log_filename": incident.get("log_filename"),
        "analysis": analysis or incident.get("analysis_result"),
        "report": report,
        "rca_status": incident.get("rca_status", "pending"),
    }


@router.post("/incidents/{incident_id}/rca/approve")
def approve_rca(incident_id: str, body: RCAApproveBody):
    """RCA 담당자의 최종 승인을 처리하고 Slack 전파 알림을 발송한다.

    Args:
        incident_id: 인시던트 ID
        body: 승인자, 전파 채널 목록, 검토 노트
    Returns:
        승인 처리 결과
    """
    incident = db.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="인시던트를 찾을 수 없습니다.")

    if incident.get("status") != "completed":
        raise HTTPException(status_code=400, detail="AI 분석이 완료된 인시던트만 승인할 수 있습니다.")

    from tasks.celery_app import is_redis_available
    if is_redis_available(timeout=0.3):
        notify_rca_approved_task.delay(incident_id, body.approver, body.channels)
    else:
        from integrations.slack import SlackNotifier
        SlackNotifier().notify_rca_approved(incident_id, body.approver, body.channels)

    s3 = S3Client()
    # 최종보고용 분석 결과 파싱
    import json as _json
    from datetime import datetime
    _raw = incident.get("analysis_result")
    _analysis = {}
    if _raw:
        try:
            _analysis = _json.loads(_raw) if isinstance(_raw, str) else _raw
        except Exception:
            pass
    report = s3.get_report(incident_id, version=1) or {}
    report.update({
        "rca_approver": body.approver,
        "rca_channels": body.channels,
        "rca_notes": body.notes,
    })
    report_url = None
    try:
        s3.save_report(incident_id, report, version=RCA_FINAL_VERSION)

        # PDF 생성 후 S3 업로드 → presigned URL
        from services.report_generator import ReportGenerator
        from services.report_file_generator import ReportFileGenerator
        log_filename = incident.get("log_filename", "")
        ai_provider = incident.get("ai_provider", "")
        report_text = ReportGenerator().generate(_analysis, log_filename, ai_provider)
        # RCA 정보 추가
        report_text += (
            f"\n\n═══════════════════════════════\n"
            f"[RCA 승인]\n"
            f"승인자: {body.approver}\n"
            f"승인 메모: {body.notes or '없음'}\n"
            f"전파 채널: {', '.join(body.channels) or '없음'}\n"
            f"═══════════════════════════════"
        )
        pdf_bytes, _ = ReportFileGenerator().generate(report_text, "application/pdf")
        pdf_key = s3.upload_pdf(incident_id, pdf_bytes)
        report_url = s3.generate_presigned_url(pdf_key)
    except Exception:
        logger.warning("RCA 최종 보고서 S3 저장 실패 — 승인 처리는 완료됨", exc_info=True)

    resolved_at = incident.get("resolved_at") or datetime.now().isoformat()
    if is_redis_available(timeout=0.3):
        notify_final_report_task.delay(
            incident_id,
            _analysis.get("cause", ""),
            resolved_at,
            body.approver,
            _analysis.get("recommendation", ""),
            body.channels,
            report_url,
        )
    else:
        from integrations.slack import SlackNotifier
        SlackNotifier().notify_final_report(
            incident_id,
            _analysis.get("cause", ""),
            resolved_at,
            body.approver,
            _analysis.get("recommendation", ""),
            body.channels,
            report_url,
        )

    return {"ok": True, "incident_id": incident_id, "approver": body.approver}
