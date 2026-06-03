"""v1 API 라우터 — 동기 분석 / 이력 / 설정 / 보고서 타입 / AWS 자격증명."""
from __future__ import annotations

import io
import json
import logging
import os
import uuid as _uuid

logger = logging.getLogger(__name__)

import docx
import openpyxl

from fastapi import APIRouter, Cookie, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel

from db.sqlite_repo import SQLiteRepo
from integrations.slack import SlackNotifier
from services.ai_dispatcher import AIDispatcher
from services.aws_credentials_service import AwsCredentialsService
from services.log_parser import LogParser
from services.report_generator import ReportGenerator
from services.report_parser import ReportParser
from services.report_type_analyzer import ReportTypeAnalyzer
from services.settings_service import SettingsService

router = APIRouter(tags=["v1"])

db = SQLiteRepo()
log_parser = LogParser()
ai_dispatcher = AIDispatcher()
report_generator = ReportGenerator()
report_parser = ReportParser()
report_type_analyzer = ReportTypeAnalyzer()
settings_service = SettingsService(db)
aws_cred_service = AwsCredentialsService()

_AWS_CRED_COOKIE = "aws_cred"
_AWS_CRED_MAX_AGE = 43200  # 12시간 (MFA 세션 유효기간과 동일)


def _mask_key(key: str) -> str:
    """키 ID 앞 4자·뒤 4자만 보이고 나머지를 마스킹한다."""
    return (key[:4] + "****" + key[-4:]) if len(key) > 8 else "****"


# ── Pydantic 요청 모델 ──────────────────────────────────────────────────────

class SaveReportBody(BaseModel):
    """v1 보고서 저장 요청 바디"""
    log_filename: str
    ai_provider: str
    analysis_result: dict | None = None
    report_content: str | None = None
    past_incidents: list | None = None


class GenerateReportBody(BaseModel):
    """보고서 생성 요청 바디"""
    report_type_id: str


class ValidateApiKeyBody(BaseModel):
    """API 키 유효성 검사 요청 바디"""
    provider: str
    api_key: str = ""


class AwsCredentialsBody(BaseModel):
    """AWS 임시 자격증명 저장 요청 바디"""
    access_key_id: str
    secret_access_key: str
    session_token: str = ""


# ── 로그 분석 ──────────────────────────────────────────────────────────────

