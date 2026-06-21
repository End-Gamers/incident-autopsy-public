"""v1 API 라우터 — 동기 분석 / 이력 / 설정 / 보고서 타입 / AWS 자격증명."""
from __future__ import annotations

import io
import json
import logging
import os
import threading
import time
import uuid as _uuid

logger = logging.getLogger(__name__)

import docx
import httpx

from fastapi import APIRouter, Cookie, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from urllib.parse import quote

from db.sqlite_repo import SQLiteRepo
from integrations.slack import SlackNotifier
from services.ai_dispatcher import AIDispatcher
from services.aws_credentials_service import AwsCredentialsService
from services.log_parser import LogParser
from services.report_generator import ReportGenerator
from services.report_file_generator import ReportFileGenerator
from services.report_parser import ReportParser
from services.report_type_analyzer import ReportTypeAnalyzer
from services.settings_service import SettingsService

import re as _re

router = APIRouter(tags=["v1"])

# Human-in-the-loop: 세션별 승인 대기 이벤트 저장소
# key: session_id (str), value: threading.Event
_approval_events: dict[str, threading.Event] = {}

db = SQLiteRepo()


def _extract_report_title(filled_text: str) -> str:
    """완성된 보고서 텍스트에서 제목을 추출한다.

    Args:
        filled_text: AI가 채운 보고서 전문
    Returns:
        추출된 제목 문자열 (없으면 빈 문자열)
    """
    _GENERIC = {"제목", "오류 경과 보고", "장애 보고서", "it 장애 보고서", "보고서", "장애보고서"}
    for line in filled_text.split("\n")[:20]:
        stripped = line.strip()
        if not stripped:
            continue
        # 코드 블록 마커 / HTML 태그 / Markdown 헤더 제거
        if stripped.startswith("```") or stripped.startswith("<") or stripped.startswith("#"):
            continue
        if _re.search(r"[─═=\-]{3,}", stripped):
            continue
        if ":" in stripped or "｜" in stripped or "|" in stripped:
            continue
        if _re.search(r"\d{4}[\.\-/년]", stripped):
            continue
        if stripped.startswith("{") or stripped.endswith("}"):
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


def _make_display_name(content: str, analysis_result: dict, fallback_name: str, file_ext: str) -> str:
    """보고서 다운로드 파일명을 결정한다. 보고서 제목 → 분석 제목 → 폴백 순으로 시도한다.

    Args:
        content: AI가 채운 보고서 전문
        analysis_result: 1차 AI 분석 결과 딕셔너리
        fallback_name: 제목을 추출할 수 없을 때 사용할 기본 이름
        file_ext: 파일 확장자 (예: ".docx", ".pdf")
    Returns:
        파일명 문자열 (확장자 포함)
    """
    title = _extract_report_title(content)
    if not title:
        title = (analysis_result.get("title") or "").strip()[:40]
    if not title:
        title = (analysis_result.get("error_type") or "").strip()[:40]
    slug = _re.sub(r'[\\/:*?"<>|`]', "", title)
    slug = _re.sub(r"\s+", " ", slug).strip()[:40]
    return f"{slug if slug else fallback_name}{file_ext}"


log_parser = LogParser()
report_parser = ReportParser()
report_type_analyzer = ReportTypeAnalyzer()
ai_dispatcher = AIDispatcher()
report_generator = ReportGenerator()
report_file_generator = ReportFileGenerator()
settings_service = SettingsService(db)
aws_cred_service = AwsCredentialsService()

MIME_MAP = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}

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
    elapsed_seconds: float | None = None
    server_metrics: dict | None = None


