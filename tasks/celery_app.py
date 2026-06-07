import os
import socket

from celery import Celery


def is_redis_available(url: str | None = None, timeout: float = 1.0) -> bool:
    """Redis 브로커에 TCP 연결이 가능한지 빠르게 확인한다.

    Args:
        url: Redis URL (기본값: REDIS_URL 환경변수)
        timeout: 연결 시도 제한 시간(초)
    Returns:
        True이면 Redis 접속 가능
    """
    raw = url or os.getenv("REDIS_URL", "redis://localhost:6379/0")
    # redis://[:password@]host[:port][/db]
    host_part = raw.split("://", 1)[-1].split("/")[0]
    if "@" in host_part:
        host_part = host_part.rsplit("@", 1)[-1]
    if ":" in host_part:
        host, port_str = host_part.rsplit(":", 1)
        port = int(port_str)
    else:
        host, port = host_part, 6379
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False

# Redis 브로커 주소 (로컬 개발: localhost, EC2: 환경변수로 주입)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

app = Celery(
    "incident_autopsy",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["tasks.analyze_task", "tasks.notify_task"],
)

app.conf.update(
    # 작업 완료 후 큐에서 제거 (Worker 비정상 종료 시 재큐잉)
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # 결과 만료 시간 (24시간)
    result_expires=86400,
    # 직렬화 포맷
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Seoul",
    # Redis 미실행 시 즉시 실패 — 재시도 없이 바로 예외를 던져 UI 블로킹 방지
    broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 2},
    broker_connection_retry_on_startup=False,
    task_publish_retry=False,
    redis_socket_connect_timeout=2,
    redis_socket_timeout=2,
)
