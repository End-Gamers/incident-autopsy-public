"""보고서 양식 관리 신규 구현 라우터 (양식 등록 → 완료보고서 등록 → 종합분석).

기존 routers/v1_api.py의 report-types 관련 엔드포인트를 그대로 재사용하지 않고
db/sqlite_repo.py의 `_new` 테이블·services/report_type_analyzer_new.py의
tool_use 구조화 출력을 사용해 새로 구현했다.
"""
from __future__ import annotations

import json
import logging
import os

from urllib.parse import quote

from fastapi import APIRouter, Cookie, File, Form, HTTPException, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from db.sqlite_repo import SQLiteRepo
from services.aws_credentials_service import AwsCredentialsService
from services.report_content_filler_new import ReportContentFillerNew
from services.report_file_generator_new import ReportFileGeneratorNew
from services.report_parser import ReportParser
from services.report_type_analyzer_new import ReportTypeAnalyzerNew, used_table_fields
from services.sample_template_generator import (
    generate_sample_template_docx,
    generate_sample_template_md,
)
from services.settings_service import SettingsService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/report-management-new", tags=["report-management-new"])

db = SQLiteRepo()
report_parser = ReportParser()
report_type_analyzer_new = ReportTypeAnalyzerNew()
report_content_filler_new = ReportContentFillerNew()
report_file_generator = ReportFileGeneratorNew()
settings_service = SettingsService(db)
aws_cred_service = AwsCredentialsService()

MIME_MAP = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}

_AWS_CRED_COOKIE = "aws_cred"


def _resolve_api_key(ai_provider: str, aws_cred: str | None) -> tuple[str | None, dict | None]:
    """AI 제공사의 API 키와 Bedrock 자격증명을 함께 조회한다.

    Args:
        ai_provider: AI 제공사 식별자
        aws_cred: Bedrock MFA 임시 자격증명 암호화 쿠키 값
    Returns:
        (api_key, aws_credentials) 튜플
    """
    aws_credentials = None
    if ai_provider == "bedrock" and aws_cred:
        try:
            aws_credentials = aws_cred_service.decrypt(aws_cred)
        except Exception:
            pass

    api_key = (
        aws_credentials["access_key_id"]
        if aws_credentials
        else settings_service.get_api_key(ai_provider)
    )
    return api_key, aws_credentials


def _get_type_or_404(type_id: str) -> dict:
    """보고서 타입을 조회하고 없으면 404를 반환한다."""
    report_type = db.get_report_type_new(type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="보고서 타입을 찾을 수 없습니다.")
    return report_type


# ── 샘플 템플릿 다운로드 ─────────────────────────────────────────────────────

@router.get("/sample-template")
def download_sample_template(format: str = "md"):
    """analysis_result·rag_context·메타 정보 전체 필드를 담은 스타터 템플릿을 다운로드한다.

    Args:
        format: "md" 또는 "docx"
    """
    if format == "md":
        content = generate_sample_template_md().encode("utf-8")
        media_type = "text/markdown; charset=utf-8"
        filename = "장애원인_분석_보고서_템플릿.md"
    elif format == "docx":
        content = generate_sample_template_docx()
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        filename = "장애원인_분석_보고서_템플릿.docx"
    else:
        raise HTTPException(status_code=400, detail="지원하지 않는 형식입니다. md 또는 docx만 가능합니다.")

    encoded = quote(filename, safe="")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


# ── 1단계: 양식 등록 ─────────────────────────────────────────────────────────

@router.get("/types")
def get_report_types_new():
    """등록된 보고서 타입 목록을 반환한다."""
    return db.get_report_types_new()


_VALID_AUDIENCES = {"general", "executive"}


