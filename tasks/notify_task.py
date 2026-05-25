from tasks.celery_app import app


@app.task
def notify_analysis_started_task(incident_id: str, filename: str):
    """AI 분석 시작 Slack 알림을 비동기로 전송한다.

    Args:
        incident_id: 인시던트 ID
        filename: 업로드된 로그 파일명
    """
    from integrations.slack import SlackNotifier

    SlackNotifier().notify_analysis_started(incident_id, filename)


@app.task
def notify_analysis_complete_task(incident_id: str, cause: str):
    """AI 분석 완료 Slack 알림을 비동기로 전송한다.

    Args:
        incident_id: 인시던트 ID
        cause: 장애 원인 요약
    """
    from integrations.slack import SlackNotifier

    SlackNotifier().notify_analysis_complete(incident_id, cause)


@app.task
def notify_rca_approved_task(incident_id: str, approver: str, channels: list):
    """RCA 승인 완료 Slack 알림을 비동기로 전송한다.

    Args:
        incident_id: 인시던트 ID
        approver: 승인자 이름
        channels: 전파 대상 채널 목록
    """
    from integrations.slack import SlackNotifier

    SlackNotifier().notify_rca_approved(incident_id, approver, channels)
