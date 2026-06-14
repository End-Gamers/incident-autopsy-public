$env:PYTHONPATH = "C:\Coding\incident-autopsy"
$env:REDIS_URL = "redis://localhost:6379/0"
Set-Location C:\Coding\incident-autopsy
celery -A tasks.celery_app worker --loglevel=info --pool=solo
