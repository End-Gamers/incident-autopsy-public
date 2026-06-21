"""incident_api에서 에러 인시던트를 pull해 분석 큐에 등록한다.

흐름:
  1. GET /api/incidents?error_only=true&since=<last_ts>  → GUID 목록
  2. GET /api/incidents/<guid>                            → 4개 로그 파일
  3. 4개 파일 합치기 → log_content
  4. SQLiteRepo.create_incident() + analyze_log_task.delay()
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

INCIDENT_API_URL = os.getenv("INCIDENT_API_URL", "http://localhost:8001")

# 마지막 pull 시각 + 처리한 GUID 목록을 여기에 저장 (APP_ENV별로 파일 분리)
_env = os.getenv("APP_ENV", "production")
_STATE_FILE = Path(__file__).parent.parent / f".pull_state_{_env}.json"


def _load_state() -> dict:
    if _STATE_FILE.exists():
        try:
            return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"last_pull_ts": 0, "pulled_guids": []}


def _save_state(state: dict) -> None:
    _STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _merge_logs(guid: str, meta: dict, logs: dict) -> str:
    """4개 로그 파일을 하나의 텍스트로 합쳐 AI에 전달할 log_content 생성."""
    header = (
        f"# INCIDENT GUID : {guid}\n"
        f"# tx_code       : {meta.get('tx_code', '-')}\n"
        f"# error_type    : {meta.get('error_type', '-')}\n"
        f"# timestamp     : {meta.get('timestamp_iso', '-')}\n"
        f"{'=' * 80}\n\n"
    )
    order = [
        "jennifer-transaction.log",
        "applog.log",
        "modern-rest.log",
        "application.log",
    ]
    sections = []
    for fname in order:
        content = logs.get(fname, "").strip()
        if content:
            sections.append(f"{'─' * 40}\n# {fname}\n{'─' * 40}\n{content}")

    return header + "\n\n".join(sections)


async def pull_and_submit(ai_provider: str = "claude") -> int:
    """incident_api에서 새 에러 인시던트를 pull해 분석 큐에 등록한다.

    Returns:
        등록된 인시던트 수
    """
    # 지연 임포트 — Celery worker와 순환 참조 방지
    from db.sqlite_repo import SQLiteRepo
    from services.settings_service import SettingsService
    from tasks.analyze_task import analyze_log_task
    from tasks.notify_task import notify_analysis_started_task

    state = _load_state()
    since_ts: int = state["last_pull_ts"]
    pulled_guids: set[str] = set(state.get("pulled_guids", []))
    new_pull_ts = int(datetime.now(tz=timezone.utc).timestamp())
    submitted = 0

    db = SQLiteRepo()
    api_key = SettingsService(db).get_api_key(ai_provider)
    if not api_key:
        logger.warning("pull: %s API 키 미설정 — 건너뜀", ai_provider)
        return 0

    async with httpx.AsyncClient(timeout=30) as client:
        # ── 에러 인시던트 목록 조회 ───────────────────────────────────────────
        params: dict = {"error_only": "true", "limit": "50"}
        if since_ts:
            params["since"] = str(since_ts)

        try:
            resp = await client.get(f"{INCIDENT_API_URL}/api/incidents", params=params)
            resp.raise_for_status()
        except httpx.ConnectError:
            # incident_api가 꺼져 있을 때 — 60초마다 스팸되지 않도록 WARNING만 출력
            logger.warning("pull: incident_api(%s) 연결 불가 — 다음 주기에 재시도", INCIDENT_API_URL)
            return 0
        except Exception:
            logger.error("pull: incident_api 목록 조회 실패", exc_info=True)
            return 0

        incidents = resp.json().get("incidents", [])
        logger.info(
            "pull: %d개 에러 인시던트 발견 (since=%s)",
            len(incidents),
            since_ts or "처음",
        )

        # ── 각 인시던트 처리 ────────────────────────────────────────────────
        _REAL_ERRORS = {"SQLEXCEPTION", "TIMEOUT", "NULLPOINTER"}

        for inc in incidents:
            guid = inc.get("guid", "")
            if not guid or guid in pulled_guids:
                continue
            # INCIDENT_META 생성 전 레거시 or 오탐 제거
            if inc.get("error_type") not in _REAL_ERRORS:
                continue

            # 로그 파일 4개 조회
            try:
                log_resp = await client.get(f"{INCIDENT_API_URL}/api/incidents/{guid}")
                log_resp.raise_for_status()
            except Exception:
                logger.warning("pull: guid=%s 로그 조회 실패", guid[:16])
                continue

            logs = log_resp.json().get("logs", {})
            log_content = _merge_logs(guid, inc, logs)
            filename = f"auto_{guid[:16]}.log"

            # DB 등록
            incident_id = str(uuid.uuid4())
            db.create_incident({
                "id": incident_id,
                "log_filename": filename,
                "ai_provider": ai_provider,
                "status": "pending",
                "analysis_result": None,
                "report_content": None,
                "error_type": inc.get("error_type", ""),
            })

            # Celery 분석 태스크 등록 — rate limit 방지용 countdown으로 분산
            # Celery 큐 등록 fire-and-forget
            from concurrent.futures import ThreadPoolExecutor
            _cd = submitted * 5
            _inc_id, _fname, _content = incident_id, filename, log_content

            def _enqueue_bg():
                from tasks.analyze_task import run_analysis_direct
                from tasks.celery_app import is_redis_available
                if is_redis_available():
                    try:
                        notify_analysis_started_task.delay(_inc_id, _fname)
                        analyze_log_task.apply_async(
                            args=[_inc_id, _content, ai_provider, api_key, None],
                            countdown=_cd,
                        )
                        return
                    except Exception as e:
                        logger.warning("pull: Celery 큐 등록 실패 — 직접 실행으로 폴백 (%s)", e)
                else:
                    logger.info("pull: Redis 미실행 — 직접 분석 실행 (incident_id=%s)", _inc_id[:8])
                run_analysis_direct(_inc_id, _content, ai_provider, api_key)

            _pool = ThreadPoolExecutor(max_workers=1)
            _pool.submit(_enqueue_bg)
            _pool.shutdown(wait=False)

            pulled_guids.add(guid)
            submitted += 1
            logger.info(
                "pull: guid=%s... (%s/%s) → incident_id=%s 등록",
                guid[:16], inc.get("tx_code"), inc.get("error_type"), incident_id[:8],
            )

    # 상태 저장 (GUID는 최근 2000개만 유지)
    _save_state({
        "last_pull_ts": new_pull_ts,
        "pulled_guids": list(pulled_guids)[-2000:],
    })

    return submitted
