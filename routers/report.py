import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.sqlite_repo import SQLiteRepo
from storage.s3_client import S3Client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2", tags=["report-v2"])

db = SQLiteRepo()


class ReportUpdateBody(BaseModel):
    """보고서 수정 요청 바디"""
    content: dict


@router.get("/incidents/{incident_id}/report")
def get_report(incident_id: str):
    """인시던트의 AI 분석 결과와 보고서를 반환한다.

    Args:
        incident_id: 인시던트 ID
    Returns:
        분석 결과 및 보고서 내용
    """
    incident = db.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="인시던트를 찾을 수 없습니다.")

    s3 = S3Client()
    analysis = s3.get_analysis(incident_id)

    return {
        "incident_id": incident_id,
        "log_filename": incident.get("log_filename"),
        "ai_provider": incident.get("ai_provider"),
        "status": incident.get("status"),
        "analysis": analysis or incident.get("analysis_result"),
    }


@router.put("/incidents/{incident_id}/report")
def update_report(incident_id: str, body: ReportUpdateBody):
    """담당자가 편집한 보고서 내용을 저장한다.

    Args:
        incident_id: 인시던트 ID
        body: 수정된 보고서 내용 딕셔너리
    Returns:
        저장 성공 여부
    """
    incident = db.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="인시던트를 찾을 수 없습니다.")

    try:
        s3 = S3Client()
        # head_object로 존재 확인 (데이터 다운로드 없음)
        version = 2 if s3.report_exists(incident_id, version=1) else 1
        s3.save_report(incident_id, body.content, version=version)

        # 편집된 보고서를 PDF로도 저장한다
        from services.report_generator import ReportGenerator
        from services.report_file_generator import ReportFileGenerator
        report_text = ReportGenerator().generate(
            body.content,
            incident.get("log_filename", ""),
            incident.get("ai_provider", ""),
        )
        pdf_bytes, _ = ReportFileGenerator().generate(report_text, "application/pdf")
        s3.upload_pdf(incident_id, pdf_bytes)
    except Exception:
        logger.warning("S3 보고서 저장 실패", exc_info=True)

    return {"ok": True}
