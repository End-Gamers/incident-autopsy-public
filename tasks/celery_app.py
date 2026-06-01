import os
from celery import Celery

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
)
