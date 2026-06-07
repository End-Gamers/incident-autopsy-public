"""Pull 루프 시작/중지/상태 제어 라우터."""
import asyncio
import json
import logging
import os
from pathlib import Path

from fastapi import APIRouter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/pull", tags=["pull"])

_pull_task: asyncio.Task | None = None
_pull_running: bool = False


@router.post("/start")
async def pull_start():
    global _pull_task, _pull_running
    if _pull_running and _pull_task and not _pull_task.done():
        return {"status": "already_running"}
    from tasks.pull_task import pull_loop
    _pull_task = asyncio.create_task(pull_loop())
    _pull_running = True
    logger.info("pull_loop 시작")
    return {"status": "started"}


@router.post("/stop")
async def pull_stop():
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
