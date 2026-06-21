import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager

import httpx
from dotenv import load_dotenv

# .env를 가장 먼저 로드해야 모듈 임포트 시점의 os.getenv()가 올바른 값을 읽는다
load_dotenv()

logging.basicConfig(
    level=logging.DEBUG if os.getenv("DEBUG", "").lower() in ("1", "true", "yes") else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest
from starlette.responses import Response as StarletteResponse

from db.sqlite_repo import SQLiteRepo
from routers import incident, report, rca, improvement, dashboard, resolution, pull as pull_router
from routers import loki as loki_router
from routers import chat as chat_router
from routers import slack_report as slack_report_router
from routers.v1_api import router as v1_router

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

# APP_BASE_PATH가 설정된 환경(dev)에서 HTML 절대경로를 prefix 포함 경로로 치환해 서빙한다.
# 예: APP_BASE_PATH=/dev → href="/app" → href="/dev/app", fetch('/api/...') → fetch('/dev/api/...')
_BASE_PATH = os.getenv("APP_BASE_PATH", "")


def _html_response(file_path: str) -> HTMLResponse | FileResponse:
    """HTML 파일을 읽어 APP_BASE_PATH에 맞게 절대경로를 치환하여 반환한다.

    Args:
        file_path: 서빙할 HTML 파일 경로
    Returns:
        APP_BASE_PATH 미설정 시 FileResponse, 설정 시 경로 치환된 HTMLResponse
    """
    if not _BASE_PATH:
        return FileResponse(file_path, headers={"Cache-Control": "no-store"})
    with open(file_path, encoding="utf-8") as f:
        content = f.read()
    b = _BASE_PATH
    content = content.replace('href="/', f'href="{b}/')
    content = content.replace("href='/", f"href='{b}/")
    content = content.replace('src="/', f'src="{b}/')
    content = content.replace("src='/", f"src='{b}/")
    content = content.replace("fetch('/", f"fetch('{b}/")
    content = content.replace('fetch("/', f'fetch("{b}/')
    return HTMLResponse(content=content, headers={"Cache-Control": "no-store"})


# ── Pull 루프 전역 상태 ────────────────────────────────────────────────────────
_pull_task: asyncio.Task | None = None
_pull_running: bool = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작 시 DB 초기화. Pull 루프는 수동으로 시작/중지."""
    db.init_db()
    yield
    # 앱 종료 시 실행 중인 pull 루프 정리
    global _pull_task
    if _pull_task and not _pull_task.done():
        _pull_task.cancel()
        try:
            await _pull_task
        except asyncio.CancelledError:
            pass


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
app.include_router(pull_router.router)
app.include_router(loki_router.router)
app.include_router(chat_router.router)
app.include_router(slack_report_router.router)


@app.get("/chat")
def chat_page():
    """채팅 페이지를 반환한다."""
    return _html_response("chat.html")


@app.get("/")
def landing():
    """루트 경로 접근 시 랜딩 페이지를 반환한다."""
    return _html_response("static/landing.html")


@app.get("/app")
def index():
    """앱 메인 화면(index.html)을 반환한다."""
    return _html_response("static/index.html")


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=False)
