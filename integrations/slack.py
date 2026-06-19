import httpx
import os


class SlackNotifier:
    """Slack Webhook으로 알림을 전송하는 클라이언트"""

    def __init__(self):
        """환경변수 또는 Secrets Manager에서 Webhook URL을 읽어 초기화한다."""
        self.webhook_url = os.getenv("SLACK_WEBHOOK_URL", "")

    def _send(self, payload: dict) -> bool:
        """Slack Webhook에 HTTP POST 요청을 전송한다.

        Args:
            payload: Slack 메시지 페이로드
        Returns:
            전송 성공 여부
        """
        if not self.webhook_url:
            return False
        try:
            response = httpx.post(self.webhook_url, json=payload, timeout=5)
            return response.status_code == 200
        except Exception:
            return False

    def notify_analysis_started(self, incident_id: str, filename: str) -> bool:
        """AI 분석 시작 알림을 전송한다.

        Args:
            incident_id: 인시던트 ID
            filename: 업로드된 로그 파일명
        Returns:
            전송 성공 여부
        """
        return self._send({
            "text": f":mag: *장애 분석 시작*\n파일: `{filename}`\nID: `{incident_id}`"
        })

    def notify_analysis_complete(self, incident_id: str, cause: str) -> bool:
        """AI 분석 완료 알림을 전송한다.

        Args:
            incident_id: 인시던트 ID
            cause: AI가 판단한 장애 원인 요약
        Returns:
            전송 성공 여부
        """
        return self._send({
            "text": f":white_check_mark: *AI 분석 완료* — 검토 후 RCA 승인 요청\nID: `{incident_id}`\n원인: {cause}"
        })

    def notify_initial_report(
        self,
        incident_id: str,
        filename: str,
        recognized_at: str,
        severity: str | None = None,
        assignee: str | None = None,
        current_status: str = "장애 인지 — 원인 분석 중",
    ) -> bool:
        """최초보고 Block Kit 알림을 전송한다 (전자금융감독규정 제34조).

        Args:
            incident_id: 인시던트 ID
            filename: 업로드된 로그 파일명
            recognized_at: 장애 인지 시각 (ISO-8601)
            severity: 심각도 (CRITICAL/HIGH/MEDIUM/LOW), 미파악 시 None
            assignee: 담당자 표시명, 없으면 "미지정"
            current_status: 현재 대응 상태 문자열
        Returns:
            전송 성공 여부
        """
        return self._send({
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": "🚨 [최초보고] IT 장애 발생"},
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": f"*인시던트 ID*\n`{incident_id}`"},
                        {"type": "mrkdwn", "text": f"*인지 시각*\n{recognized_at}"},
                        {"type": "mrkdwn", "text": f"*장애 파일명*\n`{filename}`"},
                        {"type": "mrkdwn", "text": f"*심각도*\n{severity or '분석 중'}"},
                        {"type": "mrkdwn", "text": f"*담당자*\n{assignee or '미지정'}"},
                        {"type": "mrkdwn", "text": f"*현재 대응상태*\n{current_status}"},
                    ],
                },
                {
                    "type": "context",
                    "elements": [
                        {"type": "mrkdwn", "text": "전자금융감독규정 제34조 — 장애 인지 즉시 보고"},
                    ],
                },
            ]
        })

    def notify_interim_report(
        self,
        incident_id: str,
        cause: str,
        affected_services: list[str],
        response_status: str,
        estimated_recovery: str | None = None,
    ) -> bool:
        """중간보고 Block Kit 알림을 전송한다 (전자금융감독규정 제34조).

        Args:
            incident_id: 인시던트 ID
            cause: AI가 분석한 장애 원인
            affected_services: 영향받는 서비스/컴포넌트 목록
            response_status: 현재 대응 진행 상황
            estimated_recovery: 예상 복구 시각 또는 설명, 미정 시 None
        Returns:
            전송 성공 여부
        """
        services_str = ", ".join(affected_services) if affected_services else "미확인"
        return self._send({
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": "📋 [중간보고] 장애 대응 진행상황"},
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": f"*인시던트 ID*\n`{incident_id}`"},
                        {"type": "mrkdwn", "text": f"*AI 분석 원인*\n{cause or '분석 중'}"},
                        {"type": "mrkdwn", "text": f"*영향 서비스*\n{services_str}"},
                        {"type": "mrkdwn", "text": f"*대응 진행상황*\n{response_status}"},
                        {"type": "mrkdwn", "text": f"*예상 복구 시각*\n{estimated_recovery or '미정'}"},
                    ],
                },
                {
                    "type": "context",
                    "elements": [
                        {"type": "mrkdwn", "text": "전자금융감독규정 제34조 — 장기 장애 중간 진행상황 보고"},
                    ],
                },
            ]
        })

    def notify_final_report(
        self,
        incident_id: str,
        root_cause: str,
        resolved_at: str,
        approver: str,
        preventive_actions: str,
        channels: list[str],
        report_url: str | None = None,
    ) -> bool:
        """최종보고 Block Kit 알림을 전송한다 (전자금융감독규정 제34조).

        Args:
            incident_id: 인시던트 ID
            root_cause: 최종 확정 장애 원인
            resolved_at: 복구 완료 시각 (ISO-8601)
            approver: RCA 승인자 이름
            preventive_actions: 재발방지 조치 내용
            channels: 전파 대상 채널 목록
            report_url: S3 presigned URL (최종 보고서 다운로드 링크), 없으면 None
        Returns:
            전송 성공 여부
        """
        channel_str = ", ".join(channels) if channels else "없음"
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "✅ [최종보고] 장애 복구 완료 및 RCA 승인"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*인시던트 ID*\n`{incident_id}`"},
                    {"type": "mrkdwn", "text": f"*최종 원인*\n{root_cause or '미기재'}"},
                    {"type": "mrkdwn", "text": f"*복구 완료 시각*\n{resolved_at}"},
                    {"type": "mrkdwn", "text": f"*RCA 승인자*\n{approver}"},
                    {"type": "mrkdwn", "text": f"*재발방지 조치*\n{preventive_actions or '미기재'}"},
                    {"type": "mrkdwn", "text": f"*전파 채널*\n{channel_str}"},
                ],
            },
            {"type": "divider"},
        ]
        if report_url:
            blocks.append({
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "📄 최종 보고서 열기"},
                        "url": report_url,
                    }
                ],
            })
        blocks.append({
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": "전자금융감독규정 제34조 — 장애 종결 및 재발방지 조치 최종 보고"},
            ],
        })
        return self._send({"blocks": blocks})

    def notify_rca_approved(self, incident_id: str, approver: str, channels: list[str]) -> bool:
        """RCA 최종 승인 및 전파 알림을 전송한다.

        Args:
            incident_id: 인시던트 ID
            approver: 승인자 이름
            channels: 전파 대상 채널 목록
        Returns:
            전송 성공 여부
        """
        channel_str = ", ".join(channels) if channels else "없음"
        return self._send({
            "text": f":memo: *RCA 승인 완료*\nID: `{incident_id}`\n승인자: {approver}\n전파 채널: {channel_str}"
        })
