"""Pull 루프 시작/중지/상태 제어 + GUID 단건 조회 라우터."""
import asyncio
import json
import logging
import os
import uuid
from pathlib import Path

import httpx
from fastapi import APIRouter
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/pull", tags=["pull"])

_pull_task: asyncio.Task | None = None
_pull_running: bool = False
_pull_ai_provider: str = "claude"


class PullStartRequest(BaseModel):
    """Pull 루프 시작 요청 바디."""
    ai_provider: str = "claude"


class FetchGuidRequest(BaseModel):
    """GUID 단건 조회 요청 바디."""
    guid: str
    ai_provider: str = "claude"


@router.post("/start")
async def pull_start(body: PullStartRequest):
    """Pull 루프를 시작한다. 이미 실행 중이면 현재 상태를 반환한다.

    Args:
        body: ai_provider 필드를 포함한 시작 요청
    """
    global _pull_task, _pull_running, _pull_ai_provider
    if _pull_running and _pull_task and not _pull_task.done():
        return {"status": "already_running", "ai_provider": _pull_ai_provider}
    from tasks.pull_task import pull_loop
    _pull_ai_provider = body.ai_provider
    _pull_task = asyncio.create_task(pull_loop(_pull_ai_provider))
    _pull_running = True
    logger.info("pull_loop 시작 — ai_provider=%s", _pull_ai_provider)
    return {"status": "started", "ai_provider": _pull_ai_provider}


@router.post("/stop")
async def pull_stop():
    """실행 중인 Pull 루프를 중지한다."""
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


@router.get("/status")
async def pull_status():
    """Pull 루프의 현재 상태를 반환한다."""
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
        "interval_seconds": int(os.getenv("PULL_INTERVAL_SECONDS", "60")),
        "ai_provider": _pull_ai_provider if running else "",
        "last_pull_ts": last_pull,
        "total_pulled": pulled_count,
    }


@router.post("/fetch-guid")
async def fetch_guid(body: FetchGuidRequest):
    """특정 GUID의 로그를 incident_api에서 가져와 즉시 분석 큐에 등록한다.

    Args:
        body: guid와 ai_provider 필드를 포함한 요청
    Returns:
        등록된 incident_id 또는 오류 메시지
    """
    from db.sqlite_repo import SQLiteRepo
    from integrations.log_puller import _merge_logs
    from services.settings_service import SettingsService
    from tasks.analyze_task import analyze_log_task
    from tasks.notify_task import notify_analysis_started_task

    guid = body.guid.strip()
    ai_provider = body.ai_provider
    incident_api_url = os.getenv("INCIDENT_API_URL", "http://localhost:8001")

    db = SQLiteRepo()
    api_key = SettingsService(db).get_api_key(ai_provider)
    if not api_key:
        return {"error": f"{ai_provider} API 키가 설정되지 않았습니다."}

    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.get(f"{incident_api_url}/api/incidents/{guid}")
            resp.raise_for_status()
        except httpx.ConnectError:
            logger.warning("fetch-guid: incident_api(%s) 연결 불가", incident_api_url)
            return {"error": f"incident_api({incident_api_url})에 연결할 수 없습니다. 서버가 실행 중인지 확인하세요."}
        except Exception as e:
            logger.warning("fetch-guid: guid=%s 조회 실패 — %s", guid[:16], e)
            return {"error": f"GUID를 찾을 수 없습니다: {guid}"}

        data = resp.json()
        logs = data.get("logs", {})
        # meta는 별도 키에 있거나 루트 레벨에 인라인으로 있을 수 있음
        meta = data.get("meta") or {k: data[k] for k in ("tx_code", "error_type", "timestamp_iso") if k in data}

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
        "error_type": meta.get("error_type", ""),
    })

    # Celery 큐 등록은 fire-and-forget — Redis 블로킹이 응답을 지연시키지 않도록 백그라운드 스레드에서 처리
    from concurrent.futures import ThreadPoolExecutor

    def _enqueue_bg():
        from tasks.analyze_task import run_analysis_direct
        from tasks.celery_app import is_redis_available
        if is_redis_available():
            try:
                notify_analysis_started_task.delay(incident_id, filename)
                analyze_log_task.apply_async(
                    args=[incident_id, log_content, ai_provider, api_key, None],
                )
                return
            except Exception as e:
                logger.warning("fetch-guid: Celery 큐 등록 실패 — 직접 실행으로 폴백 (%s)", e)
        else:
            logger.info("fetch-guid: Redis 미실행 — 직접 분석 실행 (incident_id=%s)", incident_id[:8])
        run_analysis_direct(incident_id, log_content, ai_provider, api_key)

    pool = ThreadPoolExecutor(max_workers=1)
    pool.submit(_enqueue_bg)
    pool.shutdown(wait=False)

    logger.info("fetch-guid: guid=%s → incident_id=%s 등록 (ai=%s)", guid[:16], incident_id[:8], ai_provider)
    return {"status": "submitted", "incident_id": incident_id, "filename": filename}
