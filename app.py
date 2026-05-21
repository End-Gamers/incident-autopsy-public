import json
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from db.sqlite_repo import SQLiteRepo
from services.ai_dispatcher import AIDispatcher
from services.log_parser import LogParser
from services.report_generator import ReportGenerator
from services.report_parser import ReportParser
from services.report_type_analyzer import ReportTypeAnalyzer
from services.settings_service import SettingsService
from routers import incident, report, rca, improvement, dashboard

load_dotenv()

db = SQLiteRepo()
log_parser = LogParser()
report_parser = ReportParser()
report_type_analyzer = ReportTypeAnalyzer()
ai_dispatcher = AIDispatcher()
report_generator = ReportGenerator()
settings_service = SettingsService(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작 시 DB를 초기화한다."""
    db.init_db()
    yield


app = FastAPI(title="incident-autopsy", lifespan=lifespan)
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
):
    """로그 파일을 업로드받아 AI 분석을 실행하고 결과를 반환한다. 저장은 하지 않는다.

    Args:
        file: 업로드된 로그 파일 (.log, .txt)
        ai_provider: 사용할 AI 제공사 식별자
    """
    api_key = settings_service.get_api_key(ai_provider)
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

    try:
        analysis_result = ai_dispatcher.dispatch(ai_provider, log_content, api_key)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"AI 분석 중 오류가 발생했습니다. API 키를 확인하거나 다시 시도해주세요. ({e})",
        )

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


# ── 사용 가능한 AI 제공사 ──

@app.get("/api/available-providers")
def get_available_providers():
    """API 키가 등록된 AI 제공사 목록을 반환한다."""
    return settings_service.get_available_providers()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