@router.post("/types")
async def create_report_type_new(
    name: str = Form(...),
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
    audience: str = Form("general"),
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """보고서 양식 파일을 업로드하고 AI로 분석하여 보고서 타입을 등록한다.

    Args:
        name: 보고서 타입명
        file: 빈 양식 파일 (.md, .txt, .docx)
        ai_provider: AI 제공사 식별자 (claude/groq/bedrock)
        audience: 독자 대상 ("general" 실무자/일반, "executive" 비IT 임원·경영진 —
            실제 생성 시 AI 경로에서 전문 용어를 쉬운 말로 풀어쓰도록 지시하는 데 쓰임)
    """
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="보고서 타입명을 입력해주세요.")
    if db.get_report_type_name_exists_new(name):
        raise HTTPException(status_code=400, detail="이미 존재하는 보고서 타입명입니다.")
    if audience not in _VALID_AUDIENCES:
        raise HTTPException(status_code=400, detail="지원하지 않는 독자 대상입니다.")

    api_key, aws_credentials = _resolve_api_key(ai_provider, aws_cred)
    if not api_key:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    file_bytes = await file.read()
    ext = os.path.splitext(file.filename)[1].lower()
    file_mime = MIME_MAP.get(ext, "application/octet-stream")

    try:
        template_text = report_parser.parse(file_bytes, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    analysis = await run_in_threadpool(
        report_type_analyzer_new.analyze_template_new,
        template_text, ai_provider, api_key,
        aws_credentials=aws_credentials,
    )

    if not analysis.get("is_blank_form", True):
        raise HTTPException(
            status_code=400,
            detail="업로드한 파일에 이미 내용이 작성되어 있습니다. 반드시 빈 양식을 업로드하세요.",
        )

    field_usage = analysis.get("field_usage", [])
    report_type = db.create_report_type_new(
        name, file.filename, file_bytes, file_mime,
        analysis.get("purpose", ""), field_usage, analysis.get("notes", ""), audience,
    )
    result = {
        "id": report_type["id"], "name": report_type["name"],
        "requirements": report_type["requirements"], "audience": report_type["audience"],
    }
    if not any(f.get("used") for f in field_usage):
        result["warning"] = "AI가 이 양식에서 사용 중인 항목을 찾지 못했습니다. 완료 보고서 등록 후 종합 분석을 실행하세요."
    return result


@router.get("/types/{type_id}")
def get_report_type_new_detail(type_id: str):
    """보고서 타입 상세를 반환한다 (완료 보고서 + 최신 종합 분석 포함).

    Args:
        type_id: 타입 UUID
    """
    report_type = _get_type_or_404(type_id)
    completed = db.get_completed_reports_new(type_id)
    synthesis_list = db.get_synthesis_history_new(type_id)

    return {
        **report_type,
        "completed_reports": completed,
        "synthesis_latest": synthesis_list[0]["content"] if synthesis_list else None,
        "synthesis_count": len(synthesis_list),
        "synthesis_history": synthesis_list,
    }


@router.patch("/types/{type_id}/name")
def update_report_type_name_new_endpoint(type_id: str, body: dict):
    """보고서 타입명을 수정한다.

    Args:
        type_id: 타입 UUID
        body: {"name": "새 타입명"}
    """
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="타입명을 입력해주세요.")
    if db.get_report_type_name_exists_new(name, exclude_id=type_id):
        raise HTTPException(status_code=400, detail="이미 존재하는 보고서 타입명입니다.")
    updated = db.update_report_type_name_new(type_id, name)
    if not updated:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    return {"ok": True, "name": name}


@router.delete("/types/{type_id}")
def delete_report_type_new_endpoint(type_id: str):
    """보고서 타입과 연결된 완료 보고서·종합 분석을 모두 삭제한다.

    Args:
        type_id: 타입 UUID
    """
    _get_type_or_404(type_id)
    db.delete_report_type_new(type_id)
    return {"ok": True}


