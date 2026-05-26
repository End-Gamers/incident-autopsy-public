import io
import json
import logging
import os
import re
from contextlib import asynccontextmanager

logging.basicConfig(
    level=logging.DEBUG if os.getenv("DEBUG") else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

import docx
import openpyxl

from dotenv import load_dotenv
from fastapi import Cookie, FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from db.sqlite_repo import SQLiteRepo
from services.ai_dispatcher import AIDispatcher
from services.log_parser import LogParser
from services.report_generator import ReportGenerator
from services.settings_service import SettingsService
from services.aws_credentials_service import AwsCredentialsService
from routers import incident, report, rca, improvement, dashboard

load_dotenv()

# ── 보안 미들웨어 ──────────────────────────────────────────────────────────────
# 공격자가 .env, 설정 파일, 관리 경로 등을 무작위 스캔하는 것을 차단한다.

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest
from starlette.responses import Response as StarletteResponse

_BLOCK_PATTERNS = re.compile(
    r"(\.(env|git|aws|ssh|docker|config|htaccess|htpasswd|npmrc|pyc|pem|key|crt|pfx|p12|bak|swp|DS_Store)"
    r"|/etc/|/proc/|/sys/|wp-admin|wp-login|phpmyadmin|\.php$|xmlrpc|actuator|\.well-known/acme"
    r"|/server-status|/server-info|/__debug__|/admin/)",
    re.IGNORECASE,
)


class SecurityMiddleware(BaseHTTPMiddleware):
    """알려진 공격 패턴 경로를 차단하고 정의되지 않은 /api/ 경로 접근을 기록하는 미들웨어"""

    async def dispatch(self, request: StarletteRequest, call_next):
        """요청 경로를 검사하여 악성 스캔을 차단한다."""
        path = request.url.path
        if _BLOCK_PATTERNS.search(path):
            logging.getLogger("security").warning(
                "차단된 요청: %s %s (from %s)",
                request.method, path, request.client.host if request.client else "unknown",
            )
            return StarletteResponse(status_code=404)
        return await call_next(request)


db = SQLiteRepo()
log_parser = LogParser()
ai_dispatcher = AIDispatcher()
report_generator = ReportGenerator()
settings_service = SettingsService(db)
aws_cred_service = AwsCredentialsService()

_AWS_CRED_COOKIE = "aws_cred"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작 시 DB를 초기화한다."""
    db.init_db()
    yield


app = FastAPI(title="incident-autopsy", lifespan=lifespan)
app.add_middleware(SecurityMiddleware)
app.mount("/static", StaticFiles(directory="static"), name="static")

app.include_router(incident.router)
app.include_router(report.router)
app.include_router(rca.router)
app.include_router(improvement.router)
app.include_router(dashboard.router)


# ── 루트 ──

@app.get("/")
def index():
    """루트 경로 접근 시 메인 화면(index.html)을 반환한다."""
    return FileResponse(
        "static/index.html",
        headers={"Cache-Control": "no-store"},
    )


# ── 로그 분석 ──

@app.post("/api/analyze")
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
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="선택한 AI의 API 키가 등록되지 않았습니다. 관리 탭에서 키를 등록하세요.",
        )

    file_content = await file.read()
    try:
        log_content = log_parser.parse(file_content, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    from integrations.slack import SlackNotifier
    import uuid as _uuid
    _incident_id = str(_uuid.uuid4())
    SlackNotifier().notify_analysis_started(_incident_id, file.filename)

    try:
        analysis_result = ai_dispatcher.dispatch(
            ai_provider, log_content, api_key, aws_credentials=aws_credentials
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"AI 분석 중 오류가 발생했습니다. API 키를 확인하거나 다시 시도해주세요. ({e})",
        )

    SlackNotifier().notify_analysis_complete(_incident_id, analysis_result.get("cause", ""))

    report_content = report_generator.generate(analysis_result, file.filename, ai_provider)

    return {
        "status": "completed",
        "ai_provider": ai_provider,
        "log_filename": file.filename,
        "analysis_result": analysis_result,
        "report_content": report_content,
    }


# ── 이력 ──

@app.get("/api/reports")
def get_reports():
    """저장된 장애 분석 이력 목록을 최신순으로 반환한다 (생성된 보고서 건수 포함)."""
    return db.get_incidents()


@app.get("/api/reports/{report_id}")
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


@app.post("/api/reports")
def save_report(body: dict):
    """분석 완료된 결과를 이력으로 저장하고 생성된 ID를 반환한다.

    Args:
        body: log_filename, ai_provider, analysis_result, report_content
    """
    incident_id = db.create_incident({
        "log_filename": body["log_filename"],
        "ai_provider": body["ai_provider"],
        "status": "completed",
        "analysis_result": body.get("analysis_result"),
        "report_content": body.get("report_content"),
    })
    return {"id": incident_id}


# ── 생성된 보고서 ──

@app.post("/api/reports/{report_id}/generated")
def generate_report(report_id: str, body: dict):
    """특정 이력에 대해 보고서 타입을 선택하여 보고서를 생성한다.

    Args:
        report_id: 장애 이력 UUID
        body: report_type_id
    """
    incident = db.get_incident(report_id)
    if not incident:
        raise HTTPException(status_code=404, detail="이력을 찾을 수 없습니다.")

    report_type = db.get_report_type(body["report_type_id"])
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


@app.get("/api/reports/{report_id}/generated/{gen_id}")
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


@app.delete("/api/reports/{report_id}/generated/{gen_id}")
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


# ── 설정 ──

@app.get("/api/settings")
def get_settings():
    """저장된 AI API 키 목록을 마스킹 처리하여 반환한다."""
    return settings_service.get_settings()


@app.post("/api/settings/validate")
def validate_api_key(body: dict):
    """특정 AI 제공사의 API 키 유효성을 검사한다.

    Args:
        body: provider (AI 제공사 식별자), api_key (검사할 키)
    """
    provider = body.get("provider")
    api_key = body.get("api_key", "").strip()
    if not api_key:
        return {"valid": False, "error": "API 키를 입력해 주세요."}
    try:
        if provider == "claude":
            import anthropic
            anthropic.Anthropic(api_key=api_key).models.list()
        elif provider == "openai":
            from openai import OpenAI
            OpenAI(api_key=api_key).models.list()
        elif provider == "grok":
            from openai import OpenAI
            OpenAI(api_key=api_key, base_url="https://api.x.ai/v1").models.list()
        elif provider == "groq":
            from groq import Groq
            Groq(api_key=api_key).models.list()
        elif provider == "bedrock":
            import boto3
            boto3.client(
                "bedrock",
                region_name=os.getenv("AWS_REGION", "us-east-1"),
            ).list_foundation_models()
        elif provider == "gemini":
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            list(genai.list_models())
        else:
            return {"valid": False, "error": "지원하지 않는 제공사입니다."}
        return {"valid": True}
    except Exception as e:
        return {"valid": False, "error": str(e)}


@app.post("/api/settings")
def save_settings(body: dict):
    """AI API 키를 저장한다. 빈 값이면 해당 키를 변경하지 않는다."""
    settings_service.save_settings(body)
    available = settings_service.get_available_providers()
    return {"ok": True, "available_providers": available}


# ── 보고서 타입 ──

@app.get("/api/report-types")
def get_report_types():
    """등록된 보고서 타입 목록을 반환한다."""
    return db.get_report_types()


@app.post("/api/report-types")
async def create_report_type(file: UploadFile = File(...)):
    """보고서 양식 파일을 업로드하여 보고서 타입을 등록한다.

    Args:
        file: 업로드된 보고서 양식 파일 (.md, .txt, .docx)
    """
    import io
    import docx

    allowed = {".md", ".txt", ".docx", ".xlsx"}
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=".md, .txt, .docx, .xlsx 파일만 업로드 가능합니다.")

    content = await file.read()

    if ext == ".docx":
        doc = docx.Document(io.BytesIO(content))
        text = "\n".join(p.text for p in doc.paragraphs)
    elif ext == ".xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        lines = []
        for sheet in wb.worksheets:
            for row in sheet.iter_rows(values_only=True):
                line = "\t".join(str(c) if c is not None else "" for c in row)
                if line.strip():
                    lines.append(line)
        text = "\n".join(lines)
    else:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            text = content.decode("cp949", errors="replace")

    type_id = db.create_report_type(file.filename, text)
    return {"id": type_id, "name": file.filename}


@app.get("/api/report-types/{type_id}")
def get_report_type(type_id: str):
    """특정 보고서 타입의 상세 내용을 반환한다 (template_content 포함).

    Args:
        type_id: 타입 UUID
    """
    report_type = db.get_report_type(type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    return report_type


@app.delete("/api/report-types/{type_id}")
def delete_report_type(type_id: str):
    """보고서 타입을 삭제한다.

    Args:
        type_id: 타입 UUID
    """
    if not db.get_report_type(type_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    db.delete_report_type(type_id)
    return {"ok": True}


# ── 사용 가능한 AI 제공사 ──

@app.get("/api/available-providers")
def get_available_providers(
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """API 키가 등록된 AI 제공사 목록을 반환한다. Bedrock은 쿠키 자격증명도 허용한다."""
    providers = settings_service.get_available_providers()
    if aws_cred and "bedrock" not in providers:
        try:
            aws_cred_service.decrypt(aws_cred)
            providers.append("bedrock")
        except Exception:
            pass
    return providers


# ── AWS 임시 자격증명 (쿠키) ──

@app.post("/api/aws-credentials")
def save_aws_credentials(body: dict, response: Response):
    """AWS 임시 자격증명을 암호화하여 HTTP-only 쿠키에 저장한다.

    Args:
        body: access_key_id, secret_access_key, session_token (선택)
    """
    access_key_id = body.get("access_key_id", "").strip()
    secret_access_key = body.get("secret_access_key", "").strip()
    session_token = body.get("session_token", "").strip()

    if not access_key_id or not secret_access_key:
        raise HTTPException(
            status_code=400,
            detail="access_key_id와 secret_access_key는 필수입니다.",
        )

    encrypted = aws_cred_service.encrypt({
        "access_key_id": access_key_id,
        "secret_access_key": secret_access_key,
        "session_token": session_token,
    })
    response.set_cookie(
        key=_AWS_CRED_COOKIE,
        value=encrypted,
        httponly=True,
        samesite="strict",
        max_age=43200,  # 12시간 (MFA 세션 유효기간과 동일)
    )
    masked = (
        access_key_id[:4] + "****" + access_key_id[-4:]
        if len(access_key_id) > 8
        else "****"
    )
    return {"ok": True, "masked_key_id": masked}


@app.get("/api/aws-credentials/status")
def get_aws_credentials_status(
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """현재 브라우저의 AWS 자격증명 쿠키 존재 여부와 마스킹된 키 ID를 반환한다."""
    if not aws_cred:
        return {"set": False}
    try:
        creds = aws_cred_service.decrypt(aws_cred)
        key_id = creds.get("access_key_id", "")
        masked = (
            key_id[:4] + "****" + key_id[-4:]
            if len(key_id) > 8
            else "****"
        )
        return {"set": True, "masked_key_id": masked}
    except Exception:
        return {"set": False}


@app.delete("/api/aws-credentials")
def clear_aws_credentials(response: Response):
    """AWS 자격증명 쿠키를 삭제한다."""
    response.delete_cookie(_AWS_CRED_COOKIE, samesite="strict")
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
