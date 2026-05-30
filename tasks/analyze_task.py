import json
import logging
import os

import redis

from tasks.celery_app import app, REDIS_URL

logger = logging.getLogger(__name__)

# Redis 연결 풀: Celery worker 프로세스당 한 번만 생성
_redis_pool = redis.ConnectionPool.from_url(REDIS_URL)


@app.task(bind=True, max_retries=3, default_retry_delay=10)
def analyze_log_task(
    self,
    incident_id: str,
    log_content: str,
    provider: str,
    api_key: str,
    aws_credentials: dict | None = None,
):
    """로그 분석을 비동기 백그라운드 작업으로 실행한다.

    Args:
        incident_id: 인시던트 ID (WebSocket 채널 식별용)
        log_content: 분석할 로그 텍스트
        provider: AI 제공사 식별자 (bedrock/grok 등)
        api_key: 해당 제공사의 API 키
        aws_credentials: Bedrock 전용 임시 자격증명 딕셔너리 (선택)
    Returns:
        분석 결과 딕셔너리 (cause, evidence, impact, recommendation)
    """
    from db.sqlite_repo import SQLiteRepo
    from services.ai_dispatcher import AIDispatcher
    from storage.s3_client import S3Client
    from tasks.notify_task import notify_analysis_complete_task

    try:
        _publish_progress(incident_id, "analyzing", "AI 분석 중...")

        dispatcher = AIDispatcher()
        result = dispatcher.dispatch(provider, log_content, api_key, aws_credentials=aws_credentials)

        S3Client().save_analysis(incident_id, result)

        # 분석 결과와 완료 상태를 DB에 반영한다 (RCA 승인 흐름에서 status 체크 필요)
        db = SQLiteRepo()
        db.update_incident(incident_id, {
            "status": "completed",
            "analysis_result": json.dumps(result, ensure_ascii=False),
        })

        _publish_progress(incident_id, "complete", "분석 완료")

        notify_analysis_complete_task.delay(incident_id, result.get("cause", ""))

        # RAG: 1차 분석 결과로 유사 이력 검색 (API 호출 없음 — 임베딩 검색만)
        try:
            from services.rag_service import search_similar_context
            rag_context = search_similar_context(result, exclude_id=incident_id)
            if rag_context:
                db.update_incident(incident_id, {"rag_context": rag_context})
                _publish_progress(incident_id, "rag_ready", "유사 장애 이력 발견")
                logger.debug("[analyze_task] RAG 컨텍스트 저장 완료: %s", incident_id)
        except Exception as rag_exc:
            logger.warning("[analyze_task] RAG 검색 실패 (분석 완료): %s", rag_exc)

        return result

    except Exception as exc:
        _publish_progress(incident_id, "error", f"분석 실패: {str(exc)}")
        if self.request.retries >= self.max_retries:
            # 모든 재시도 소진 — DB 상태를 'error'로 갱신하여 RCA 화면에 표시
            SQLiteRepo().update_incident(incident_id, {"status": "error"})
        raise self.retry(exc=exc)


def _publish_progress(incident_id: str, status: str, message: str):
    """Redis Pub/Sub으로 WebSocket 진행상황을 발행한다.

    Args:
        incident_id: 인시던트 ID
        status: 상태 코드 (analyzing/complete/error)
        message: 사용자에게 표시할 메시지
    """
    r = redis.Redis(connection_pool=_redis_pool)
    r.publish(f"incident:{incident_id}", json.dumps({"status": status, "message": message}))
