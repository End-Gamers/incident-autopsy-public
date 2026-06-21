# -*- coding: utf-8 -*-
"""Slack 알림 설정 진단 스크립트 — python slack_check.py"""
import os
import sys
import httpx
from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8")
load_dotenv()

bot_token = os.getenv("SLACK_BOT_TOKEN", "")
webhook_url = os.getenv("SLACK_WEBHOOK_URL", "")
report_channel = os.getenv("SLACK_REPORT_CHANNEL", "")

print("=== 1. 환경변수 설정 확인 ===")
print(f"SLACK_BOT_TOKEN     : {'SET (' + bot_token[:14] + '...)' if bot_token else '[X] 미설정'}")
print(f"SLACK_WEBHOOK_URL   : {'SET' if webhook_url else '[X] 미설정'}")
print(f"SLACK_REPORT_CHANNEL: {report_channel if report_channel else '[X] 미설정'}")

if not bot_token and not webhook_url:
    print("\n[X] SLACK_BOT_TOKEN 또는 SLACK_WEBHOOK_URL 중 하나는 반드시 설정해야 합니다.")
    print("    .env 파일에 SLACK_BOT_TOKEN=xoxb-... 를 추가하세요.")
    sys.exit(1)

if bot_token:
    print("\n=== 2. Bot Token 유효성 확인 ===")
    resp = httpx.get(
        "https://slack.com/api/auth.test",
        headers={"Authorization": f"Bearer {bot_token}"},
        timeout=5,
    )
    data = resp.json()
    if data.get("ok"):
        print(f"[OK] 토큰 정상 — 봇 이름: {data.get('user')}, 워크스페이스: {data.get('team')}")
    else:
        print(f"[X] 토큰 오류: {data.get('error')}")
        print("    Slack 앱 설정에서 Bot Token(xoxb-...)을 다시 확인하세요.")
        sys.exit(1)

    if not report_channel:
        print("\n[X] SLACK_REPORT_CHANNEL이 설정되지 않았습니다.")
        print("    .env 파일에 SLACK_REPORT_CHANNEL=#채널명 을 추가하세요.")
        sys.exit(1)

    channels = [c.strip() for c in report_channel.split(",") if c.strip()]
    print(f"\n=== 3. 채널 전송 테스트 ({len(channels)}개) ===")
    for ch in channels:
        resp = httpx.post(
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {bot_token}"},
            json={
                "channel": ch,
                "text": "[TEST] incident-autopsy Slack 연결 테스트 메시지입니다.",
            },
            timeout=5,
        )
        data = resp.json()
        if data.get("ok"):
            print(f"[OK] {ch} — 전송 성공")
        else:
            err = data.get("error", "unknown")
            print(f"[X] {ch} — 전송 실패: {err}")
            if err == "not_in_channel":
                print(f"    -> Slack에서 {ch} 채널에 '/invite @봇이름' 을 실행하세요.")
            elif err == "channel_not_found":
                print(f"    -> 채널명 형식을 확인하세요. (#장애보고 또는 C1234ABCD 같은 채널 ID)")
            elif err == "missing_scope":
                print(f"    -> 앱 설정(OAuth & Permissions)에서 'chat:write' 권한을 추가하세요.")

elif webhook_url:
    print("\n=== 2. Webhook 전송 테스트 ===")
    resp = httpx.post(webhook_url, json={"text": "[TEST] incident-autopsy Webhook 테스트"}, timeout=5)
    if resp.status_code == 200:
        print("[OK] Webhook 전송 성공")
    else:
        print(f"[X] Webhook 실패: HTTP {resp.status_code}")
