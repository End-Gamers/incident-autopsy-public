import asyncio
import json
import logging
import os
import uuid
from pathlib import Path

import redis.asyncio as aioredis
from fastapi import APIRouter, Cookie, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect

from db.sqlite_repo import SQLiteRepo
from services.aws_credentials_service import AwsCredentialsService
from services.log_parser import LogParser
from services.settings_service import SettingsService
from storage.s3_client import S3Client
from tasks.analyze_task import analyze_log_task
from tasks.notify_task import notify_analysis_started_task, notify_initial_report_task
from tasks.celery_app import REDIS_URL

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2", tags=["incident-v2"])

# ── Pull 루프 상태 (모듈 전역) ─────────────────────────────────────────────────
_pull_task: asyncio.Task | None = None
_pull_running: bool = False


@router.post("/pull/start")
async def pull_start():
    """Pull 루프를 시작한다. 이미 실행 중이면 무시."""
    global _pull_task, _pull_running
    if _pull_running and _pull_task and not _pull_task.done():
        return {"status": "already_running"}
    from tasks.pull_task import pull_loop
    _pull_task = asyncio.create_task(pull_loop())
    _pull_running = True
    logger.info("pull_loop 시작")
    return {"status": "started"}


@router.post("/pull/stop")
async def pull_stop():
    """Pull 루프를 중지한다."""
    global _pull_task, _pull_running
    if _pull_task and not _pull_task.done():
        _pull_task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(_pull_task), timeout=2)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
    _pull_running = False
    _pull_task = None
    logger.info("pull_loop 중지")
    return {"status": "stopped"}


@router.get("/pull/status")
async def pull_status():
    """Pull 루프 현재 상태 반환."""
    running = _pull_running and _pull_task is not None and not _pull_task.done()
    state_file = Path(__file__).parent.parent / ".pull_state.json"
    last_pull, pulled_count = None, 0
    if state_file.exists():
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
            last_pull = state.get("last_pull_ts")
            pulled_count = len(state.get("pulled_guids", []))
        except Exception:
            pass
    return {
        "running": running,
        "interval_seconds": int(os.getenv("PULL_INTERVAL_SECONDS", "300")),
        "ai_provider": os.getenv("PULL_AI_PROVIDER", "claude"),
        "last_pull_ts": last_pull,
        "total_pulled": pulled_count,
    }


@router.post("/incidents/pull/{guid}")
async def pull_incident_by_guid(guid: str, ai_provider: str = "claude"):
    """GUID를 입력받아 incident_api에서 즉시 로그를 pull하고 분석 큐에 등록한다.

    Args:
        guid: Jennifer APM GUID (33자, AA0으로 시작)
        ai_provider: 사용할 AI 제공사 (기본 claude)
    Returns:
        incident_id: 생성된 인시던트 ID
    """
    import httpx
    import os

    api_url = os.getenv("INCIDENT_API_URL", "http://localhost:8001")

    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.get(f"{api_url}/api/incidents/{guid}")
        except Exception as e:
            raise HTTPException(status_code=503, detail=f"incident_api 연결 실패: {e}")
        if resp.status_code == 404:
            raise HTTPException(status_code=404, detail=f"GUID를 찾을 수 없습니다: {guid}")
        resp.raise_for_status()
        log_data = resp.json()

    api_key = SettingsService(db).get_api_key(ai_provider)
    if not api_key:
        raise HTTPException(status_code=400, detail=f"{ai_provider} API 키가 등록되지 않았습니다.")

    from integrations.log_puller import _merge_logs
    logs = log_data.get("logs", {})
    meta = {"tx_code": "", "error_type": "", "timestamp_iso": ""}
    log_content = _merge_logs(guid, meta, logs)
    filename = f"guid_{guid[:16]}.log"

    incident_id = str(uuid.uuid4())
    db.create_incident({
        "id": incident_id,
        "log_filename": filename,
        "ai_provider": ai_provider,
        "status": "pending",
        "analysis_result": None,
        "report_content": None,
    })

    from datetime import datetime
    recognized_at = datetime.now().isoformat()
    db.update_incident(incident_id, {"reported_at": recognized_at})

    from tasks.celery_app import is_redis_available
    from integrations.slack import SlackNotifier
    from tasks.analyze_task import run_analysis_direct
    if is_redis_available(timeout=0.3):
        notify_analysis_started_task.delay(incident_id, filename)
        notify_initial_report_task.delay(
            incident_id, filename, recognized_at,
            assignee=os.getenv("INCIDENT_ASSIGNEE"),
        )
        analyze_log_task.delay(incident_id, log_content, ai_provider, api_key, None)
    else:
        SlackNotifier().notify_initial_report(
            incident_id, filename, recognized_at,
            assignee=os.getenv("INCIDENT_ASSIGNEE"),
        )
        import threading
        threading.Thread(
            target=run_analysis_direct,
            args=(incident_id, log_content, ai_provider, api_key),
            daemon=True,
        ).start()

    logger.info("pull by guid: %s → incident_id=%s", guid[:16], incident_id[:8])
    return {"incident_id": incident_id, "guid": guid, "status": "pending"}

