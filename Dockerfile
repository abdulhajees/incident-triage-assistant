FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-dev

COPY src ./src
COPY evals ./evals
COPY DESIGN_NOTE.md AI_USE_NOTE.md README.md ./

ENV PYTHONPATH=/app/src
ENV TRACE_LOG_PATH=/app/traces/triage_traces.jsonl

EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "triage.main:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]
