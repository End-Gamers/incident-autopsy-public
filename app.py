import json
import logging
import os
import re
from contextlib import asynccontextmanager

import httpx

logging.basicConfig(
    level=logging.DEBUG if os.getenv("DEBUG") else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest
from starlette.responses import Response as StarletteResponse

from db.sqlite_repo import SQLiteRepo
from services.report_parser import ReportParser
from services.report_type_analyzer import ReportTypeAnalyzer
from services.settings_service import SettingsService
from routers import incident, report, rca, improvement, dashboard, resolution
from routers.v1_api import router as v1_router

load_dotenv()

# ── 보안 미들웨어 ──────────────────────────────────────────────────────────────
# 공격자가 .env, 설정 파일, 관리 경로 등을 무작위 스캔하는 것을 차단한다.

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


# Bedrock 네이티브 API 키 검증 시 사용하는 모델 ID
_BEDROCK_MODEL_ID = "us.anthropic.claude-sonnet-4-6"

db = SQLiteRepo()
report_parser = ReportParser()
report_type_analyzer = ReportTypeAnalyzer()
settings_service = SettingsService(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작 시 DB를 초기화한다."""
    db.init_db()
    yield


app = FastAPI(title="incident-autopsy", lifespan=lifespan)
app.add_middleware(SecurityMiddleware)
app.mount("/static", StaticFiles(directory="static"), name="static")

app.include_router(v1_router)
app.include_router(incident.router)
app.include_router(report.router)
app.include_router(rca.router)
app.include_router(improvement.router)
app.include_router(resolution.router)
app.include_router(dashboard.router)


@app.get("/")
def index():
    """루트 경로 접근 시 메인 화면(index.html)을 반환한다."""
    return FileResponse(
        "static/index.html",
        headers={"Cache-Control": "no-store"},
    )


# ── 보고서 타입 (신규 라우트) ──
MIME_MAP = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


@app.get("/api/report-types")
def get_report_types():
    """등록된 보고서 타입 목록을 반환한다 (형식 파일명 포함)."""
    return db.get_report_types()


@app.post("/api/report-types")
async def create_report_type(
    name: str = Form(...),
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
):
    """보고서 양식 파일을 업로드하여 AI로 분석하고 보고서 타입을 등록한다.

    Args:
        name: 보고서 타입명 (사용자 입력)
        file: 빈 양식 파일 (.md, .txt, .docx, .xlsx)
        ai_provider: 분석에 사용할 AI 제공사 식별자
    """
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="보고서 타입명을 입력해주세요.")
    if db.get_type_name_exists(name):
        raise HTTPException(status_code=400, detail="이미 존재하는 보고서 타입명입니다.")
    if not ai_provider:
        raise HTTPException(status_code=400, detail="AI를 선택해주세요.")

    api_key = settings_service.get_api_key(ai_provider)
    if not api_key:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    file_bytes = await file.read()
    ext = os.path.splitext(file.filename)[1].lower()
    file_mime = MIME_MAP.get(ext, "application/octet-stream")

    try:
        text = report_parser.parse(file_bytes, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        analysis = report_type_analyzer.analyze_template(text, ai_provider, api_key)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"보고서 분석 중 오류가 발생했습니다. ({e})")

    if not analysis.get("is_blank_form", True):
        raise HTTPException(
            status_code=400,
            detail="내용이 입력된 파일은 등록할 수 없습니다. 빈 양식 파일을 업로드해주세요.",
        )

    type_id, _ = db.create_report_type_with_template(
        name, file_bytes, file_mime, file.filename, analysis
    )
    return {"id": type_id, "name": name}


@app.get("/api/report-types/{type_id}")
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


@app.patch("/api/report-types/{type_id}/name")
def update_report_type_name(type_id: str, body: dict):
    """보고서 타입명을 수정한다.

    Args:
        type_id: 타입 UUID
        body: {"name": "새 타입명"}
    """
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="타입명을 입력해주세요.")
    if db.get_type_name_exists(name, exclude_id=type_id):
        raise HTTPException(status_code=400, detail="이미 존재하는 보고서 타입명입니다.")
    if not db.update_report_type_name(type_id, name):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    return {"ok": True, "name": name}


@app.delete("/api/report-types/{type_id}")
def delete_report_type(type_id: str):
    """보고서 타입과 연결된 모든 데이터를 삭제한다.

    Args:
        type_id: 타입 UUID
    """
    if not db.get_report_type(type_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    db.delete_report_type(type_id)
    return {"ok": True}


@app.get("/api/report-types/{type_id}/template/download")
def download_template(type_id: str):
    """보고서 형식 파일을 다운로드한다.

    Args:
        type_id: 타입 UUID
    """
    from fastapi.responses import Response
    data = db.get_template_bytes(type_id)
    if not data:
        raise HTTPException(status_code=404, detail="형식 파일을 찾을 수 없습니다.")
    return Response(
        content=data["file_bytes"],
        media_type=data["file_mime"],
        headers={"Content-Disposition": f'attachment; filename="{data["filename"]}"'},
    )


@app.post("/api/report-types/{type_id}/completed-reports")
async def create_completed_report(
    type_id: str,
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
):
    """완료 보고서를 업로드하고 AI로 분석한 뒤 종합 분석을 갱신한다.

    Args:
        type_id: 보고서 타입 UUID
        file: 작성된 완료 보고서 파일
        ai_provider: 분석에 사용할 AI 제공사 식별자
    """
    report_type = db.get_report_type(type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")

    api_key = settings_service.get_api_key(ai_provider)
    if not api_key:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    file_bytes = await file.read()
    ext = os.path.splitext(file.filename)[1].lower()
    file_mime = MIME_MAP.get(ext, "application/octet-stream")

    try:
        text = report_parser.parse(file_bytes, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    template = db.get_template_by_type(type_id)
    template_analysis = template["analysis"] if template else {}

    try:
        analysis = report_type_analyzer.analyze_completed_report(
            text, report_type["name"], template_analysis, ai_provider, api_key
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"완료 보고서 분석 중 오류가 발생했습니다. ({e})")

    is_mismatched = bool(analysis.get("is_mismatched", False))
    record = db.create_completed_report(
        type_id, file.filename, file_bytes, file_mime, analysis, is_mismatched
    )

    # 종합 분석 갱신
    try:
        completed_analyses = db.get_completed_analyses(type_id)
        synthesis = report_type_analyzer.synthesize(
            report_type["name"], template_analysis, completed_analyses, ai_provider, api_key
        )
        db.create_synthesis(type_id, synthesis)
    except Exception:
        pass  # 종합 분석 실패는 완료 보고서 등록 성공에 영향 없음

    return record


@app.get("/api/completed-reports/{report_id}/download")
def download_completed_report(report_id: str):
    """완료 보고서 파일을 다운로드한다.

    Args:
        report_id: 완료 보고서 UUID
    """
    from fastapi.responses import Response
    data = db.get_completed_report_bytes(report_id)
    if not data:
        raise HTTPException(status_code=404, detail="완료 보고서를 찾을 수 없습니다.")
    return Response(
        content=data["file_bytes"],
        media_type=data["file_mime"],
        headers={"Content-Disposition": f'attachment; filename="{data["filename"]}"'},
    )


@app.delete("/api/completed-reports/{report_id}")
def delete_completed_report(report_id: str):
    """완료 보고서를 삭제한다.

    Args:
        report_id: 완료 보고서 UUID
    """
    if not db.delete_completed_report(report_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    return {"ok": True}


@app.get("/api/report-types/{type_id}/synthesis")
def get_synthesis_history(type_id: str):
    """보고서 타입의 종합 분석 히스토리를 반환한다.

    Args:
        type_id: 타입 UUID
    """
    if not db.get_report_type(type_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    return db.get_synthesis_history(type_id)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