class GenerateReportBody(BaseModel):
    """보고서 생성 요청 바디"""
    report_type_id: str
    ai_provider: str = ""
    use_template_file: bool = False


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

    incident_id = str(_uuid.uuid4())
    notifier = SlackNotifier()
    notifier.notify_analysis_started(incident_id, file.filename)

    try:
        analysis_result = await run_in_threadpool(
            ai_dispatcher.dispatch,
            ai_provider, log_content, api_key,
            aws_credentials=aws_credentials,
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


@router.post("/api/analyze/stream")
async def analyze_stream(
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """멀티 에이전트 파이프라인으로 로그를 분석하고 SSE 스트림으로 각 에이전트 결과를 반환한다.

    Triage → RCA → Report 세 에이전트가 순차 실행되며,
    각 단계 완료 시마다 SSE 이벤트를 즉시 전송한다.

    Args:
        file: 업로드된 로그 파일 (.log, .txt)
        ai_provider: 사용할 AI 제공사 식별자
        aws_cred: Bedrock 임시 자격증명 암호화 쿠키 (자동 주입)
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

    log_filename = file.filename
    session_id = str(_uuid.uuid4())

    async def _event_generator():
        """멀티 에이전트 파이프라인 결과를 SSE 이벤트로 순차 전송하는 비동기 제너레이터.

        asyncio.Queue를 통해 동기 에이전트 실행 스레드와 비동기 스트림을 연결하여
        각 에이전트 완료 즉시 이벤트를 클라이언트로 전송한다.
        """
        import asyncio
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_event_loop()
        final_report: dict = {}

        # 승인 대기용 이벤트 등록 (스레드에서 wait, 승인 엔드포인트에서 set)
        approval_event = threading.Event()
        _approval_events[session_id] = approval_event

        def _run_pipeline():
            """동기 스레드에서 에이전트를 실행하며 완료마다 Queue에 이벤트를 넣는다."""
            try:
                for event in ai_dispatcher.dispatch_multi_agent(
                    ai_provider, log_content, api_key,
                    aws_credentials=aws_credentials,
                ):
                    # Human-in-the-loop: Triage CRITICAL 감지 시 실제 일시정지
                    if (event["agent"] == "triage"
                            and event["status"] == "done"
                            and event["result"].get("severity") == "CRITICAL"):
                        event["requires_approval"] = True
                        event["session_id"] = session_id
                        loop.call_soon_threadsafe(queue.put_nowait, event)
                        # 사람이 승인하거나 5분 타임아웃까지 대기
                        approved = approval_event.wait(timeout=300)
                        if not approved:
                            # 타임아웃 시 파이프라인 중단
                            loop.call_soon_threadsafe(
                                queue.put_nowait,
                                {"agent": "error", "status": "error", "message": "승인 대기 시간이 초과되었습니다."},
                            )
                            return
                        continue
                    loop.call_soon_threadsafe(queue.put_nowait, event)
            except Exception as e:
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    {"agent": "error", "status": "error", "message": str(e)},
                )
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)  # 종료 신호

        import concurrent.futures
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        loop.run_in_executor(executor, _run_pipeline)

        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                if event.get("agent") == "report" and event.get("status") == "done":
                    final_report = event["result"]
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            # 세션 정리: 이벤트 딕셔너리에서 제거
            _approval_events.pop(session_id, None)

        if final_report:
            report_content = report_generator.generate(final_report, log_filename, ai_provider)
            past_incidents = None
            try:
                from services.rag_service import search_similar_incidents
                past_incidents = search_similar_incidents(final_report)
            except Exception as _rag_err:
                logger.debug("[analyze/stream] RAG 검색 스킵: %s", _rag_err)

            done_event = {
                "agent": "done",
                "status": "done",
                "result": final_report,
                "report_content": report_content,
                "past_incidents": past_incidents,
            }
            yield f"data: {json.dumps(done_event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Human-in-the-loop 승인 ─────────────────────────────────────────────────

@router.post("/api/analyze/approve/{session_id}")
def approve_analysis(session_id: str):
    """Human-in-the-loop 게이트에서 분석 계속 진행을 승인한다.

    Args:
        session_id: 스트림 세션 UUID (SSE 이벤트의 session_id 필드)
    Returns:
        승인 처리 결과
    """
    event = _approval_events.get(session_id)
    if event is None:
        raise HTTPException(status_code=404, detail="세션을 찾을 수 없거나 이미 만료되었습니다.")
    event.set()
    return {"ok": True, "session_id": session_id, "message": "분석을 계속 진행합니다."}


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


class ExecSummaryBody(BaseModel):
    ai_provider: str
    aws_cred: str | None = None


@router.post("/api/reports/{report_id}/executive-summary")
async def create_executive_summary(
    report_id: str,
    body: ExecSummaryBody,
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """분석 결과를 바탕으로 비개발자 일반 직원용 요약 정보를 AI로 생성하고 저장한다.

    Args:
        report_id: 장애 분석 이력 UUID
        body: ai_provider
        aws_cred: Bedrock 임시 자격증명 암호화 쿠키 (자동 주입)
    Returns:
        생성된 요약 딕셔너리 (situation, impact, actions, prevention)
    """
    incident = db.get_incident(report_id)
    if not incident:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")

    analysis_result = incident.get("analysis_result")
    if isinstance(analysis_result, str):
        try:
            analysis_result = json.loads(analysis_result)
        except Exception:
            analysis_result = {}
    if not analysis_result:
        raise HTTPException(status_code=422, detail="분석 결과가 없습니다.")

    aws_credentials = None
    if body.ai_provider == "bedrock" and aws_cred:
        try:
            aws_credentials = aws_cred_service.decrypt(aws_cred)
        except Exception:
            pass

    api_key = (
        aws_credentials["access_key_id"]
        if aws_credentials
        else settings_service.get_api_key(body.ai_provider)
    )
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="선택한 AI의 API 키가 등록되지 않았습니다. 관리 탭에서 키를 등록하세요.",
        )

    # 재생성 시작 시점에 기존 요약 데이터를 먼저 삭제한다 (생성 실패해도 이전 데이터는 남기지 않음)
    db.update_incident(report_id, {"executive_summary": None})

    try:
        result = await run_in_threadpool(
            ai_dispatcher.dispatch_executive_summary,
            body.ai_provider, analysis_result, api_key,
            aws_credentials=aws_credentials,
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"요약 생성 중 오류가 발생했습니다. ({e})",
        )

    db.update_incident(report_id, {"executive_summary": json.dumps(result, ensure_ascii=False)})
    return {"executive_summary": result}


@router.delete("/api/reports/{report_id}")
def delete_report(report_id: str):
    """장애 분석 이력을 삭제한다 (연관 생성 보고서 포함).

    Args:
        report_id: 이력 UUID
    """
    if not db.get_incident(report_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    db.delete_incident(report_id)
    return {"ok": True}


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
        "elapsed_seconds": body.elapsed_seconds,
        "server_metrics": json.dumps(body.server_metrics, ensure_ascii=False)
                          if body.server_metrics else None,
    })
    return {"id": incident_id}


# ── 생성된 보고서 ──────────────────────────────────────────────────────────

@router.post("/api/reports/{report_id}/generated")
def generate_report(
    report_id: str, body: GenerateReportBody,
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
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

    ai_provider = body.ai_provider or incident.get("ai_provider", "")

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
    ) if ai_provider else None

    # 종합 분석 조회 — 보고서 작성 지침·공통 패턴·핵심 항목 기준으로 활용
    synthesis_list = db.get_synthesis_history(body.report_type_id)
    synthesis = synthesis_list[0]["content"] if synthesis_list else None

    # 양식 파일 기반 생성 시 실제 파일 바이트를 파싱해서 사용
    if body.use_template_file:
        tpl_data = db.get_template_bytes(body.report_type_id)
        if not tpl_data:
            raise HTTPException(status_code=422, detail="등록된 양식 파일이 없습니다.")
        template_text = report_parser.parse(tpl_data["file_bytes"], tpl_data["filename"])
        if not ai_provider or not api_key:
            raise HTTPException(status_code=422, detail="양식 보고서 생성에는 AI 선택이 필요합니다.")
        _t0 = time.monotonic()
        content = ai_dispatcher.dispatch_fill_report(
            ai_provider, template_text, analysis_result, api_key,
            synthesis=synthesis, type_id=body.report_type_id,
            aws_credentials=aws_credentials,
        )
        _elapsed_gen = round(time.monotonic() - _t0, 1)
        # 항상 .docx로 출력 — 원본 양식이 docx면 서식 보존, 아니면 새 docx 생성
        _DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        _tpl_bytes = tpl_data["file_bytes"] if "wordprocessingml" in tpl_data["file_mime"] else None
        file_bytes, file_mime = report_file_generator.generate(content, _DOCX_MIME, _tpl_bytes)
        # 파일명: @{양식 파일명 베이스}.docx (예: @운영반영후 오류발생대처.docx)
        _tpl_base = os.path.splitext(tpl_data["filename"])[0]
        display_name = f"@{_tpl_base}.docx"
    else:
        # AI 채우기 가능 시 AI로 양식 채움, 불가 시 단순 치환 폴백
        template_text = report_type.get("template_content", "")
        # template_content가 없으면 등록된 양식 파일(md/txt)에서 텍스트 추출
        if not template_text:
            _tpl = db.get_template_bytes(body.report_type_id)
            if _tpl and _tpl.get("file_bytes") and "wordprocessingml" not in _tpl.get("file_mime", ""):
                template_text = report_parser.parse(_tpl["file_bytes"], _tpl["filename"])
        if ai_provider and api_key and template_text:
            _t0 = time.monotonic()
            try:
                content = ai_dispatcher.dispatch_fill_report(
                    ai_provider, template_text, analysis_result, api_key,
                    synthesis=synthesis, type_id=body.report_type_id,
                    aws_credentials=aws_credentials,
                )
                _elapsed_gen = round(time.monotonic() - _t0, 1)
            except Exception:
                _elapsed_gen = None
                content = report_generator.generate(
                    analysis_result, incident["log_filename"], ai_provider,
                    template=template_text,
                )
        else:
            _elapsed_gen = None
            content = report_generator.generate(
                analysis_result,
                incident["log_filename"],
                incident.get("ai_provider", ""),
                template=template_text,
            )
        # PDF 보고서: 실제 PDF 바이너리 생성
        file_bytes, file_mime = report_file_generator.generate(content, "application/pdf")
        display_name = _make_display_name(content, analysis_result, report_type["name"], ".pdf")
    return db.create_generated_report(
        report_id,
        report_type["id"],
        report_type["name"],
        content,
        display_name=display_name,
        file_bytes=file_bytes,
        file_mime=file_mime,
        elapsed_seconds=_elapsed_gen,
    )


@router.post("/api/reports/{report_id}/generated/stream")
async def generate_report_stream(
    report_id: str, body: GenerateReportBody,
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """보고서 생성 진행 상황을 SSE로 실시간 전송한다.

    단계별 이벤트:
        loading    — 양식/템플릿 로드 중
        ai         — AI 작성 중 (chunk 포함)
        converting — 파일 변환 중 (양식 파일 경로만)
        saving     — DB 저장 중
        done       — 완료 (report 객체 포함)
        error      — 오류 발생

    Args:
        report_id: 장애 이력 UUID
        body: report_type_id, ai_provider, use_template_file
    """
    import asyncio
    import concurrent.futures

    incident = db.get_incident(report_id)
    if not incident:
        raise HTTPException(status_code=404, detail="이력을 찾을 수 없습니다.")

    report_type = db.get_report_type(body.report_type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="보고서 타입을 찾을 수 없습니다.")

    analysis_result = json.loads(incident["analysis_result"]) if incident.get("analysis_result") else {}
    ai_provider = body.ai_provider or incident.get("ai_provider", "")

    aws_credentials = None
    if ai_provider == "bedrock" and aws_cred:
        try:
            aws_credentials = aws_cred_service.decrypt(aws_cred)
        except Exception:
            pass

    api_key = (
        aws_credentials["access_key_id"] if aws_credentials
        else settings_service.get_api_key(ai_provider)
    ) if ai_provider else None

    async def _event_generator():
        """보고서 생성 단계별 SSE 이벤트를 전송하는 비동기 제너레이터."""
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_event_loop()

        def _emit(event: dict):
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def _run():
            try:
                _emit({"step": "loading", "message": "양식을 불러오는 중..."})

                synthesis_list = db.get_synthesis_history(body.report_type_id)
                synthesis = synthesis_list[0]["content"] if synthesis_list else None

                _t0 = time.monotonic()

                if body.use_template_file:
                    tpl_data = db.get_template_bytes(body.report_type_id)
                    if not tpl_data:
                        _emit({"step": "error", "message": "등록된 양식 파일이 없습니다."})
                        return
                    template_text = report_parser.parse(tpl_data["file_bytes"], tpl_data["filename"])
                    if not ai_provider or not api_key:
                        _emit({"step": "error", "message": "양식 보고서 생성에는 AI 선택이 필요합니다."})
                        return

                    _emit({"step": "ai", "message": "AI가 보고서를 작성하는 중..."})
                    content = ""
                    for ev_type, text in ai_dispatcher.dispatch_fill_report_stream(
                        ai_provider, template_text, analysis_result, api_key,
                        synthesis=synthesis, type_id=body.report_type_id,
                        aws_credentials=aws_credentials,
                    ):
                        if ev_type == "chunk":
                            content += text
                            _emit({"step": "ai", "chunk": text})
                        else:
                            content = text

                    _emit({"step": "converting", "message": "파일로 변환하는 중..."})
                    _DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    _tpl_bytes = tpl_data["file_bytes"] if "wordprocessingml" in tpl_data["file_mime"] else None
                    file_bytes, file_mime = report_file_generator.generate(content, _DOCX_MIME, _tpl_bytes)
                    _tpl_base = os.path.splitext(tpl_data["filename"])[0]
                    display_name = f"@{_tpl_base}.docx"

                else:
                    template_text = report_type.get("template_content", "")
                    # template_content가 없으면 등록된 양식 파일(md/txt)에서 텍스트 추출
                    if not template_text:
                        _tpl = db.get_template_bytes(body.report_type_id)
                        if _tpl and _tpl.get("file_bytes") and "wordprocessingml" not in _tpl.get("file_mime", ""):
                            template_text = report_parser.parse(_tpl["file_bytes"], _tpl["filename"])

                    if ai_provider and api_key and template_text:
                        _emit({"step": "ai", "message": "AI가 보고서를 작성하는 중..."})
                        content = ""
                        try:
                            for ev_type, text in ai_dispatcher.dispatch_fill_report_stream(
                                ai_provider, template_text, analysis_result, api_key,
                                synthesis=synthesis, type_id=body.report_type_id,
                                aws_credentials=aws_credentials,
                            ):
                                if ev_type == "chunk":
                                    content += text
                                    _emit({"step": "ai", "chunk": text})
                                else:
                                    content = text
                        except Exception:
                            content = report_generator.generate(
                                analysis_result, incident["log_filename"], ai_provider,
                                template=template_text,
                            )
                    else:
                        content = report_generator.generate(
                            analysis_result,
                            incident["log_filename"],
                            incident.get("ai_provider", ""),
                            template=template_text,
                        )
                    # PDF 보고서: 실제 PDF 바이너리 생성
                    _emit({"step": "converting", "message": "PDF로 변환하는 중..."})
                    file_bytes, file_mime = report_file_generator.generate(content, "application/pdf")
                    display_name = _make_display_name(content, analysis_result, report_type["name"], ".pdf")

                _elapsed = round(time.monotonic() - _t0, 1)
                _emit({"step": "saving", "message": "저장하는 중..."})
                result = db.create_generated_report(
                    report_id, report_type["id"], report_type["name"], content,
                    display_name=display_name, file_bytes=file_bytes,
                    file_mime=file_mime, elapsed_seconds=_elapsed,
                )
                _emit({"step": "done", "report": result})

            except Exception as e:
                _emit({"step": "error", "message": str(e)})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        loop.run_in_executor(executor, _run)

        while True:
            event = await queue.get()
            if event is None:
                break
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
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
    # file_bytes는 바이너리라 JSON 직렬화 불가 — 뷰어에 불필요하므로 제외
    return {k: v for k, v in report.items() if k != "file_bytes"}


@router.get("/api/reports/{report_id}/generated/{gen_id}/download")
def download_generated_report(report_id: str, gen_id: str):
    """생성된 보고서를 텍스트 파일로 다운로드한다.

    Args:
        report_id: 장애 이력 UUID
        gen_id: 생성된 보고서 UUID
    """
    report = db.get_generated_report(report_id, gen_id)
    if not report:
        raise HTTPException(status_code=404, detail="보고서를 찾을 수 없습니다.")

    filename = report.get("display_name") or f"{report.get('report_type_name') or '보고서'}.txt"
    encoded = quote(filename, safe="")

    # 실제 파일 바이트가 있으면 원본 포맷으로 다운로드
    file_bytes = report.get("file_bytes")
    if file_bytes:
        mime = report.get("file_mime") or "application/octet-stream"
        return Response(
            content=bytes(file_bytes),
            media_type=mime,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
        )

    # 파일 바이트 없으면 텍스트로 다운로드
    content = report.get("content") or ""
    return Response(
        content=content.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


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


@router.post("/api/report-types")
async def create_report_type(
    name: str = Form(...),
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """보고서 양식 파일을 업로드하여 보고서 타입을 즉시 등록한다.
    양식 분석(AI 호출)은 생략하고 빈 분석값으로 저장한다.
    세부 분석은 완료 보고서 업로드 시 종합 분석을 통해 점진적으로 누적된다.

    Args:
        name: 보고서 타입명
        file: 빈 양식 파일 (.md, .txt, .docx)
        ai_provider: AI 제공사 식별자 (현재 미사용, 호환성 유지용)
    """
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="보고서 타입명을 입력해주세요.")
    if db.get_type_name_exists(name):
        raise HTTPException(status_code=400, detail="이미 존재하는 보고서 타입명입니다.")

    file_bytes = await file.read()
    ext = os.path.splitext(file.filename)[1].lower()
    file_mime = MIME_MAP.get(ext, "application/octet-stream")

    try:
        report_parser.parse(file_bytes, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # AI 분석 없이 즉시 등록 — 빈 분석값으로 저장
    analysis = {"is_blank_form": True, "purpose": "", "requirements": [], "notes": ""}

    type_id, _ = db.create_report_type_with_template(
        name, file_bytes, file_mime, file.filename, analysis
    )
    result: dict = {"id": type_id, "name": name}
    if not analysis.get("requirements"):
        result["warning"] = "AI가 요구사항 항목을 추출하지 못했습니다. 완료 보고서 등록 후 종합 분석을 실행하세요."
    return result


@router.get("/api/report-types/{type_id}")
def get_report_type(type_id: str):
    """보고서 타입 상세를 반환한다 (양식 분석 + 완료 보고서 + 종합 분석 포함).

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


@router.patch("/api/report-types/{type_id}/name")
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


@router.delete("/api/report-types/{type_id}")
def delete_report_type(type_id: str):
    """보고서 타입과 연결된 모든 데이터를 삭제한다.

    Args:
        type_id: 타입 UUID
    """
    if not db.get_report_type(type_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    db.delete_report_type(type_id)
    return {"ok": True}


@router.get("/api/report-types/{type_id}/template/download")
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


@router.post("/api/report-types/{type_id}/completed-reports")
async def create_completed_report(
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
    report_type = db.get_report_type(type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")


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

    _t0 = time.monotonic()
    try:
        analysis = await run_in_threadpool(
            report_type_analyzer.analyze_completed_report,
            text, report_type["name"], template_analysis, ai_provider, api_key,
            has_template=has_template,
            aws_credentials=aws_credentials,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail={
            "message": "완료 보고서 분석 중 오류가 발생했습니다.",
            "error_type": type(e).__name__,
            "error": str(e),
        })
    _elapsed_cr = round(time.monotonic() - _t0, 1)

    # 폐기된 future_requirements 필드가 AI 응답에 잔류하는 경우 강제 제거
    rc = analysis.get("report_content")
    if isinstance(rc, dict):
        rc.pop("future_requirements", None)

    is_mismatched = bool(analysis.get("is_mismatched", False))
    return db.create_completed_report(
        type_id, file.filename, file_bytes, file_mime, analysis, is_mismatched,
        elapsed_seconds=_elapsed_cr,
    )


@router.get("/api/completed-reports/{report_id}/download")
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


@router.delete("/api/completed-reports/{report_id}")
def delete_completed_report(report_id: str):
    """완료 보고서를 삭제한다.

    Args:
        report_id: 완료 보고서 UUID
    """
    if not db.delete_completed_report(report_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    return {"ok": True}


@router.post("/api/completed-reports/{report_id}/synthesize")
def synthesize_completed_report(
    report_id: str, body: dict,
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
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
        raise HTTPException(status_code=400, detail="선택한 AI의 API 키가 등록되지 않았습니다.")

    type_id = report["type_id"]
    report_type = db.get_report_type(type_id)
    if not report_type:
        raise HTTPException(status_code=404, detail="보고서 타입을 찾을 수 없습니다.")

    template = db.get_template_by_type(type_id)
    template_analysis = template["analysis"] if template else {}
    synthesis_list = db.get_synthesis_history(type_id)
    previous_synthesis = synthesis_list[0]["content"] if synthesis_list else None
    all_reports = db.get_non_mismatched_completed_reports_asc(type_id)
    already_synthesized = sum(1 for r in all_reports if r["is_synthesized"])
    total_count = already_synthesized + 1

    _t0 = time.monotonic()
    try:
        synthesis = report_type_analyzer.synthesize_incremental(
            report_type["name"], template_analysis, report["analysis"],
            previous_synthesis, total_count, ai_provider, api_key,
            aws_credentials=aws_credentials,
        )
    except Exception as e:
        import traceback; traceback.print_exc()
        raise HTTPException(status_code=500, detail={
            "message": "종합 분석 중 오류가 발생했습니다.",
            "error_type": type(e).__name__,
            "error": str(e),
        })
    _elapsed_synth = round(time.monotonic() - _t0, 1)

    if synthesis.get("summary") == "종합 분석 실패":
        raise HTTPException(status_code=500, detail="AI가 유효한 종합 분석을 반환하지 못했습니다. 잠시 후 다시 시도해주세요.")

    db.create_synthesis(type_id, synthesis, elapsed_seconds=_elapsed_synth)
    db.mark_completed_report_synthesized(report_id)
    return {"ok": True}


@router.delete("/api/report-types/{type_id}/synthesis")
def delete_synthesis(type_id: str):
    """보고서 타입의 종합 분석 히스토리를 모두 삭제한다.

    Args:
        type_id: 보고서 타입 UUID
    """
    if not db.get_report_type(type_id):
        raise HTTPException(status_code=404, detail="찾을 수 없습니다.")
    db.delete_synthesis(type_id)
    return {"ok": True}


# ── 사용 가능한 AI 제공사 ──────────────────────────────────────────────────

@router.get("/api/available-providers")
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


# ── 서버 메트릭 ──

@router.get("/api/server-metrics/url")
def get_server_metrics_url():
    """저장된 서버 메트릭 엔드포인트 URL을 반환한다."""
    return {"url": db.get_api_key("server_metrics_url") or ""}


@router.post("/api/server-metrics/url")
def save_server_metrics_url(body: dict):
    """서버 메트릭 엔드포인트 URL을 저장한다.

    Args:
        body: {"url": "..."} — 빈 문자열이면 삭제
    """
    url = (body.get("url") or "").strip()
    db.save_api_keys({"server_metrics_url": url})
    return {"ok": True}


@router.get("/api/server-metrics")
async def get_server_metrics():
    """Prometheus Query API에서 메트릭을 조회하여 평탄한 JSON으로 반환한다.

    등록된 URL을 Prometheus 베이스 URL로 사용하고, /api/v1/query 엔드포인트를
    통해 각 PromQL 식을 쿼리한다. 결과가 없는 메트릭은 조용히 건너뛴다.

    Returns:
        {"메트릭명": 수치, ...} 딕셔너리
    Raises:
        404: URL 미등록
        502: Prometheus 연결 실패 또는 메트릭 없음
    """
    prom_url = db.get_api_key("server_metrics_url")
    if not prom_url:
        raise HTTPException(status_code=404, detail="Prometheus URL이 등록되지 않았습니다.")

    prom_url = prom_url.rstrip("/")

    # 수집할 PromQL 쿼리 목록 — 결과 없으면 자동 스킵
    queries: dict[str, str] = {
        "CPU 사용률 (%)":    'round(100 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100, 0.1)',
        "메모리 사용률 (%)": 'round((1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100, 0.1)',
        "디스크 사용률 (%)": 'round((1 - avg(node_filesystem_avail_bytes{fstype!~"tmpfs|overlay"}) / avg(node_filesystem_size_bytes{fstype!~"tmpfs|overlay"})) * 100, 0.1)',
        "JVM 힙 사용률 (%)": 'round(sum(jvm_memory_used_bytes{area="heap"}) / sum(jvm_memory_max_bytes{area="heap"}) * 100, 0.1)',
        "JVM 스레드":        "sum(jvm_threads_live_threads)",
        "분석 건수":         "sqlite_rows_total_incident_reports",
        "DB 크기 (KB)":      "round(sqlite_file_size_bytes / 1024, 0.1)",
    }

    result: dict[str, float] = {}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            for label, expr in queries.items():
                try:
                    resp = await client.get(
                        f"{prom_url}/api/v1/query",
                        params={"query": expr},
                    )
                    if not resp.is_success:
                        continue
                    data = resp.json()
                    rows = data.get("data", {}).get("result", [])
                    if rows:
                        result[label] = round(float(rows[0]["value"][1]), 1)
                except Exception:
                    continue
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Prometheus 연결 실패: {e}")

    if not result:
        raise HTTPException(status_code=502, detail="Prometheus에서 수집된 메트릭이 없습니다. URL을 확인하세요.")

    return result


# ── Grafana 대시보드 ──

class GrafanaDashboardBody(BaseModel):
    """Grafana 대시보드 등록 요청 바디"""
    name: str
    url: str


@router.get("/api/grafana-dashboards")
def list_grafana_dashboards():
    """등록된 Grafana 대시보드 목록을 반환한다."""
    return db.get_grafana_dashboards()


@router.post("/api/grafana-dashboards")
def create_grafana_dashboard(body: GrafanaDashboardBody):
    """새 Grafana 대시보드를 등록한다.

    Args:
        body: name, url 필드
    Returns:
        생성된 대시보드 딕셔너리
    """
    name = body.name.strip()
    url = body.url.strip()
    if not name or not url:
        raise HTTPException(status_code=400, detail="이름과 URL을 입력하세요.")
    return db.create_grafana_dashboard(name, url)


@router.delete("/api/grafana-dashboards/{dash_id}")
def delete_grafana_dashboard(dash_id: str):
    """Grafana 대시보드를 삭제한다.

    Args:
        dash_id: 대시보드 UUID
    """
    if not db.delete_grafana_dashboard(dash_id):
        raise HTTPException(status_code=404, detail="대시보드를 찾을 수 없습니다.")
    return {"ok": True}