db = SQLiteRepo()
log_parser = LogParser()
settings_service = SettingsService(db)
aws_cred_service = AwsCredentialsService()

_AWS_CRED_COOKIE = "aws_cred"


@router.post("/incidents")
async def upload_incident(
    file: UploadFile = File(...),
    ai_provider: str = Form(...),
    aws_cred: str = Cookie(default=None, alias=_AWS_CRED_COOKIE),
):
    """로그 파일을 업로드하고 비동기 AI 분석 작업을 큐에 등록한다.

    Args:
        file: 업로드된 로그 파일 (.log, .txt)
        ai_provider: 사용할 AI 제공사 식별자
        aws_cred: Bedrock 임시 자격증명 암호화 쿠키 (자동 주입)
    Returns:
        incident_id: 생성된 인시던트 ID (WebSocket 연결에 사용)
    """
    # Bedrock: 쿠키 자격증명 우선, 없으면 DB/env 폴백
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

    file_content = await file.read()
    try:
        log_content = log_parser.parse(file_content, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    incident_id = str(uuid.uuid4())

    try:
        S3Client().upload_log(incident_id, file_content, file.filename)
    except Exception:
        logger.warning("S3 로그 업로드 실패 — 로컬 환경에서 계속 진행", exc_info=True)

    db.create_incident({
        "id": incident_id,
        "log_filename": file.filename,
        "ai_provider": ai_provider,
        "status": "pending",
        "analysis_result": None,
        "report_content": None,
    })

    from datetime import datetime
    recognized_at = datetime.now().isoformat()
    db.update_incident(incident_id, {"reported_at": recognized_at})

    from tasks.celery_app import is_redis_available
    from integrations.slack import SlackNotifier
    from tasks.analyze_task import run_analysis_direct
    if is_redis_available(timeout=0.3):
        notify_analysis_started_task.delay(incident_id, file.filename)
        notify_initial_report_task.delay(
            incident_id, file.filename, recognized_at,
            assignee=os.getenv("INCIDENT_ASSIGNEE"),
        )
        analyze_log_task.delay(incident_id, log_content, ai_provider, api_key, aws_credentials)
    else:
        SlackNotifier().notify_initial_report(
            incident_id, file.filename, recognized_at,
            assignee=os.getenv("INCIDENT_ASSIGNEE"),
        )
        import threading
        threading.Thread(
            target=run_analysis_direct,
            args=(incident_id, log_content, ai_provider, api_key, aws_credentials),
            daemon=True,
        ).start()

    return {"incident_id": incident_id, "status": "pending"}


@router.websocket("/ws/incidents/{incident_id}")
async def incident_ws(websocket: WebSocket, incident_id: str):
    """인시던트 분석 진행상황을 실시간으로 스트리밍하는 WebSocket 엔드포인트.

    Args:
        incident_id: 구독할 인시던트 ID
    """
    await websocket.accept()

    r = aioredis.from_url(REDIS_URL)
    pubsub = r.pubsub()
    await pubsub.subscribe(f"incident:{incident_id}")

    try:
        async for message in pubsub.listen():
            if message["type"] != "message":
                continue
            data = json.loads(message["data"])
            await websocket.send_json(data)
            if data.get("status") in ("complete", "error"):
                break
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.warning("WebSocket 스트리밍 중 오류 발생", exc_info=True)
    finally:
        await pubsub.unsubscribe(f"incident:{incident_id}")
        await r.aclose()