@router.post("/api/analyze")
async def analyze(
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """로그 파일을 업로드받아 AI 분석을 실행하고 결과를 반환한다. 저장은 하지 않는다.

    Args:
        file: 업로드된 로그 파일 (.log, .txt)
        ai_provider: 사용할 AI 제공사 식별자
        aws_cred: Bedrock 임시 자격증명 암호화 쿠키 (자동 주입)
    """
    # Bedrock: 쿠키 자격증명 우선, 없으면 환경변수 폴백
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
    # Bedrock은 EC2 IAM Role로도 동작 가능하므로 api_key 없어도 허용
    if not api_key and ai_provider != "bedrock":
        raise HTTPException(
            status_code=400,
            detail="선택한 AI의 API 키가 등록되지 않았습니다. 관리 탭에서 키를 등록하세요.",
        )

    file_content = await file.read()
    try:
        log_content = log_parser.parse(file_content, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    incident_id = str(_uuid.uuid4())
    notifier = SlackNotifier()
    notifier.notify_analysis_started(incident_id, file.filename)

    try:
        analysis_result = ai_dispatcher.dispatch(
            ai_provider, log_content, api_key, aws_credentials=aws_credentials
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"AI 분석 중 오류가 발생했습니다. API 키를 확인하거나 다시 시도해주세요. ({e})",
        )

    notifier.notify_analysis_complete(incident_id, analysis_result.get("cause", ""))

    report_content = report_generator.generate(analysis_result, file.filename, ai_provider)

    # RAG: 분석 결과로 유사 과거 조치 이력 검색 (실패해도 분석 결과에 영향 없음)
    past_incidents = None
    try:
        from services.rag_service import search_similar_incidents
        past_incidents = search_similar_incidents(analysis_result)
    except Exception as _rag_err:
        logger.debug("[analyze] RAG 검색 스킵: %s", _rag_err)

    return {
        "status": "completed",
        "ai_provider": ai_provider,
        "log_filename": file.filename,
        "analysis_result": analysis_result,
        "report_content": report_content,
        "past_incidents": past_incidents,
    }


# ── 이력 ──────────────────────────────────────────────────────────────────

@router.get("/api/reports")
def get_reports():
    """저장된 장애 분석 이력 목록을 최신순으로 반환한다 (생성된 보고서 건수 포함)."""
    return db.get_incidents()


@router.get("/api/reports/{report_id}")
def get_report(report_id: str):
    """특정 장애 분석 이력 상세와 생성된 보고서 목록을 반환한다.

    Args:
        report_id: 이력 UUID
    """
    incident = db.get_incident(report_id)
    if not incident:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")

    if incident.get("analysis_result"):
        incident["analysis_result"] = json.loads(incident["analysis_result"])

    incident["generated_reports"] = db.get_generated_reports(report_id)
    return incident


@router.post("/api/reports")
def save_report(body: SaveReportBody):
    """분석 완료된 결과를 이력으로 저장하고 생성된 ID를 반환한다.

    Args:
        body: log_filename, ai_provider, analysis_result, report_content
    """
    incident_id = db.create_incident({
        "log_filename": body.log_filename,
        "ai_provider": body.ai_provider,
        "status": "completed",
        "analysis_result": body.analysis_result,
        "report_content": body.report_content,
        "rag_context": json.dumps(body.past_incidents, ensure_ascii=False)
                       if body.past_incidents else None,
    })
    return {"id": incident_id}


# ── 생성된 보고서 ──────────────────────────────────────────────────────────

@router.post("/api/reports/{report_id}/generated")
def generate_report(report_id: str, body: GenerateReportBody):
    """특정 이력에 대해 보고서 타입을 선택하여 보고서를 생성한다.

    Args:
        report_id: 장애 이력 UUID
        body: report_type_id
    """
    incident = db.get_incident(report_id)
    if not incident:
        raise HTTPException(status_code=404, detail="이력을 찾을 수 없습니다.")

    report_type = db.get_report_type(body.report_type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="보고서 타입을 찾을 수 없습니다.")

    analysis_result = json.loads(incident["analysis_result"]) if incident.get("analysis_result") else {}
    content = report_generator.generate(
        analysis_result,
        incident["log_filename"],
        incident["ai_provider"],
        template=report_type["template_content"],
    )

    return db.create_generated_report(
        report_id,
        report_type["id"],
        report_type["name"],
        content,
    )


@router.get("/api/reports/{report_id}/generated/{gen_id}")
def get_generated_report(report_id: str, gen_id: str):
    """생성된 특정 보고서의 내용을 반환한다.

    Args:
        report_id: 장애 이력 UUID
        gen_id: 생성된 보고서 UUID
    """
    report = db.get_generated_report(report_id, gen_id)
    if not report:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    return report


@router.delete("/api/reports/{report_id}/generated/{gen_id}")
def delete_generated_report(report_id: str, gen_id: str):
    """생성된 보고서를 삭제한다.

    Args:
        report_id: 장애 이력 UUID
        gen_id: 생성된 보고서 UUID
    """
    report = db.get_generated_report(report_id, gen_id)
    if not report:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    db.delete_generated_report(gen_id)
    return {"ok": True}


@router.get("/api/reports/{report_id}/log/download")
def download_log(report_id: str):
    """특정 이력의 원본 로그 파일을 다운로드한다.

    Args:
        report_id: 이력 UUID
    """
    from urllib.parse import quote
    row = db.get_incident_log_bytes(report_id)
    if not row or not row.get("log_file_bytes"):
        raise HTTPException(status_code=404, detail="저장된 로그 파일이 없습니다.")
    filename = row["log_filename"] or "log.txt"
    encoded = quote(filename, safe="")
    return Response(
        content=row["log_file_bytes"],
        media_type=row.get("log_file_mime") or "text/plain",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/api/reports/{report_id}/generated/{gen_id}/download")
def download_generated_report(report_id: str, gen_id: str):
    """생성된 보고서 파일을 다운로드한다. 파일 바이트가 없으면 텍스트로 폴백한다.

    Args:
        report_id: 장애 이력 UUID
        gen_id: 생성된 보고서 UUID
    """
    import re as _re
    from urllib.parse import quote
    row = db.get_generated_report_bytes(gen_id)
    if not row:
        raise HTTPException(status_code=404, detail="보고서를 찾을 수 없습니다.")

    report_title = ""
    slug = _re.sub(r'[\\/:*?"<>|]', "", report_title)
    slug = _re.sub(r"\s+", " ", slug).strip()[:40]
    base_name = slug if slug else (row.get("report_type_name") or "보고서")

    if row.get("file_bytes"):
        ext = row.get("file_ext") or ".txt"
        filename = f"{base_name}{ext}"
        mime = row.get("file_mime") or "text/plain; charset=utf-8"
        content_bytes = row["file_bytes"]
    else:
        report = db.get_generated_report(report_id, gen_id)
        if not report:
            raise HTTPException(status_code=404, detail="보고서를 찾을 수 없습니다.")
        filename = f"{base_name}.txt"
        mime = "text/plain; charset=utf-8"
        content_bytes = (report.get("content") or "").encode("utf-8")

    encoded = quote(filename, safe="")
    return Response(
        content=content_bytes,
        media_type=mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.delete("/api/reports/{report_id}")
def delete_incident(report_id: str):
    """장애 분석 이력과 연관된 생성 보고서를 삭제한다.

    Args:
        report_id: 장애 이력 UUID
    """
    incident = db.get_incident(report_id)
    if not incident:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    db.delete_incident(report_id)
    return {"ok": True}


# ── 설정 ──────────────────────────────────────────────────────────────────

@router.get("/api/settings")
def get_settings():
    """저장된 AI API 키 목록을 마스킹 처리하여 반환한다."""
    return settings_service.get_settings()


@router.post("/api/settings/validate")
def validate_api_key(body: ValidateApiKeyBody):
    """특정 AI 제공사의 API 키 유효성을 검사한다.

    Args:
        body: provider (AI 제공사 식별자), api_key (검사할 키)
    """
    api_key = body.api_key.strip()
    if not api_key:
        return {"valid": False, "error": "API 키를 입력해 주세요."}
    try:
        if body.provider == "claude":
            import anthropic
            anthropic.Anthropic(api_key=api_key).models.list()
        elif body.provider == "openai":
            from openai import OpenAI
            OpenAI(api_key=api_key).models.list()
        elif body.provider == "grok":
            from openai import OpenAI
            OpenAI(api_key=api_key, base_url="https://api.x.ai/v1").models.list()
        elif body.provider == "groq":
            from groq import Groq
            Groq(api_key=api_key).models.list()
        elif body.provider == "bedrock":
            region = os.getenv("BEDROCK_REGION", os.getenv("AWS_REGION", "us-east-1"))
            if api_key.startswith("ABSK"):
                import httpx as _httpx
                resp = _httpx.post(
                    f"https://bedrock-runtime.{region}.amazonaws.com/model/us.anthropic.claude-sonnet-4-6/converse",
                    headers={"Authorization": f"Basic {api_key}", "Content-Type": "application/json"},
                    json={"messages": [{"role": "user", "content": [{"text": "hi"}]}], "inferenceConfig": {"maxTokens": 1}},
                    timeout=30,
                )
                if resp.status_code in (401, 403):
                    raise Exception("API 키가 유효하지 않습니다.")
                resp.raise_for_status()
            else:
                import boto3
                boto3.client("bedrock", region_name=region).list_foundation_models()
        elif body.provider == "gemini":
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            list(genai.list_models())
        else:
            return {"valid": False, "error": "지원하지 않는 제공사입니다."}
        return {"valid": True}
    except Exception as e:
        return {"valid": False, "error": str(e)}


@router.post("/api/settings")
def save_settings(body: dict[str, str]):
    """AI API 키를 저장한다. 빈 값이면 해당 키를 변경하지 않는다."""
    settings_service.save_settings(body)
    available = settings_service.get_available_providers()
    return {"ok": True, "available_providers": available}


# ── 보고서 타입 ────────────────────────────────────────────────────────────

@router.get("/api/report-types")
def get_report_types():
    """등록된 보고서 타입 목록을 반환한다."""
    return db.get_report_types()


_MIME_MAP = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


@router.post("/api/report-types")
async def create_report_type(
    name: str = Form(...),
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """보고서 양식 파일을 업로드하여 AI로 분석하고 보고서 타입을 등록한다.

    Args:
        name: 보고서 타입명 (사용자 입력)
        file: 빈 양식 파일 (.md, .txt, .docx, .xlsx)
        ai_provider: 분석에 사용할 AI 제공사 식별자
        aws_cred: Bedrock 임시 자격증명 쿠키 (자동 주입)
    """
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="보고서 타입명을 입력해주세요.")
    if db.get_type_name_exists(name):
        raise HTTPException(status_code=400, detail="이미 존재하는 보고서 타입명입니다.")
    if not ai_provider:
        raise HTTPException(status_code=400, detail="AI를 선택해주세요.")

    aws_credentials = None
    if ai_provider == "bedrock" and aws_cred:
        try:
            aws_credentials = aws_cred_service.decrypt(aws_cred)
        except Exception:
            pass

    api_key = settings_service.get_api_key(ai_provider)
    if not api_key and not aws_credentials:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    file_bytes = await file.read()
    ext = os.path.splitext(file.filename)[1].lower()
    file_mime = _MIME_MAP.get(ext, "application/octet-stream")

    try:
        text = report_parser.parse(file_bytes, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        analysis = report_type_analyzer.analyze_template(
            text, ai_provider, api_key, aws_credentials=aws_credentials
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"보고서 분석 중 오류가 발생했습니다. ({e})")

    if analysis.get("notes") == "분석 실패":
        raise HTTPException(status_code=500, detail="AI가 양식을 분석하지 못했습니다. 다시 시도해주세요.")

    if not analysis.get("is_blank_form", True):
        raise HTTPException(
            status_code=400,
            detail="내용이 입력된 파일은 등록할 수 없습니다. 빈 양식 파일을 업로드해주세요.",
        )

    type_id, _ = db.create_report_type_with_template(
        name, file_bytes, file_mime, file.filename, analysis
    )
    result: dict = {"id": type_id, "name": name}
    if not analysis.get("requirements"):
        result["warning"] = "AI가 요구사항 항목을 추출하지 못했습니다. 완료 보고서 등록 후 종합 분석을 실행하세요."
    return result


@router.get("/api/report-types/{type_id}")
def get_report_type(type_id: str):
    """보고서 타입 상세를 반환한다 (형식 파일 분석 + 완료 보고서 + 종합 분석 포함).

    Args:
        type_id: 타입 UUID
    """
    report_type = db.get_report_type(type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")

    template = db.get_template_by_type(type_id)
    completed = db.get_completed_reports(type_id)
    synthesis_list = db.get_synthesis_history(type_id)

    return {
        "id": report_type["id"],
        "name": report_type["name"],
        "template": template,
        "completed_reports": completed,
        "synthesis_latest": synthesis_list[0]["content"] if synthesis_list else None,
        "synthesis_count": len(synthesis_list),
        "synthesis_history": synthesis_list,
    }


@router.delete("/api/report-types/{type_id}")
def delete_report_type(type_id: str):
    """보고서 타입을 삭제한다.

    Args:
        type_id: 타입 UUID
    """
    if not db.get_report_type(type_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    db.delete_report_type(type_id)
    return {"ok": True}


# ── 사용 가능한 AI 제공사 ──────────────────────────────────────────────────

@router.get("/api/available-providers")
def get_available_providers(
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """API 키가 등록된 AI 제공사 목록을 반환한다. Bedrock은 쿠키·IAM Role도 허용한다."""
    providers = settings_service.get_available_providers()
    if "bedrock" not in providers:
        # MFA 쿠키가 있으면 추가
        if aws_cred:
            try:
                aws_cred_service.decrypt(aws_cred)
                providers.append("bedrock")
            except Exception:
                pass
        else:
            # EC2 IAM Role 환경 감지 — 인스턴스 메타데이터 조회 (169.254.169.254)
            try:
                import urllib.request
                req = urllib.request.Request(
                    "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
                    headers={"X-aws-ec2-metadata-token-ttl-seconds": "10"},
                )
                urllib.request.urlopen(req, timeout=0.3)
                providers.append("bedrock")
            except Exception:
                pass
    return providers


# ── AWS 임시 자격증명 (쿠키) ──────────────────────────────────────────────

@router.post("/api/aws-credentials")
def save_aws_credentials(body: AwsCredentialsBody, response: Response):
    """AWS 임시 자격증명을 암호화하여 HTTP-only 쿠키에 저장한다.

    Args:
        body: access_key_id, secret_access_key, session_token (선택)
    """
    encrypted = aws_cred_service.encrypt({
        "access_key_id": body.access_key_id,
        "secret_access_key": body.secret_access_key,
        "session_token": body.session_token,
    })
    response.set_cookie(
        key=_AWS_CRED_COOKIE,
        value=encrypted,
        httponly=True,
        samesite="strict",
        max_age=_AWS_CRED_MAX_AGE,
    )
    return {"ok": True, "masked_key_id": _mask_key(body.access_key_id)}


@router.get("/api/aws-credentials/status")
def get_aws_credentials_status(
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """현재 브라우저의 AWS 자격증명 쿠키 존재 여부와 마스킹된 키 ID를 반환한다."""
    if not aws_cred:
        return {"set": False}
    try:
        creds = aws_cred_service.decrypt(aws_cred)
        return {"set": True, "masked_key_id": _mask_key(creds.get("access_key_id", ""))}
    except Exception:
        return {"set": False}


@router.delete("/api/aws-credentials")
def clear_aws_credentials(response: Response):
    """AWS 자격증명 쿠키를 삭제한다."""
    response.delete_cookie(_AWS_CRED_COOKIE, samesite="strict")
    return {"ok": True}
