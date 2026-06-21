import json
import logging
import os

import redis

from tasks.celery_app import app, REDIS_URL

logger = logging.getLogger(__name__)

# Redis 연결 풀: Celery worker 프로세스당 한 번만 생성
_redis_pool = redis.ConnectionPool.from_url(REDIS_URL)


def run_analysis_direct(
    incident_id: str,
    log_content: str,
    provider: str,
    api_key: str,
    aws_credentials: dict | None = None,
) -> dict:
    """Celery 없이 현재 스레드에서 직접 로그 분석을 실행한다. Redis 미실행 시 폴백으로 사용.

    Args:
        incident_id: 인시던트 ID
        log_content: 분석할 로그 텍스트
        provider: AI 제공사 식별자
        api_key: 해당 제공사의 API 키
        aws_credentials: Bedrock 전용 임시 자격증명 딕셔너리 (선택)
    Returns:
        분석 결과 딕셔너리
    """
    from db.sqlite_repo import SQLiteRepo
    from services.ai_dispatcher import AIDispatcher
    from storage.s3_client import S3Client

    logger.info("직접 분석 실행 (Celery 없음) — incident_id=%s, provider=%s", incident_id[:8], provider)
    db = SQLiteRepo()
    db.update_incident(incident_id, {"status": "analyzing"})

    try:
        dispatcher = AIDispatcher()
        result = dispatcher.dispatch(provider, log_content, api_key, aws_credentials=aws_credentials)

        s3 = S3Client()
        try:
            s3.save_analysis(incident_id, result)
        except Exception:
            logger.warning("S3 분석 결과 저장 실패 — 로컬 환경에서 계속 진행", exc_info=True)

        incident = db.get_incident(incident_id) or {}
        db.update_incident(incident_id, {
            "status": "completed",
            "analysis_result": json.dumps(result, ensure_ascii=False),
        })

        try:
            from services.report_generator import ReportGenerator
            from services.report_file_generator import ReportFileGenerator
            report_text = ReportGenerator().generate(
                result,
                incident.get("log_filename", ""),
                incident.get("ai_provider", provider),
            )
            pdf_bytes, _ = ReportFileGenerator().generate(report_text, "application/pdf")
            s3.upload_pdf(incident_id, pdf_bytes)
            logger.info("초안 보고서 PDF S3 저장 완료 — incident_id=%s", incident_id[:8])
        except Exception:
            logger.warning("초안 보고서 PDF 저장 실패 — 계속 진행", exc_info=True)

        # 중간보고 Slack 알림 (동기 직접 전송)
        try:
            from integrations.slack import SlackNotifier
            affected = result.get("affected_components", [])
            if isinstance(affected, str):
                affected = [affected]
            SlackNotifier().notify_interim_report(
                incident_id,
                result.get("cause", ""),
                affected,
                "AI 분석 완료 — RCA 검토 중",
            )
        except Exception:
            logger.warning("중간보고 Slack 알림 실패", exc_info=True)

        logger.info("직접 분석 완료 — incident_id=%s", incident_id[:8])
        return result

    except Exception as exc:
        logger.error("직접 분석 실패 — incident_id=%s: %s", incident_id[:8], exc)
        db.update_incident(incident_id, {"status": "error"})
        return {}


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

        s3 = S3Client()
        try:
            s3.save_analysis(incident_id, result)
        except Exception:
            logger.warning("S3 분석 결과 저장 실패 — 로컬 환경에서 계속 진행", exc_info=True)

        # 분석 결과와 완료 상태를 DB에 반영한다 (RCA 승인 흐름에서 status 체크 필요)
        db = SQLiteRepo()
        incident = db.get_incident(incident_id) or {}
        db.update_incident(incident_id, {
            "status": "completed",
            "analysis_result": json.dumps(result, ensure_ascii=False),
        })

        # 분석 완료 즉시 초안 보고서 PDF를 S3에 저장한다
        try:
            from services.report_generator import ReportGenerator
            from services.report_file_generator import ReportFileGenerator
            report_text = ReportGenerator().generate(
                result,
                incident.get("log_filename", ""),
                incident.get("ai_provider", provider),
            )
            pdf_bytes, _ = ReportFileGenerator().generate(report_text, "application/pdf")
            s3.upload_pdf(incident_id, pdf_bytes)
            logger.info("초안 보고서 PDF S3 저장 완료 — incident_id=%s", incident_id[:8])
        except Exception:
            logger.warning("초안 보고서 PDF 저장 실패 — 계속 진행", exc_info=True)

        _publish_progress(incident_id, "complete", "분석 완료")

        notify_analysis_complete_task.delay(incident_id, result.get("cause", ""))

        from tasks.notify_task import notify_interim_report_task
        affected = result.get("affected_components", [])
        if isinstance(affected, str):
            affected = [affected]
        notify_interim_report_task.delay(
            incident_id,
            result.get("cause", ""),
            affected,
            "AI 분석 완료 — RCA 검토 중",
        )

        return result

    except Exception as exc:
        _publish_progress(incident_id, "error", f"분석 실패: {str(exc)}")
        if self.request.retries >= self.max_retries:
            # 모든 재시도 소진 — DB 상태를 'error'로 갱신하여 RCA 화면에 표시
            SQLiteRepo().update_incident(incident_id, {"status": "error"})
        # Rate limit(429)은 65초 후 재시도, 그 외는 10초
        delay = 65 if "429" in str(exc) or "rate limit" in str(exc).lower() else 10
        raise self.retry(exc=exc, countdown=delay)


def _publish_progress(incident_id: str, status: str, message: str):
    """Redis Pub/Sub으로 WebSocket 진행상황을 발행한다.

    Args:
        incident_id: 인시던트 ID
        status: 상태 코드 (analyzing/complete/error)
        message: 사용자에게 표시할 메시지
    """
    r = redis.Redis(connection_pool=_redis_pool)
    r.publish(f"incident:{incident_id}", json.dumps({"status": status, "message": message}))
