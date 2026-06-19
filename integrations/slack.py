import httpx
import os


class SlackNotifier:
    """Slack Bot Token(chat.postMessage) 또는 Webhook으로 알림을 전송하는 클라이언트.

    SLACK_BOT_TOKEN이 설정된 경우 Bot API를 우선 사용하며,
    보고 단계별 알림은 SLACK_REPORT_CHANNEL(쉼표 구분 다중 채널 지원)로 전송한다.
    Bot Token 미설정 시 SLACK_WEBHOOK_URL 폴백.
    """

    def __init__(self):
        """환경변수에서 Bot Token, Webhook URL, 기본 채널을 읽어 초기화한다."""
        self.bot_token = os.getenv("SLACK_BOT_TOKEN", "")
        self.webhook_url = os.getenv("SLACK_WEBHOOK_URL", "")
        # 쉼표 구분 다중 채널 지원 (예: "#장애보고,#개발팀")
        raw = os.getenv("SLACK_REPORT_CHANNEL", "")
        self.default_channels: list[str] = [c.strip() for c in raw.split(",") if c.strip()]

    # ── 저수준 전송 헬퍼 ──────────────────────────────────────────────────────

    def _post_to_channel(self, channel: str, payload: dict) -> bool:
        """Bot Token으로 단일 채널에 chat.postMessage를 전송한다.

        Args:
            channel: 전송 대상 채널명 또는 채널 ID
            payload: blocks/text 등 Slack 메시지 페이로드
        Returns:
            전송 성공 여부
        """
        if not self.bot_token:
            return False
        try:
            resp = httpx.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {self.bot_token}"},
                json={"channel": channel, **payload},
                timeout=5,
            )
            return resp.json().get("ok", False)
        except Exception:
            return False

    def _broadcast(self, channels: list[str], payload: dict) -> bool:
        """여러 채널에 동일한 메시지를 전송한다. 하나 이상 성공 시 True를 반환한다.

        Bot Token 미설정 시 Webhook으로 폴백하여 단일 전송한다.

        Args:
            channels: 전송 대상 채널 목록
            payload: Slack 메시지 페이로드
        Returns:
            하나 이상 채널 전송 성공 여부
        """
        if self.bot_token and channels:
            # 리스트 컴프리헨션으로 모든 채널에 전송 후 결과 집계 (any()의 단락평가 방지)
            results = [self._post_to_channel(ch, payload) for ch in channels]
            if any(results):
                return True
            # Bot API 전부 실패(권한 부족 등) → Webhook 폴백
        return self._send(payload)

    def _resolve_channels(self, extra: list[str] | None) -> list[str]:
        """환경변수 기본 채널과 추가 전달 채널을 합산하여 중복 없이 반환한다.

        Args:
            extra: 호출 측에서 추가 지정한 채널 목록 (없으면 None)
        Returns:
            전송 대상 채널 목록
        """
        merged = list(dict.fromkeys(self.default_channels + (extra or [])))
        return merged

    def _send(self, payload: dict) -> bool:
        """Webhook URL로 HTTP POST를 전송한다 (하위 호환용).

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

    # ── 기존 알림 (하위 호환 유지) ─────────────────────────────────────────────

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

    # ── 보고 절차별 Block Kit 알림 ─────────────────────────────────────────────

    def notify_initial_report(
        self,
        incident_id: str,
        filename: str,
        recognized_at: str,
        severity: str | None = None,
        assignee: str | None = None,
        current_status: str = "장애 인지 — 원인 분석 중",
        channels: list[str] | None = None,
    ) -> bool:
        """최초보고 Block Kit 알림을 전송한다 (전자금융감독규정 제34조).

        Args:
            incident_id: 인시던트 ID
            filename: 업로드된 로그 파일명
            recognized_at: 장애 인지 시각 (ISO-8601)
            severity: 심각도 (CRITICAL/HIGH/MEDIUM/LOW), 미파악 시 None
            assignee: 담당자 표시명, 없으면 "미지정"
            current_status: 현재 대응 상태 문자열
            channels: 추가 전송 채널 목록 (SLACK_REPORT_CHANNEL에 합산)
        Returns:
            전송 성공 여부
        """
        payload = {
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
        }
        return self._broadcast(self._resolve_channels(channels), payload)

    def notify_interim_report(
        self,
        incident_id: str,
        cause: str,
        affected_services: list[str],
        response_status: str,
        estimated_recovery: str | None = None,
        channels: list[str] | None = None,
    ) -> bool:
        """중간보고 Block Kit 알림을 전송한다 (전자금융감독규정 제34조).

        Args:
            incident_id: 인시던트 ID
            cause: AI가 분석한 장애 원인
            affected_services: 영향받는 서비스/컴포넌트 목록
            response_status: 현재 대응 진행 상황
            estimated_recovery: 예상 복구 시각 또는 설명, 미정 시 None
            channels: 추가 전송 채널 목록 (SLACK_REPORT_CHANNEL에 합산)
        Returns:
            전송 성공 여부
        """
        services_str = ", ".join(affected_services) if affected_services else "미확인"
        payload = {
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
        }
        return self._broadcast(self._resolve_channels(channels), payload)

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

        RCA 승인 시 지정한 전파 채널과 SLACK_REPORT_CHANNEL 모두에 전송한다.

        Args:
            incident_id: 인시던트 ID
            root_cause: 최종 확정 장애 원인
            resolved_at: 복구 완료 시각 (ISO-8601)
            approver: RCA 승인자 이름
            preventive_actions: 재발방지 조치 내용
            channels: RCA 승인 시 지정한 전파 채널 목록
            report_url: S3 presigned URL (최종 보고서 다운로드 링크), 없으면 None
        Returns:
            전송 성공 여부
        """
        all_channels = self._resolve_channels(channels)
        channel_str = ", ".join(all_channels) if all_channels else "없음"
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
        return self._broadcast(all_channels, {"blocks": blocks})
