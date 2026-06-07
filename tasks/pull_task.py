"""N분마다 incident_api에서 새 에러 인시던트를 pull하는 백그라운드 루프.

환경변수:
  PULL_INTERVAL_SECONDS  pull 주기 (초, 기본 300 = 5분)
  PULL_AI_PROVIDER       분석에 사용할 AI 제공사 (기본 claude)
  PULL_ENABLED           "false"로 설정 시 pull 비활성화 (기본 true)
"""

import asyncio
import logging
import os

logger = logging.getLogger(__name__)

PULL_INTERVAL = int(os.getenv("PULL_INTERVAL_SECONDS", "300"))
AI_PROVIDER   = os.getenv("PULL_AI_PROVIDER", "claude")
PULL_ENABLED  = os.getenv("PULL_ENABLED", "true").lower() != "false"


async def pull_loop() -> None:
    """앱 lifespan에서 asyncio.create_task()로 실행되는 백그라운드 루프."""
    if not PULL_ENABLED:
        logger.info("pull_loop: PULL_ENABLED=false — 자동 pull 비활성화")
        return

    from integrations.log_puller import pull_and_submit

    logger.info(
        "pull_loop 시작 — 주기: %ds / AI: %s / incident_api: %s",
        PULL_INTERVAL, AI_PROVIDER,
        os.getenv("INCIDENT_API_URL", "http://localhost:8001"),
    )

    # 앱 초기화 완료 후 첫 pull (30초 대기)
    await asyncio.sleep(30)

    while True:
        try:
            count = await pull_and_submit(AI_PROVIDER)
            if count:
                logger.info("pull_loop: %d건 분석 큐 등록", count)
            else:
                logger.debug("pull_loop: 신규 에러 인시던트 없음")
        except asyncio.CancelledError:
            logger.info("pull_loop 종료")
            return
        except Exception:
            logger.error("pull_loop: 오류 발생 — 다음 주기에 재시도", exc_info=True)

        await asyncio.sleep(PULL_INTERVAL)
