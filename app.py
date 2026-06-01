import json
import logging
import os
import re
from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx

logging.basicConfig(
    level=logging.DEBUG if os.getenv("DEBUG") else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest
from starlette.responses import Response as StarletteResponse

from db.sqlite_repo import SQLiteRepo
from services.ai_dispatcher import AIDispatcher
from services.log_parser import LogParser
from services.report_file_generator import ReportFileGenerator
from services.report_generator import ReportGenerator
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
log_parser = LogParser()
report_parser = ReportParser()
report_type_analyzer = ReportTypeAnalyzer()
ai_dispatcher = AIDispatcher()
report_generator = ReportGenerator()
report_file_generator = ReportFileGenerator()
settings_service = SettingsService(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작 시 DB를 초기화한다."""
    db.init_db()
    yield


app = FastAPI(title="incident-autopsy", lifespan=lifespan)
app.add_middleware(SecurityMiddleware)
app.mount("/static", StaticFiles(directory="static"), name="static")


# ── 루트 ──

@app.get("/")
def index():
    """루트 경로 접근 시 메인 화면(index.html)을 반환한다."""
    return FileResponse(
        "static/index.html",
        headers={"Cache-Control": "no-store"},
    )


# ── 유틸리티 ──

def _build_type_requirements_with_limit(db, all_report_types: list, log_content: str) -> list | None:
    """모든 보고서 타입의 요구사항을 수집하고, 완료 보고서 평균 항목 수 * 1.5를 상한으로
    중복 빈도·오류 유사성 기준으로 우선순위를 정렬한다.

    Args:
        db: DB 레포지토리
        all_report_types: 전체 보고서 타입 목록
        log_content: 분석할 로그 텍스트 (오류 유사성 계산용)
    Returns:
        [{type_id, type_name, requirements}] 또는 None (항목 없을 때)
    """
    raw_type_reqs = []
    all_analyses_by_type: dict[str, list] = {}

    for rt in all_report_types:
        tmpl = db.get_template_by_type(rt["id"])
        if not tmpl:
            continue
        reqs = list(tmpl.get("analysis", {}).get("requirements", []))
        existing = {r["field"] for r in reqs}

        synthesis_list = db.get_synthesis_history(rt["id"])
        if synthesis_list:
            for kr in synthesis_list[0]["content"].get("key_requirements", []):
                if isinstance(kr, dict):
                    field, desc = kr.get("field", ""), kr.get("description", "")
                else:
                    field, desc = str(kr), ""
                if field and field not in existing:
                    reqs.append({"field": field, "description": desc})
                    existing.add(field)

        completed = db.get_completed_analyses(rt["id"])
        all_analyses_by_type[rt["id"]] = completed
        for a in completed:
            for fr in (a.get("future_requirements") or []):
                field = fr.get("field", "")
                if field and field not in existing:
                    reqs.append({"field": field, "description": fr.get("description", "")})
                    existing.add(field)

        if reqs:
            raw_type_reqs.append({
                "type_id": rt["id"],
                "type_name": rt["name"],
                "requirements": reqs,
            })

    if not raw_type_reqs:
        return None

    all_filled_counts = [
        len(a.get("requirements_filled") or [])
        for analyses in all_analyses_by_type.values()
        for a in analyses
        if a.get("requirements_filled")
    ]
    max_total = int((sum(all_filled_counts) / len(all_filled_counts)) * 1.5) if all_filled_counts else None

    if max_total is None:
        return raw_type_reqs

    field_freq: dict[str, int] = {}
    for rt_item in raw_type_reqs:
        for r in rt_item["requirements"]:
            f = r["field"]
            field_freq[f] = field_freq.get(f, 0) + 1

    log_words = set(w for w in log_content.lower().split() if len(w) > 1)
    type_sim: dict[str, float] = {}
    for rt_item in raw_type_reqs:
        tid = rt_item["type_id"]
        max_sim = 0.0
        for a in (all_analyses_by_type.get(tid) or []):
            et_words = set(w for w in (a.get("error_type") or "").lower().split() if len(w) > 1)
            if et_words:
                sim = len(log_words & et_words) / len(et_words)
                max_sim = max(max_sim, sim)
        type_sim[tid] = max_sim

    flat = []
    for rt_item in raw_type_reqs:
        tid = rt_item["type_id"]
        sim = type_sim.get(tid, 0.0)
        for r in rt_item["requirements"]:
            flat.append({
                "type_id": tid,
                "type_name": rt_item["type_name"],
                "field": r["field"],
                "description": r.get("description", ""),
                "freq": field_freq.get(r["field"], 1),
                "sim": sim,
            })
    flat.sort(key=lambda x: (-x["freq"], -x["sim"]))

    if len(flat) > max_total:
        flat = flat[:max_total]

    grouped: dict[str, dict] = {}
    grouped_order: list[str] = []
    for item in flat:
        tid = item["type_id"]
        if tid not in grouped:
            grouped[tid] = {"type_id": tid, "type_name": item["type_name"], "requirements": []}
            grouped_order.append(tid)
        grouped[tid]["requirements"].append({"field": item["field"], "description": item["description"]})

    return [grouped[tid] for tid in grouped_order]


def _find_similar_completed_report(db, report_parser, type_id: str, error_type: str) -> dict | None:
    """오류 타입이 유사한 완료 보고서를 찾아 분석 정보와 파일 텍스트를 반환한다.

    Args:
        db: DB 레포지토리
        report_parser: 파일 파서 서비스
        type_id: 보고서 타입 UUID
        error_type: 현재 분석의 오류 타입 문자열
    Returns:
        {"analysis": dict, "report_text": str, "filename": str} 또는 None
    """
    if not error_type:
        return None

    def _similarity(a: str, b: str) -> float:
        """두 오류 타입 문자열의 단어 겹침 비율을 반환한다."""
        words_a = set(w for w in a.lower().split() if len(w) > 1)
        words_b = set(w for w in b.lower().split() if len(w) > 1)
        if not words_a or not words_b:
            return 0.0
        if len(words_a) == 1 or len(words_b) == 1:
            return 1.0 if words_a == words_b else 0.0
        return len(words_a & words_b) / min(len(words_a), len(words_b))

    completed = db.get_completed_reports(type_id)
    for report in completed:
        if report.get("is_mismatched"):
            continue
        candidate_error_type = (report.get("analysis") or {}).get("error_type", "")
        if _similarity(error_type, candidate_error_type) >= 0.4:
            report_text = ""
            try:
                bytes_row = db.get_completed_report_bytes(report["id"])
                if bytes_row and bytes_row.get("file_bytes"):
                    report_text = report_parser.parse(bytes_row["file_bytes"], bytes_row["filename"])
            except Exception:
                pass
            return {
                "analysis": report.get("analysis") or {},
                "report_text": report_text,
                "filename": report.get("filename", ""),
            }
    return None


def _extract_report_title(filled_text: str) -> str:
    """완성된 보고서 텍스트에서 제목을 추출한다.

    Args:
        filled_text: AI가 채운 보고서 전문
    Returns:
        추출된 제목 문자열 (없으면 빈 문자열)
    """
    import re as _re
    _GENERIC = {"제목", "오류 경과 보고", "장애 보고서", "it 장애 보고서", "보고서", "장애보고서"}
    for line in filled_text.split("\n")[:20]:
        stripped = line.strip()
        if not stripped:
            continue
        if _re.search(r"[─═=\-]{3,}", stripped):
            continue
        if ":" in stripped or "｜" in stripped or "|" in stripped:
            continue
        if _re.search(r"\d{4}[\.\-/년]", stripped):
            continue
        if len(stripped) < 5 or len(stripped) > 50:
            continue
        if stripped.lower() in _GENERIC:
            continue
        stripped = _re.sub(r"^\[.*?\]\s*", "", stripped).strip()
        if not stripped or len(stripped) < 5:
            continue
        return stripped
    return ""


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

    all_type_requirements = _build_type_requirements_with_limit(
        db, db.get_report_types(), log_content
    )

    try:
        analysis_result = ai_dispatcher.dispatch(
            ai_provider, log_content, api_key,
            all_type_requirements,
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"AI 분석 중 오류가 발생했습니다. API 키를 확인하거나 다시 시도해주세요. ({e})",
        )

    return {
        "status": "completed",
        "ai_provider": ai_provider,
        "log_filename": file.filename,
        "analysis_result": analysis_result,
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
async def save_report(
    data: str = Form(...),
    file: UploadFile | None = File(None),
):
    """분석 완료된 결과와 원본 로그 파일을 이력으로 저장하고 생성된 ID를 반환한다.

    Args:
        data: 분석 결과 JSON 문자열
        file: 원본 로그 파일 (선택)
    """
    body = json.loads(data)
    log_file_bytes = None
    log_file_mime = ""
    if file and file.filename:
        log_file_bytes = await file.read()
        log_file_mime = file.content_type or "text/plain"

    incident_id = db.create_incident({
        "log_filename": body["log_filename"],
        "ai_provider": body["ai_provider"],
        "status": "completed",
        "analysis_result": body.get("analysis_result"),
        "report_content": body.get("report_content"),
        "log_file_bytes": log_file_bytes,
        "log_file_mime": log_file_mime,
    })
    return {"id": incident_id}


@app.get("/api/reports/{report_id}/log/download")
def download_log(report_id: str):
    """특정 이력의 원본 로그 파일을 다운로드한다.

    Args:
        report_id: 이력 UUID
    """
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


# ── 생성된 보고서 ──

@app.post("/api/reports/{report_id}/generated")
async def generate_report(report_id: str, body: dict):
    """특정 이력에 대해 AI가 보고서 양식을 채워 파일을 생성한다.

    Args:
        report_id: 장애 이력 UUID
        body: {report_type_id, ai_provider}
    """
    incident = db.get_incident(report_id)
    if not incident:
        raise HTTPException(status_code=404, detail="이력을 찾을 수 없습니다.")

    report_type = db.get_report_type(body.get("report_type_id", ""))
    if not report_type:
        raise HTTPException(status_code=404, detail="보고서 타입을 찾을 수 없습니다.")

    ai_provider = body.get("ai_provider", "")
    if not ai_provider:
        raise HTTPException(status_code=400, detail="AI 제공사를 선택해주세요.")

    api_key = settings_service.get_api_key(ai_provider)
    if not api_key:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    analysis_result = json.loads(incident["analysis_result"]) if incident.get("analysis_result") else {}

    synthesis_list = db.get_synthesis_history(report_type["id"])
    ai_guidance = synthesis_list[0]["content"].get("ai_guidance", "") if synthesis_list else ""

    similar_report = _find_similar_completed_report(
        db, report_parser, report_type["id"], analysis_result.get("error_type", "")
    )

    template_meta = db.get_template_by_type(report_type["id"])
    template_bytes_row = db.get_template_bytes(report_type["id"])
    if template_bytes_row:
        try:
            template_text = report_parser.parse(template_bytes_row["file_bytes"], template_bytes_row["filename"])
        except Exception:
            template_text = ""
        file_mime = template_bytes_row["file_mime"]
        file_ext = os.path.splitext(template_bytes_row["filename"])[1].lower() or ".txt"
    else:
        template_text = ""
        file_mime = "text/plain; charset=utf-8"
        file_ext = ".txt"

    try:
        if template_text:
            filled_text = ai_dispatcher.dispatch_fill_report(
                ai_provider, template_text, analysis_result, api_key, ai_guidance,
                type_id=report_type["id"],
                similar_report=similar_report,
            )
        else:
            filled_text = report_generator.generate(analysis_result, incident["log_filename"], incident["ai_provider"])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"보고서 생성 중 오류가 발생했습니다. ({e})")

    tmpl_bytes_for_gen = template_bytes_row["file_bytes"] if template_bytes_row else None
    file_bytes, actual_mime = report_file_generator.generate(filled_text, file_mime, tmpl_bytes_for_gen)

    import re as _re
    _title = _extract_report_title(filled_text)
    if not _title:
        _title = (analysis_result.get("error_type") or "").strip()
    _slug = _re.sub(r'[\\/:*?"<>|]', "", _title)
    _slug = _re.sub(r"\s+", " ", _slug).strip()[:40]
    _base = _slug if _slug else report_type["name"]
    display_name = f"{_base}{file_ext}"

    return db.create_generated_report(
        report_id,
        report_type["id"],
        report_type["name"],
        filled_text,
        file_bytes=file_bytes,
        file_mime=actual_mime,
        file_ext=file_ext,
        ai_provider=ai_provider,
        display_name=display_name,
    )


@app.get("/api/reports/{report_id}/generated/{gen_id}/download")
def download_generated_report(report_id: str, gen_id: str):
    """생성된 보고서 파일을 다운로드한다.

    Args:
        report_id: 장애 이력 UUID
        gen_id: 생성된 보고서 UUID
    """
    row = db.get_generated_report_bytes(gen_id)
    if not row:
        raise HTTPException(status_code=404, detail="보고서를 찾을 수 없습니다.")

    import re as _re
    report_title = _extract_report_title(row.get("content") or "")
    if not report_title:
        analysis = json.loads(row["analysis_result"]) if row.get("analysis_result") else {}
        report_title = (analysis.get("error_type") or "").strip()

    slug = _re.sub(r'[\\/:*?"<>|]', "", report_title)
    slug = _re.sub(r"\s+", " ", slug).strip()[:40]
    base_name = slug if slug else (row.get("report_type_name") or "보고서")

    if row.get("file_bytes"):
        ext = row.get("file_ext") or ".txt"
        filename = f"{base_name}{ext}"
        mime = row.get("file_mime") or "text/plain; charset=utf-8"
        content = row["file_bytes"]
    else:
        report = db.get_generated_report(report_id, gen_id)
        if not report:
            raise HTTPException(status_code=404, detail="보고서를 찾을 수 없습니다.")
        filename = f"{base_name}.txt"
        mime = "text/plain; charset=utf-8"
        content = (report.get("content") or "").encode("utf-8")

    encoded = quote(filename, safe="")
    return Response(
        content=content,
        media_type=mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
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


@app.delete("/api/reports/{report_id}")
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
        body: provider, api_key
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
        name: 보고서 타입명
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
    data = db.get_template_bytes(type_id)
    if not data:
        raise HTTPException(status_code=404, detail="형식 파일을 찾을 수 없습니다.")
    encoded = quote(data["filename"], safe="")
    return Response(
        content=data["file_bytes"],
        media_type=data["file_mime"],
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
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
    has_template = bool(template_analysis.get("requirements"))

    try:
        analysis = report_type_analyzer.analyze_completed_report(
            text, report_type["name"], template_analysis, ai_provider, api_key,
            has_template=has_template,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"완료 보고서 분석 중 오류가 발생했습니다. ({e})")

    is_mismatched = bool(analysis.get("is_mismatched", False))
    record = db.create_completed_report(
        type_id, file.filename, file_bytes, file_mime, analysis, is_mismatched
    )
    return record


@app.get("/api/completed-reports/{report_id}/download")
def download_completed_report(report_id: str):
    """완료 보고서 파일을 다운로드한다.

    Args:
        report_id: 완료 보고서 UUID
    """
    data = db.get_completed_report_bytes(report_id)
    if not data:
        raise HTTPException(status_code=404, detail="완료 보고서를 찾을 수 없습니다.")
    encoded = quote(data["filename"], safe="")
    return Response(
        content=data["file_bytes"],
        media_type=data["file_mime"],
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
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


@app.post("/api/completed-reports/{report_id}/synthesize")
def synthesize_completed_report(report_id: str, body: dict):
    """완료 보고서 1건을 종합 분석에 순차적으로 반영한다.

    Args:
        report_id: 완료 보고서 UUID
        body: {"ai_provider": "..."}
    """
    report = db.get_completed_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="완료 보고서를 찾을 수 없습니다.")
    if report["is_mismatched"]:
        raise HTTPException(status_code=400, detail="타입 불일치 보고서는 종합 분석에 반영할 수 없습니다.")
    if report["is_synthesized"]:
        raise HTTPException(status_code=400, detail="이미 종합 분석에 반영된 보고서입니다.")

    ai_provider = (body.get("ai_provider") or "").strip()
    if not ai_provider:
        raise HTTPException(status_code=400, detail="AI 제공사를 선택해주세요.")
    api_key = settings_service.get_api_key(ai_provider)
    if not api_key:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    type_id = report["type_id"]
    report_type = db.get_report_type(type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="보고서 타입을 찾을 수 없습니다.")

    ordered = db.get_non_mismatched_completed_reports_asc(type_id)
    for prev in ordered:
        if prev["id"] == report_id:
            break
        if not prev["is_synthesized"]:
            raise HTTPException(
                status_code=400,
                detail=f"이전 완료 보고서 '{prev['filename']}'의 종합 분석이 먼저 반영되어야 합니다.",
            )

    template = db.get_template_by_type(type_id)
    template_analysis = template["analysis"] if template else {}
    synthesis_list = db.get_synthesis_history(type_id)
    previous_synthesis = synthesis_list[0]["content"] if synthesis_list else None
    already_synthesized = sum(1 for r in ordered if r["is_synthesized"])
    total_count = already_synthesized + 1

    try:
        synthesis = report_type_analyzer.synthesize_incremental(
            report_type["name"], template_analysis, report["analysis"],
            previous_synthesis, total_count, ai_provider, api_key,
        )
    except Exception as e:
        import traceback
        print(f"[SYNTH ERROR] {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"종합 분석 중 오류가 발생했습니다: {e}")

    if synthesis.get("summary") == "종합 분석 실패":
        raise HTTPException(
            status_code=500,
            detail="AI가 유효한 종합 분석을 반환하지 못했습니다. 잠시 후 다시 시도해주세요.",
        )

    db.create_synthesis(type_id, synthesis)
    db.mark_completed_report_synthesized(report_id)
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


@app.post("/api/report-types/{type_id}/synthesis")
def retry_synthesis(type_id: str, body: dict):
    """종합 분석을 수동으로 실행하거나 재시도한다.

    Args:
        type_id: 보고서 타입 UUID
        body: {"ai_provider": "..."}
    """
    report_type = db.get_report_type(type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")

    ai_provider = body.get("ai_provider", "")
    if not ai_provider:
        raise HTTPException(status_code=400, detail="AI 제공사를 선택해주세요.")

    api_key = settings_service.get_api_key(ai_provider)
    if not api_key:
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    completed_analyses = db.get_completed_analyses(type_id)
    if not completed_analyses:
        raise HTTPException(status_code=400, detail="등록된 완료 보고서가 없습니다.")

    template = db.get_template_by_type(type_id)
    template_analysis = template["analysis"] if template else {}

    try:
        synthesis = report_type_analyzer.synthesize(
            report_type["name"], template_analysis, completed_analyses, ai_provider, api_key
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"종합 분석 중 오류가 발생했습니다. ({e})")

    return db.create_synthesis(type_id, synthesis, replace=True)


# ── 사용 가능한 AI 제공사 ──

@app.get("/api/available-providers")
def get_available_providers():
    """API 키가 등록된 AI 제공사 목록을 반환한다."""
    return settings_service.get_available_providers()


# ── 라우터 포함 (app.py 직접 정의 라우트 이후 등록하여 우선순위 보장) ──
app.include_router(incident.router)
app.include_router(report.router)
app.include_router(rca.router)
app.include_router(improvement.router)
app.include_router(resolution.router)
app.include_router(dashboard.router)
app.include_router(v1_router)  # 중복 경로는 위 직접 정의 라우트가 우선 처리


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
