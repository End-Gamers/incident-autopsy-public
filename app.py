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
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest
from starlette.responses import Response as StarletteResponse

from db.sqlite_repo import SQLiteRepo
from routers import incident, report, rca, improvement, dashboard, resolution, pull as pull_router
from routers import loki as loki_router
from routers import chat as chat_router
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


_TEAM_COOKIE = "team_id"
_TEAM_COOKIE_MAX_AGE = 86400 * 30  # 30일


class TeamMiddleware(BaseHTTPMiddleware):
    """팀 워크스페이스 쿠키를 읽어 request.state.team_id에 주입하는 미들웨어"""

    async def dispatch(self, request: StarletteRequest, call_next):
        """쿠키에서 team_id를 읽어 요청 컨텍스트에 주입한다."""
        team_id = request.cookies.get(_TEAM_COOKIE, "default")
        # 유효하지 않은 team_id 방어 (영문자/숫자/하이픈만 허용)
        if not re.match(r'^[a-zA-Z0-9가-힣_\-]{1,40}$', team_id):
            team_id = "default"
        request.state.team_id = team_id
        return await call_next(request)


# Bedrock 네이티브 API 키 검증 시 사용하는 모델 ID
_BEDROCK_MODEL_ID = "us.anthropic.claude-sonnet-4-6"

db = SQLiteRepo()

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
app.add_middleware(TeamMiddleware)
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


@app.get("/chat")
def chat_page():
    """채팅 페이지를 반환한다."""
    return FileResponse(
        "chat.html",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/")
def index():
    """루트 경로 접근 시 메인 화면(index.html)을 반환한다."""
    return FileResponse(
        "static/index.html",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/team")
def get_team(request: StarletteRequest):
    """현재 팀 워크스페이스 정보를 반환한다."""
    return {"team_id": request.state.team_id}


@app.post("/api/team")
def set_team(request: StarletteRequest):
    """팀 워크스페이스를 전환하고 쿠키를 설정한다."""
    import json as _json
    body = {}
    # 동기 핸들러에서 body 읽기는 불가 — query param 방식 사용
    team_id = request.query_params.get("team_id", "default")
    if not re.match(r'^[a-zA-Z0-9가-힣_\-]{1,40}$', team_id):
        return JSONResponse({"error": "유효하지 않은 팀 이름입니다."}, status_code=400)
    response = JSONResponse({"team_id": team_id, "message": f"팀 '{team_id}'로 전환했습니다."})
    response.set_cookie(
        key=_TEAM_COOKIE,
        value=team_id,
        max_age=_TEAM_COOKIE_MAX_AGE,
        httponly=False,  # JS에서 읽을 수 있도록
        samesite="lax",
    )
    return response


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=False)
