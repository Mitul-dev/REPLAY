FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements*.txt ./
RUN python -m pip install --no-cache-dir -r requirements-dev.txt

COPY replay/ ./replay/
COPY benchmarks/ ./benchmarks/
COPY tests/ ./tests/
CMD ["sh", "-c", "python -m replay.setup && exec python -m uvicorn replay.main:app --host 0.0.0.0 --port \"${PORT:-8000}\""]
