FROM python:3.12-slim

WORKDIR /app

# worker 전용 slim requirements (torch/chromadb 제외)
COPY requirements-worker.txt .
RUN pip install --no-cache-dir -r requirements-worker.txt
