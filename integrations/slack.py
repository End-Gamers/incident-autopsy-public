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
