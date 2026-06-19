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
def notify_initial_report_task(
    incident_id: str,
    filename: str,
    recognized_at: str,
    severity: str | None = None,
    assignee: str | None = None,
    current_status: str = "장애 인지 — 원인 분석 중",
    channels: list | None = None,
):
    """최초보고 Slack 알림을 비동기로 전송한다.

    Args:
        incident_id: 인시던트 ID
        filename: 업로드된 로그 파일명
        recognized_at: 장애 인지 시각 (ISO-8601)
        severity: 심각도, 미파악 시 None
        assignee: 담당자 표시명
        current_status: 현재 대응 상태
        channels: 추가 전송 채널 목록 (SLACK_REPORT_CHANNEL에 합산)
    """
    from integrations.slack import SlackNotifier

    SlackNotifier().notify_initial_report(
        incident_id, filename, recognized_at, severity, assignee, current_status, channels
    )


@app.task
def notify_interim_report_task(
    incident_id: str,
    cause: str,
    affected_services: list,
    response_status: str,
    estimated_recovery: str | None = None,
    channels: list | None = None,
):
    """중간보고 Slack 알림을 비동기로 전송한다.

    Args:
        incident_id: 인시던트 ID
        cause: AI가 분석한 장애 원인
        affected_services: 영향받는 서비스/컴포넌트 목록
        response_status: 현재 대응 진행 상황
        estimated_recovery: 예상 복구 시각, 미정 시 None
        channels: 추가 전송 채널 목록 (SLACK_REPORT_CHANNEL에 합산)
    """
    from integrations.slack import SlackNotifier

    SlackNotifier().notify_interim_report(
        incident_id, cause, affected_services, response_status, estimated_recovery, channels
    )


@app.task
def notify_final_report_task(
    incident_id: str,
    root_cause: str,
    resolved_at: str,
    approver: str,
    preventive_actions: str,
    channels: list,
    report_url: str | None = None,
):
    """최종보고 Slack 알림을 비동기로 전송한다.

    RCA 승인 시 지정한 전파 채널과 SLACK_REPORT_CHANNEL 모두에 전송한다.

    Args:
        incident_id: 인시던트 ID
        root_cause: 최종 확정 장애 원인
        resolved_at: 복구 완료 시각 (ISO-8601)
        approver: RCA 승인자 이름
        preventive_actions: 재발방지 조치 내용
        channels: RCA 승인 시 지정한 전파 채널 목록 (SLACK_REPORT_CHANNEL에 합산)
        report_url: S3 presigned URL, 없으면 None
    """
    from integrations.slack import SlackNotifier

    SlackNotifier().notify_final_report(
        incident_id, root_cause, resolved_at, approver, preventive_actions, channels, report_url
    )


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