@router.get("/types/{type_id}/template/download")
def download_template_new(type_id: str):
    """보고서 양식 원본 파일을 다운로드한다.

    Args:
        type_id: 타입 UUID
    """
    data = db.get_report_type_template_bytes_new(type_id)
    if not data:
        raise HTTPException(status_code=404, detail="양식 파일을 찾을 수 없습니다.")
    encoded = quote(data["filename"], safe="")
    return Response(
        content=data["file_bytes"],
        media_type=data["file_mime"],
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


# ── 2단계: 완료 보고서 등록 ───────────────────────────────────────────────────

@router.post("/types/{type_id}/completed-reports")
async def create_completed_report_new_endpoint(
    type_id: str,
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """완료 보고서를 업로드하고 AI로 분석한다.

    Args:
        type_id: 보고서 타입 UUID
        file: 작성된 완료 보고서 파일
        ai_provider: 분석에 사용할 AI 제공사 식별자
    """
    report_type = _get_type_or_404(type_id)
    logger.info(f"create_completed_report_new_endpoint - report_type: {report_type}")
    
    api_key, aws_credentials = _resolve_api_key(ai_provider, aws_cred)
    if not api_key:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    file_bytes = await file.read()
    ext = os.path.splitext(file.filename)[1].lower()
    file_mime = MIME_MAP.get(ext, "application/octet-stream")

    try:
        text = report_parser.parse(file_bytes, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    field_usage = report_type.get("requirements", [])
    has_template = any(f.get("used") for f in field_usage)
    template_analysis = {
        "purpose": report_type.get("purpose", ""),
        "field_usage": field_usage,
        "notes": report_type.get("notes", ""),
    }

    analysis = await run_in_threadpool(
        report_type_analyzer_new.analyze_completed_report_new,
        text, report_type["name"], template_analysis, ai_provider, api_key,
        has_template=has_template,
        aws_credentials=aws_credentials,
    )

    logger.info("[report_management_new] create_completed_report_new analysis: %s", analysis)

    is_mismatched = bool(analysis.get("is_mismatched", False))
    mismatch_reason = analysis.get("mismatch_reason", "")
    return db.create_completed_report_new(
        type_id, file.filename, file_bytes, file_mime, analysis, is_mismatched, mismatch_reason,
    )


@router.get("/completed-reports/{report_id}/download")
def download_completed_report_new(report_id: str):
    """완료 보고서 파일을 다운로드한다.

    Args:
        report_id: 완료 보고서 UUID
    """
    data = db.get_completed_report_bytes_new(report_id)
    if not data:
        raise HTTPException(status_code=404, detail="완료 보고서를 찾을 수 없습니다.")
    encoded = quote(data["filename"], safe="")
    return Response(
        content=data["file_bytes"],
        media_type=data["file_mime"],
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.delete("/completed-reports/{report_id}")
def delete_completed_report_new_endpoint(report_id: str):
    """완료 보고서를 삭제한다.

    Args:
        report_id: 완료 보고서 UUID
    """
    if not db.delete_completed_report_new(report_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    return {"ok": True}


# ── 3단계: 종합 분석 ─────────────────────────────────────────────────────────

@router.post("/completed-reports/{report_id}/synthesize")
def synthesize_completed_report_new_endpoint(report_id: str, body: dict):
    """완료 보고서 1건을 종합 분석에 순차적으로 반영한다.

    Args:
        report_id: 완료 보고서 UUID
        body: {"ai_provider": "..."}
    """
    report = db.get_completed_report_new(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="완료 보고서를 찾을 수 없습니다.")
    if report["is_mismatched"]:
        raise HTTPException(status_code=400, detail="타입 불일치 보고서는 종합 분석에 반영할 수 없습니다.")
    if report["is_synthesized"]:
        raise HTTPException(status_code=400, detail="이미 종합 분석에 반영된 보고서입니다.")

    ai_provider = (body.get("ai_provider") or "").strip()
    if not ai_provider:
        raise HTTPException(status_code=400, detail="AI 제공사를 선택해주세요.")

    aws_cred = body.get("aws_cred")
    api_key, aws_credentials = _resolve_api_key(ai_provider, aws_cred)
    if not api_key:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    type_id = report["type_id"]
    report_type = _get_type_or_404(type_id)
    template_analysis = {
        "purpose": report_type.get("purpose", ""),
        "field_usage": report_type.get("requirements", []),
        "notes": report_type.get("notes", ""),
    }

    latest_synthesis = db.get_latest_synthesis_new(type_id)
    previous_synthesis = latest_synthesis["content"] if latest_synthesis else None
    all_reports = db.get_non_mismatched_completed_reports_new_asc(type_id)
    already_synthesized = sum(1 for r in all_reports if r["is_synthesized"])
    total_count = already_synthesized + 1

    try:
        synthesis = report_type_analyzer_new.synthesize_incremental_new(
            report_type["name"], template_analysis, report["analysis"],
            previous_synthesis, total_count, ai_provider, api_key,
            aws_credentials=aws_credentials,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail={
            "message": "종합 분석 중 오류가 발생했습니다.",
            "error_type": type(e).__name__,
            "error": str(e),
        })

    if synthesis.get("summary") == "종합 분석 실패":
        raise HTTPException(status_code=500, detail="AI가 유효한 종합 분석을 반환하지 못했습니다. 잠시 후 다시 시도해주세요.")

    db.create_synthesis_new(type_id, synthesis, total_count)
    db.mark_completed_report_new_synthesized(report_id)
    return {"ok": True, "synthesis": synthesis}


@router.delete("/types/{type_id}/synthesis")
def delete_synthesis_new_endpoint(type_id: str):
    """보고서 타입의 종합 분석 이력을 모두 삭제한다.

    Args:
        type_id: 타입 UUID
    """
    _get_type_or_404(type_id)
    db.delete_synthesis_new(type_id)
    return {"ok": True}


# ── 4~5단계 검증용 테스트 엔드포인트 (report_type_analyzer_test.html 전용) ──────

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@router.post("/test/generate")
def test_generate_report(body: dict, aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE)):
    """등록된 보고서 양식(report_types_new)으로 실제 인시던트 분석 결과를 채운 보고서를 생성한다.
    1~3단계(양식 등록·완료보고서 등록·종합분석)에서 만들어진 데이터가 실제 보고서 생성
    (템플릿 기반 자동채움 / AI 요약형)에 그대로 쓰일 수 있는지 검증하기 위한 테스트 전용 엔드포인트다.
    generated_reports_new 같은 저장 테이블 없이 파일을 바로 응답으로 반환한다 (비영속 테스트).

    Args:
        body: {"incident_id", "type_id", "ai_provider", "use_template_file": bool}
    """
    incident_id = (body.get("incident_id") or "").strip()
    type_id = (body.get("type_id") or "").strip()
    ai_provider = (body.get("ai_provider") or "").strip()
    use_template_file = bool(body.get("use_template_file"))
    if not incident_id or not type_id:
        raise HTTPException(status_code=400, detail="incident_id, type_id가 모두 필요합니다.")

    incident = db.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="인시던트를 찾을 수 없습니다.")

    report_type = _get_type_or_404(type_id)
    template_data = db.get_report_type_template_bytes_new(type_id)
    if not template_data:
        raise HTTPException(status_code=404, detail="양식 파일을 찾을 수 없습니다.")

    # ai_provider가 없거나 해당 AI의 키가 없어도 결정론적 폴백(fill_field_values_deterministic)으로
    # 항상 생성이 가능하다 — 레거시(routers/v1_api.py)가 AI 미연결 시에도 report_generator.generate()로
    # 단순 치환 보고서를 만들어내던 것과 동일한 보장.
    api_key, aws_credentials = (None, None)
    if ai_provider:
        api_key, aws_credentials = _resolve_api_key(ai_provider, aws_cred)

    analysis_result = json.loads(incident.get("analysis_result") or "{}")
    latest_synthesis = db.get_latest_synthesis_new(type_id)
    synthesis = latest_synthesis["content"] if latest_synthesis else None

    # log_filename/ai_provider/created_at/server_metrics, rag_context는 AI가 추측할 수 없는
    # 결정론적 값이므로 "이미 알고 있는 값"으로 프롬프트에 전달한다 (AI에게 문자열 치환을
    # 맡기지 않고, 처음부터 정확한 값을 주고 필요한 항목에 그대로 쓰도록 함).
    try:
        rag_context = json.loads(incident.get("rag_context") or "[]")
    except (TypeError, ValueError):
        rag_context = []
    
    incident_meta = {
        "log_filename": incident.get("log_filename", ""),
        "ai_provider": incident.get("ai_provider", ""),
        "created_at": incident.get("created_at", ""),
        "server_metrics": incident.get("server_metrics", ""),
        "rag_context": rag_context,
    }

    field_usage = report_type.get("requirements", [])
    audience = report_type.get("audience", "general")
    filled_by = "deterministic"
    if ai_provider and api_key:
        try:
            result = report_content_filler_new.fill_field_values_new(
                report_type["name"], field_usage, synthesis,
                analysis_result, incident_meta, ai_provider, api_key,
                aws_credentials=aws_credentials, audience=audience,
            )
            filled_by = "ai"
        except Exception as e:
            logger.warning(
                "[report_management_new] AI 채우기 실패, 결정론적 폴백으로 전환 (provider=%s): %s",
                ai_provider, e,
            )
            result = report_content_filler_new.fill_field_values_deterministic(
                field_usage, analysis_result, incident_meta,
            )
    else:
        result = report_content_filler_new.fill_field_values_deterministic(
            field_usage, analysis_result, incident_meta,
        )
    # logger.info("[report_management_new] test_generate_report result (filled_by=%s): %s", filled_by, result)

    field_values = result.get("field_values", [])
    table_rows = result.get("table_rows", [])
    table_fields_ordered = used_table_fields(field_usage)
    table_columns = [f.get("label") or f["field"] for f in table_fields_ordered]
    # 표에 캐노니컬 필드가 없는 "빈 열"이 섞여 있어도 값이 엉뚱한 물리적 열에 들어가지 않도록,
    # table_rows의 각 열이 실제 몇 번째 물리적 열에 대응하는지도 함께 넘긴다.
    table_column_indices = [f.get("table_column_index", i) for i, f in enumerate(table_fields_ordered)]

    # use_template_file은 "템플릿을 쓸지 말지"가 아니라 순수하게 출력 포맷(docx/pdf)만 정한다 —
    # 두 포맷 모두 항상 등록된 템플릿을 사용한다. docx는 원본 파일 그대로 서식을 보존해 채우고,
    # pdf는 (docx 서식을 그대로 재현하려면 LibreOffice 같은 외부 변환기가 필요하므로) 레거시
    # report_generator.py/report_file_generator.py:_to_pdf와 동일하게 템플릿을 텍스트로 평탄화해
    # {{field}}를 치환한 뒤 자체 PDF 레이아웃 엔진으로 그린다.
    if use_template_file:
        # 원본 양식이 docx인 경우에만 서식 보존 채우기 시도, 아니면 신규 docx 생성으로 폴백
        template_bytes = (
            template_data["file_bytes"] if "wordprocessingml" in template_data["file_mime"] else None
        )
        file_bytes, file_mime = report_file_generator.generate(
            field_values, table_rows, table_columns, _DOCX_MIME, template_bytes=template_bytes,
            title=report_type["name"], table_column_indices=table_column_indices,
        )
        ext = ".docx"
    else:
        template_text = report_parser.parse(template_data["file_bytes"], template_data["filename"])
        table_field_keys = [f["field"] for f in table_fields_ordered]

        logger.info("Parsed template text: %s", template_text);

        file_bytes, file_mime = report_file_generator.generate(
            field_values, table_rows, table_columns, "application/pdf", title=report_type["name"],
            template_text=template_text, table_field_keys=table_field_keys,
        )
        ext = ".pdf"

    filename = f"{report_type['name']}_테스트{ext}"
    encoded = quote(filename, safe="")
    return Response(
        content=file_bytes,
        media_type=file_mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )
