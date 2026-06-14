$env:PYTHONPATH = "C:\Coding\incident-autopsy"
$env:REDIS_URL = "redis://localhost:6379/0"
$env:INCIDENT_API_URL = "http://localhost:8001"
$env:PULL_INTERVAL_SECONDS = "60"
$env:PULL_AI_PROVIDER = "groq"
Set-Location C:\Coding\incident-autopsy
python -c "import sys,os; sys.path.insert(0,r'C:\Coding\incident-autopsy'); import uvicorn; uvicorn.run('app:app',host='0.0.0.0',port=8002,reload=False)"
