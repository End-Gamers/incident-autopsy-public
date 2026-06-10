"""Loki 기반 GUID 로그 조회 및 AI 분석 라우터.

EC2 서버에서 실행 중인 Loki에 GUID로 로그를 조회하고,
텍스트로 반환하거나 AI 분석을 동기 실행한다.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.sqlite_repo import SQLiteRepo

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/loki", tags=["loki"])

LOKI_URL = os.getenv("LOKI_URL", "http://localhost:3100")


# ── 요청 모델 ───────────────────────────────────────────────────────────────

class LokiQueryRequest(BaseModel):
    """Loki 로그 조회 요청 바디"""
    guid: str
    hours: int = 1            # 조회 시간 범위 (기본 1시간)
    job: str = "banking-app"  # Loki job 레이블


class LokiAnalyzeRequest(BaseModel):
    """Loki 로그 AI 분석 요청 바디"""
    log_text: str
    ai_provider: str
    guid: str = ""


# ── 내부 유틸 ───────────────────────────────────────────────────────────────

def _parse_loki_response(data: dict) -> list[str]:
    """Loki query_range 응답을 'YYYY-MM-DD HH:MM:SS.mmm  {log_line}' 형식으로 변환한다.

    Args:
        data: Loki API JSON 응답
    Returns:
        타임스탬프 오름차순 정렬된 로그 라인 리스트
    """
    entries: list[tuple[int, str]] = []
    for stream in data.get("data", {}).get("result", []):
        for ns_str, line in stream.get("values", []):
            ts_sec = int(ns_str) / 1e9
            dt = datetime.fromtimestamp(ts_sec).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            entries.append((int(ns_str), f"{dt}  {line}"))
    entries.sort(key=lambda x: x[0])
    return [text for _, text in entries]


# ── 1단계: Loki 로그 조회 ───────────────────────────────────────────────────

@router.post("/query")
async def loki_query(body: LokiQueryRequest):
    """GUID로 Loki 로그를 조회하고 가독성 좋은 텍스트로 반환한다.

    Args:
        body: guid, hours(기본 1시간), job(기본 banking-app)
    Returns:
        log_text(포맷된 로그 전문), line_count, stream_count
    """
    now_ns = int(time.time() * 1e9)
    start_ns = int((time.time() - body.hours * 3600) * 1e9)

    params = {
        "query": f'{{job="{body.job}"}} |= "{body.guid}"',
        "start": str(start_ns),
        "end":   str(now_ns),
        "limit": 5000,
        "direction": "forward",
    }

    logger.debug("[Loki] query=%s start=%d", params["query"], start_ns)

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                f"{LOKI_URL}/loki/api/v1/query_range", params=params
            )
            resp.raise_for_status()
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail=f"Loki 서버({LOKI_URL})에 연결할 수 없습니다. 서버가 실행 중인지 확인하세요.",
        )
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=502, detail=f"Loki 쿼리 오류: {e.response.status_code}")

    data = resp.json()
    lines = _parse_loki_response(data)

    if not lines:
        raise HTTPException(
            status_code=404,
            detail=f"조회된 로그가 없습니다. (GUID={body.guid}, 시간 범위: {body.hours}시간)",
        )

    stream_count = len(data.get("data", {}).get("result", []))
    logger.info("[Loki] guid=%s → %d줄 / %d스트림", body.guid[:16], len(lines), stream_count)

    return {
        "log_text":     "\n".join(lines),
        "line_count":   len(lines),
        "stream_count": stream_count,
    }


# ── 2단계: 로그 텍스트 → AI 분석 ───────────────────────────────────────────

@router.post("/analyze")
def loki_analyze(body: LokiAnalyzeRequest):
    """Loki에서 가져온 로그 텍스트를 AI로 동기 분석하고 결과를 반환한다.

    Args:
        body: log_text(로그 전문), ai_provider, guid(파일명 생성용)
    Returns:
        analysis_result, report_content, past_incidents 포함 분석 결과
    """
    from services.ai_dispatcher import AIDispatcher
    from services.rag_service import search_similar_incidents
    from services.report_generator import ReportGenerator
    from services.settings_service import SettingsService

    db = SQLiteRepo()
    api_key = SettingsService(db).get_api_key(body.ai_provider)
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"{body.ai_provider} API 키가 설정되지 않았습니다.",
        )

    analysis_result = AIDispatcher().dispatch(body.ai_provider, body.log_text, api_key)

    guid_prefix = body.guid[:16] if body.guid else "query"
    filename = f"loki_{guid_prefix}.log"
    report_content = ReportGenerator().generate(analysis_result, filename, body.ai_provider)

    past_incidents = None
    try:
        past_incidents = search_similar_incidents(analysis_result)
    except Exception as e:
        logger.debug("[Loki analyze] RAG 검색 스킵: %s", e)

    logger.info("[Loki] analyze 완료: provider=%s guid=%s", body.ai_provider, guid_prefix)

    return {
        "status":          "completed",
        "ai_provider":     body.ai_provider,
        "log_filename":    filename,
        "analysis_result": analysis_result,
        "report_content":  report_content,
        "past_incidents":  past_incidents,
    }
